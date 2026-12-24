import os
import uuid
import secrets
from datetime import datetime, timezone, timedelta
from contextlib import asynccontextmanager
from collections import defaultdict
from time import time as _time

from fastapi import FastAPI, Request, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
import bcrypt
from itsdangerous import URLSafeSerializer
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from database import Base, engine, SessionLocal, get_db
from models import User, DeliveryPlatform, DeliveryOrder, OrderItem, MenuItem, Subscriber
from notifications import notify_new_signup, notify_subscription
from blog_articles import ARTICLES as BLOG_ARTICLES
from billing import (
    PLANS, is_stripe_configured, is_trial_active, is_subscription_active,
    get_trial_days_remaining, check_trial_limit, create_checkout_session,
    create_portal_session, handle_webhook_event, STRIPE_PUBLISHABLE_KEY, TRIAL_DAYS,
)
from datetime import timedelta

Base.metadata.create_all(bind=engine)

SECRET_KEY = os.getenv("SECRET_KEY", "deliverymargin-dev-secret-key-change-in-prod")
ADMIN_KEY = os.getenv("ADMIN_KEY", "foodtech-admin-2026")
serializer = URLSafeSerializer(SECRET_KEY)

PLATFORM_PRESETS = {
    "doordash": {"display_name": "DoorDash", "commission_pct": 25.0, "payment_processing_pct": 2.9, "tablet_fee_monthly": 24},
    "ubereats": {"display_name": "Uber Eats", "commission_pct": 25.0, "payment_processing_pct": 0, "tablet_fee_monthly": 0},
    "grubhub": {"display_name": "Grubhub", "commission_pct": 20.0, "payment_processing_pct": 2.9, "tablet_fee_monthly": 0},
    "custom": {"display_name": "Other Platform", "commission_pct": 20.0, "payment_processing_pct": 2.9, "tablet_fee_monthly": 0},
}


@asynccontextmanager
async def lifespan(a):
    yield

_rate_limits = defaultdict(list)

def _check_rate_limit(key: str, max_requests: int = 3, window: int = 300) -> bool:
    now = _time()
    _rate_limits[key] = [t for t in _rate_limits[key] if now - t < window]
    if len(_rate_limits[key]) >= max_requests:
        return False
    _rate_limits[key].append(now)
    return True

app = FastAPI(title="DeliveryMargin", lifespan=lifespan)

from api_routes import router as api_router
app.include_router(api_router)

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    path = request.url.path
    if path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=2592000, immutable"
    elif path in ("/sitemap.xml", "/feed.xml", "/robots.txt"):
        response.headers["Cache-Control"] = "public, max-age=3600"
    return response

from starlette.responses import HTMLResponse as _HTMLResp
from starlette.types import ASGIApp, Receive, Scope, Send
from urllib.parse import parse_qs as _parse_qs

class _CSRFMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app
    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        req = Request(scope, receive)
        needs_cookie = "csrf_token" not in req.cookies
        new_token = secrets.token_hex(32) if needs_cookie else None
        if req.method in ("POST", "PUT", "DELETE", "PATCH"):
            ct = req.headers.get("content-type", "")
            path = req.url.path
            if not ("/webhook" in path or path.startswith("/api/") or "application/json" in ct):
                csrf_cookie = req.cookies.get("csrf_token", "")
                if csrf_cookie:
                    form_token = ""
                    if "application/x-www-form-urlencoded" in ct:
                        body = await req.body()
                        params = _parse_qs(body.decode("utf-8", errors="replace"))
                        form_token = params.get("csrf_token", [""])[0]
                    elif "multipart/form-data" in ct:
                        body = await req.body()
                        idx = body.find(b'name="csrf_token"')
                        if idx >= 0:
                            rest = body[idx:]
                            nl = rest.find(b"\r\n\r\n")
                            if nl >= 0:
                                val_end = rest.find(b"\r\n", nl + 4)
                                if val_end >= 0:
                                    form_token = rest[nl + 4:val_end].decode("utf-8", errors="replace")
                    if form_token != csrf_cookie:
                        resp = _HTMLResp("CSRF validation failed", status_code=403)
                        await resp(scope, receive, send)
                        return
        actual_receive = receive
        if hasattr(req, "_body"):
            cached = req._body
            async def actual_receive():
                return {"type": "http.request", "body": cached, "more_body": False}
        if needs_cookie:
            async def send_with_cookie(message):
                if message["type"] == "http.response.start":
                    headers = list(message.get("headers", []))
                    cookie = f"csrf_token={new_token}; Path=/; Max-Age=86400; SameSite=Lax"
                    headers.append((b"set-cookie", cookie.encode()))
                    message = {**message, "headers": headers}
                await send(message)
            await self.app(scope, actual_receive, send_with_cookie)
        else:
            await self.app(scope, actual_receive, send)

def _csrf_context(request: Request):
    token = request.cookies.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
    return {"csrf_token": token}

app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"), context_processors=[_csrf_context])
app.add_middleware(_CSRFMiddleware)
templates.env.globals["ga_id"] = os.environ.get("GA_MEASUREMENT_ID", "")


def get_current_user(request: Request, db: Session):
    token = request.cookies.get("session_token")
    if not token:
        return None
    try:
        data = serializer.loads(token)
        user = db.query(User).filter(User.id == data["user_id"]).first()
        return user
    except Exception:
        return None


@app.exception_handler(404)
async def custom_404(request: Request, exc):
    return templates.TemplateResponse(request, "404.html", {"app_name": "DeliveryMargin"}, status_code=404)


# --- RSS Feed ---
@app.get("/feed.xml", include_in_schema=False)
async def rss_feed():
    base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com")).rstrip("/")
    items = ""
    for a in BLOG_ARTICLES:
        items += f"<item><title>{a['title']}</title><link>{base}/blog/{a['slug']}</link><description>{a.get('description','')}</description><pubDate>{a['date']}</pubDate></item>"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>DeliveryMargin Blog</title><link>{base}/blog</link><description>Tips on delivery profitability, commission optimization, and restaurant margins.</description>{items}</channel></rss>"""
    return Response(content=xml, media_type="application/rss+xml")


# --- Static files ---
@app.get("/robots.txt", include_in_schema=False)
async def robots_txt():
    base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com")).rstrip("/")
    content = f"User-agent: *\nAllow: /landing\nAllow: /register\nAllow: /login\nAllow: /blog\nDisallow: /dashboard\nDisallow: /orders\nDisallow: /platforms\nDisallow: /menu\nDisallow: /billing\nDisallow: /settings\nDisallow: /api/\n\nSitemap: {base}/sitemap.xml"
    return Response(content=content, media_type="text/plain")


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com")).rstrip("/")
    urls = [("/landing", "1.0", "weekly", None), ("/blog", "0.8", "weekly", None)]
    for a in BLOG_ARTICLES:
        urls.append((f"/blog/{a['slug']}", "0.8", "monthly", a.get("date")))
    urls.append(("/feed.xml", "0.3", "weekly", None))
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for path, pri, freq, lastmod in urls:
        xml += f"  <url><loc>{base}{path}</loc><priority>{pri}</priority><changefreq>{freq}</changefreq>"
        if lastmod:
            xml += f"<lastmod>{lastmod}</lastmod>"
        xml += "</url>\n"
    xml += "</urlset>"
    return Response(content=xml, media_type="application/xml")

INDEXNOW_KEY = "f7d3a2b1c9e845608d2f1a3b5c7e9d0f"

@app.get(f"/{INDEXNOW_KEY}.txt", include_in_schema=False)
async def indexnow_key():
    return Response(content=INDEXNOW_KEY, media_type="text/plain")


# --- Landing ---
@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/landing", status_code=303)


@app.get("/landing", response_class=HTMLResponse)
async def landing(request: Request):
    _base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com")).rstrip("/")
    return templates.TemplateResponse(request, "landing.html", {"plans": PLANS, "base_url": _base})


@app.get("/pricing", response_class=HTMLResponse)
async def pricing_page(request: Request):
    _base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com")).rstrip("/")
    return templates.TemplateResponse(request, "pricing.html", {"base_url": _base})


@app.post("/subscribe-email")
async def subscribe_email(request: Request, email: str = Form(...), db: Session = Depends(get_db)):
    existing = db.query(Subscriber).filter(Subscriber.email == email).first()
    if not existing:
        sub = Subscriber(email=email, source="landing")
        db.add(sub)
        db.commit()
        try:
            from brevo_email import send_welcome_email, add_contact, send_tips_email, send_trial_reminder
            send_welcome_email(email, "DeliveryMargin", "https://deliverymargin.onrender.com/landing")
            add_contact(email, "DeliveryMargin")
            send_tips_email(email, "DeliveryMargin", "https://deliverymargin.onrender.com/landing")
            send_trial_reminder(email, "DeliveryMargin", "https://deliverymargin.onrender.com/landing")
        except Exception:
            pass
    return RedirectResponse("/landing?subscribed=1", status_code=303)


@app.post("/api/subscribe")
async def api_subscribe(request: Request, db: Session = Depends(get_db)):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    if not email or "@" not in email or "." not in email:
        return JSONResponse({"ok": False, "message": "Invalid email"}, status_code=400)
    client_ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(f"subscribe:{client_ip}"):
        return JSONResponse({"ok": False, "message": "Too many requests. Please try again later."}, status_code=429)
    existing = db.query(Subscriber).filter(Subscriber.email == email).first()
    if not existing:
        db.add(Subscriber(email=email, source=body.get("source", "landing")))
        db.commit()
        try:
            from brevo_email import send_welcome_email, add_contact, send_tips_email, send_trial_reminder
            send_welcome_email(email, "DeliveryMargin", "https://deliverymargin.onrender.com/landing")
            add_contact(email, "DeliveryMargin")
            send_tips_email(email, "DeliveryMargin", "https://deliverymargin.onrender.com/landing")
            send_trial_reminder(email, "DeliveryMargin", "https://deliverymargin.onrender.com/landing")
        except Exception:
            pass
    return JSONResponse({"ok": True, "message": "Subscribed successfully"})


# --- Auth ---
@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse(request, "register.html")


@app.post("/register")
async def register(request: Request, email: str = Form(...), password: str = Form(...), restaurant_name: str = Form(""), db: Session = Depends(get_db)):
    if len(password) < 8:
        return templates.TemplateResponse(request, "register.html", {"error": "Password must be at least 8 characters"})
    if db.query(User).filter(User.email == email).first():
        return templates.TemplateResponse(request, "register.html", {"error": "Email already registered"})
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    user = User(
        email=email,
        password_hash=hashed,
        restaurant_name=restaurant_name,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=TRIAL_DAYS),
    )
    db.add(user)
    db.commit()
    notify_new_signup(email, restaurant_name, "DeliveryMargin")
    try:
        from brevo_email import send_trial_onboarding, add_contact
        _base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com"))
        send_trial_onboarding(email, restaurant_name, "DeliveryMargin", _base)
        add_contact(email, "DeliveryMargin")
    except Exception:
        pass
    token = serializer.dumps({"user_id": user.id})
    resp = RedirectResponse("/dashboard", status_code=303)
    resp.set_cookie("session_token", token, httponly=True, samesite="lax", max_age=86400 * 30, secure=True)
    return resp


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html")


@app.post("/login")
async def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(f"login:{client_ip}", max_requests=5, window=300):
        return templates.TemplateResponse(request, "login.html", {"error": "Too many login attempts. Please try again later."}, status_code=429)
    user = db.query(User).filter(User.email == email).first()
    if not user or not bcrypt.checkpw(password.encode(), user.password_hash.encode()):
        return templates.TemplateResponse(request, "login.html", {"error": "Invalid email or password"})
    token = serializer.dumps({"user_id": user.id})
    resp = RedirectResponse("/dashboard", status_code=303)
    resp.set_cookie("session_token", token, httponly=True, samesite="lax", max_age=86400 * 30, secure=True)
    return resp


@app.get("/logout")
async def logout():
    resp = RedirectResponse("/landing", status_code=303)
    resp.delete_cookie("session_token")
    return resp


# --- Dashboard ---
@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    platforms = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).all()
    orders = db.query(DeliveryOrder).filter(DeliveryOrder.user_id == user.id).order_by(desc(DeliveryOrder.created_at)).limit(50).all()

    total_revenue = sum(o.subtotal for o in orders)
    total_fees = sum(o.commission + o.delivery_fee + o.marketing_fee + o.processing_fee + o.other_fees for o in orders)
    total_costs = sum(o.food_cost + o.labor_cost + o.packaging_cost for o in orders)
    total_profit = sum(o.true_profit for o in orders)
    order_count = len(orders)
    avg_margin = (total_profit / total_revenue * 100) if total_revenue > 0 else 0
    avg_order_value = total_revenue / order_count if order_count > 0 else 0
    fee_pct = (total_fees / total_revenue * 100) if total_revenue > 0 else 0

    platform_stats = []
    for p in platforms:
        p_orders = [o for o in orders if o.platform_id == p.id]
        p_revenue = sum(o.subtotal for o in p_orders)
        p_profit = sum(o.true_profit for o in p_orders)
        p_margin = (p_profit / p_revenue * 100) if p_revenue > 0 else 0
        platform_stats.append({
            "name": p.display_name or p.name,
            "orders": len(p_orders),
            "revenue": p_revenue,
            "profit": p_profit,
            "margin": p_margin,
        })

    return templates.TemplateResponse(request, "dashboard.html", {
        "user": user,
        "platforms": platforms,
        "orders": orders,
        "total_revenue": total_revenue,
        "total_fees": total_fees,
        "total_costs": total_costs,
        "total_profit": total_profit,
        "order_count": order_count,
        "avg_margin": avg_margin,
        "avg_order_value": avg_order_value,
        "fee_pct": fee_pct,
        "platform_stats": platform_stats,
        "trial_days": get_trial_days_remaining(user),
        "is_trial": user.plan == "trial",
        "is_active": is_subscription_active(user),
        "show_upgrade_popup": user.plan == "trial" and get_trial_days_remaining(user) <= 2,
        "upgrade_title": "Your trial ends soon!" if get_trial_days_remaining(user) > 0 else "Your trial has ended",
        "upgrade_message": f"Only {get_trial_days_remaining(user)} day{'s' if get_trial_days_remaining(user) != 1 else ''} left. Subscribe now to keep all your data." if get_trial_days_remaining(user) > 0 else "Subscribe now to continue using DeliveryMargin and keep all your data.",
        "upgrade_emoji": "\u23f0" if get_trial_days_remaining(user) > 0 else "\U0001f512",
    })


# --- Platforms ---
@app.get("/platforms", response_class=HTMLResponse)
async def platforms_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    platforms = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).all()
    return templates.TemplateResponse(request, "platforms.html", {
        "user": user, "platforms": platforms,
        "presets": PLATFORM_PRESETS, "is_active": is_subscription_active(user),
    })


@app.post("/platforms/add")
async def add_platform(
    request: Request,
    platform_type: str = Form(...),
    display_name: str = Form(""),
    commission_pct: float = Form(25.0),
    marketing_fee_pct: float = Form(0),
    payment_processing_pct: float = Form(2.9),
    tablet_fee_monthly: float = Form(0),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    limit = check_trial_limit(user, db, "platform")
    if not limit["allowed"]:
        return RedirectResponse(f"/platforms?error={limit['message']}", status_code=303)

    preset = PLATFORM_PRESETS.get(platform_type, PLATFORM_PRESETS["custom"])
    p = DeliveryPlatform(
        user_id=user.id,
        name=platform_type,
        display_name=display_name or preset["display_name"],
        commission_pct=commission_pct,
        marketing_fee_pct=marketing_fee_pct,
        payment_processing_pct=payment_processing_pct,
        tablet_fee_monthly=tablet_fee_monthly,
    )
    db.add(p)
    db.commit()
    return RedirectResponse("/platforms", status_code=303)


# --- Orders ---
@app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    orders = db.query(DeliveryOrder).filter(DeliveryOrder.user_id == user.id).order_by(desc(DeliveryOrder.created_at)).all()
    platforms = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).all()
    return templates.TemplateResponse(request, "orders.html", {
        "user": user, "orders": orders, "platforms": platforms,
        "is_active": is_subscription_active(user),
    })


@app.post("/orders/add")
async def add_order(
    request: Request,
    platform_id: int = Form(...),
    order_date: str = Form(""),
    order_number: str = Form(""),
    subtotal: float = Form(0),
    tip: float = Form(0),
    food_cost: float = Form(0),
    labor_cost: float = Form(0),
    packaging_cost: float = Form(0.50),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    limit = check_trial_limit(user, db, "order")
    if not limit["allowed"]:
        return RedirectResponse(f"/orders?error={limit['message']}", status_code=303)

    platform = db.query(DeliveryPlatform).filter(
        DeliveryPlatform.id == platform_id, DeliveryPlatform.user_id == user.id
    ).first()
    if not platform:
        return RedirectResponse("/orders?error=Platform+not+found", status_code=303)

    commission = subtotal * (platform.commission_pct / 100)
    marketing_fee = subtotal * (platform.marketing_fee_pct / 100)
    processing_fee = subtotal * (platform.payment_processing_pct / 100)
    total_fees = commission + marketing_fee + processing_fee
    net_payout = subtotal - total_fees + tip
    true_profit = net_payout - food_cost - labor_cost - packaging_cost
    margin_pct = (true_profit / subtotal * 100) if subtotal > 0 else 0

    order = DeliveryOrder(
        user_id=user.id,
        platform_id=platform_id,
        order_date=order_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        order_number=order_number,
        subtotal=subtotal,
        commission=commission,
        marketing_fee=marketing_fee,
        processing_fee=processing_fee,
        delivery_fee=0,
        other_fees=0,
        tip=tip,
        net_payout=net_payout,
        food_cost=food_cost,
        labor_cost=labor_cost,
        packaging_cost=packaging_cost,
        true_profit=true_profit,
        margin_pct=margin_pct,
        notes=notes,
    )
    db.add(order)
    db.commit()
    return RedirectResponse("/orders", status_code=303)


# --- Menu Items ---
@app.get("/menu", response_class=HTMLResponse)
async def menu_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    items = db.query(MenuItem).filter(MenuItem.user_id == user.id).all()
    platforms = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).all()
    avg_commission = sum(p.commission_pct for p in platforms) / len(platforms) if platforms else 25.0

    menu_analysis = []
    for item in items:
        delivery_revenue = item.delivery_price * (1 - avg_commission / 100)
        delivery_cost = item.food_cost + item.packaging_cost
        delivery_profit = delivery_revenue - delivery_cost
        delivery_margin = (delivery_profit / item.delivery_price * 100) if item.delivery_price > 0 else 0
        dinein_profit = item.dine_in_price - item.food_cost
        dinein_margin = (dinein_profit / item.dine_in_price * 100) if item.dine_in_price > 0 else 0
        menu_analysis.append({
            "item": item,
            "delivery_profit": delivery_profit,
            "delivery_margin": delivery_margin,
            "dinein_profit": dinein_profit,
            "dinein_margin": dinein_margin,
            "profitable": delivery_profit > 0,
            "suggested_price": round(item.food_cost / 0.25, 2) if item.food_cost > 0 else 0,
        })

    return templates.TemplateResponse(request, "menu.html", {
        "user": user, "menu_analysis": menu_analysis,
        "avg_commission": avg_commission, "is_active": is_subscription_active(user),
    })


@app.post("/menu/add")
async def add_menu_item(
    request: Request,
    name: str = Form(...),
    category: str = Form("entree"),
    dine_in_price: float = Form(0),
    delivery_price: float = Form(0),
    food_cost: float = Form(0),
    packaging_cost: float = Form(0.50),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    limit = check_trial_limit(user, db, "menu_item")
    if not limit["allowed"]:
        return RedirectResponse(f"/menu?error={limit['message']}", status_code=303)

    item = MenuItem(
        user_id=user.id, name=name, category=category,
        dine_in_price=dine_in_price, delivery_price=delivery_price or dine_in_price,
        food_cost=food_cost, packaging_cost=packaging_cost,
    )
    db.add(item)
    db.commit()
    return RedirectResponse("/menu", status_code=303)


# --- Billing ---
@app.get("/billing", response_class=HTMLResponse)
async def billing_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "billing.html", {
        "user": user, "plans": PLANS,
        "stripe_configured": is_stripe_configured(),
        "trial_days": get_trial_days_remaining(user),
        "is_trial": user.plan == "trial",
        "is_active": is_subscription_active(user),
    })


@app.post("/billing/checkout")
async def billing_checkout(request: Request, plan: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    url = create_checkout_session(user, plan, db)
    if url:
        return RedirectResponse(url, status_code=303)
    return RedirectResponse("/billing?error=checkout_failed", status_code=303)


@app.get("/billing/success", response_class=HTMLResponse)
async def billing_success(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "billing_success.html", {"user": user})


@app.post("/billing/portal")
async def billing_portal(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    url = create_portal_session(user)
    if url:
        return RedirectResponse(url, status_code=303)
    return RedirectResponse("/billing", status_code=303)


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    result = handle_webhook_event(payload, sig)

    if "error" in result:
        return JSONResponse({"error": result["error"]}, status_code=400)

    if result["event_type"] == "checkout.session.completed":
        user_id = result.get("user_id")
        if user_id:
            user = db.query(User).filter(User.id == user_id).first()
            if user:
                user.plan = result.get("plan", "starter")
                user.stripe_customer_id = result.get("customer_id")
                user.stripe_subscription_id = result.get("subscription_id")
                user.subscription_status = "active"
                db.commit()
                notify_subscription(user.email, user.plan, "DeliveryMargin")

    elif result["event_type"] in ("customer.subscription.updated", "customer.subscription.deleted"):
        sub_id = result.get("subscription_id")
        if sub_id:
            user = db.query(User).filter(User.stripe_subscription_id == sub_id).first()
            if user:
                user.subscription_status = result.get("status", "cancelled")
                if result.get("status") == "canceled":
                    user.plan = "cancelled"
                db.commit()

    return JSONResponse({"status": "ok"})


# --- Blog ---
@app.get("/blog", response_class=HTMLResponse)
async def blog_index(request: Request):
    return templates.TemplateResponse(request, "blog_index.html", {"articles": BLOG_ARTICLES})


@app.get("/blog/{slug}", response_class=HTMLResponse)
async def blog_article(request: Request, slug: str):
    article = next((a for a in BLOG_ARTICLES if a["slug"] == slug), None)
    if not article:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "blog_base.html", {"article": article})


# --- Legal pages ---
@app.get("/health")
async def health_check():
    return {"status": "ok"}


@app.get("/privacy", response_class=HTMLResponse)
async def privacy(request: Request):
    return templates.TemplateResponse(request, "privacy.html")


@app.get("/terms", response_class=HTMLResponse)
async def terms(request: Request):
    return templates.TemplateResponse(request, "terms.html")


@app.get("/legal", response_class=HTMLResponse)
async def legal(request: Request):
    return templates.TemplateResponse(request, "legal.html")


@app.get("/google3e33b48ae463ebde.html", include_in_schema=False)
async def google_verify():
    return Response(content="google-site-verification: google3e33b48ae463ebde.html", media_type="text/html")


@app.post("/api/contact")
async def api_contact(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    name = (body.get("name") or "").strip()
    message = (body.get("message") or "").strip()
    if not email or "@" not in email or not message:
        return JSONResponse({"ok": False, "message": "Email and message are required"}, status_code=400)
    if not _check_rate_limit(f"contact:{email}"):
        return JSONResponse({"ok": False, "message": "Too many requests. Please try again later."}, status_code=429)
    try:
        from brevo_email import send_contact_email
        send_contact_email(email, name or "Visitor", message, "DeliveryMargin")
    except Exception:
        pass
    return JSONResponse({"ok": True, "message": "Message sent! We'll get back to you soon."})


@app.get("/unsubscribe")
async def unsubscribe_page(request: Request, email: str = "", db: Session = Depends(get_db)):
    from models import Unsubscribe
    if email:
        existing = db.query(Unsubscribe).filter(Unsubscribe.email == email).first()
        if not existing:
            db.add(Unsubscribe(email=email))
            db.commit()
    return HTMLResponse("""<!DOCTYPE html><html><head><title>Unsubscribed</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font-family:Arial,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;background:#f9fafb}
.card{background:#fff;border-radius:12px;padding:40px;max-width:420px;text-align:center;box-shadow:0 2px 8px rgba(0,0,0,.08)}
h1{font-size:24px;color:#111}p{color:#666;line-height:1.6}</style></head>
<body><div class="card"><h1>You've been unsubscribed</h1>
<p>Your email has been removed from our mailing list. You won't receive any more emails from us.</p>
</div></body></html>""")

@app.get("/api/social-proof")
async def social_proof(db: Session = Depends(get_db)):
    today = datetime.now(timezone.utc).date()
    recent = db.query(func.count(User.id)).filter(User.created_at >= str(today - timedelta(days=7))).scalar() or 0
    total = db.query(func.count(User.id)).scalar() or 0
    return JSONResponse({"recent_signups": recent, "total_users": total})


@app.get("/admin/stats")
async def admin_stats(key: str = ""):
    if key != ADMIN_KEY:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    db = SessionLocal()
    try:
        total_users = db.query(func.count(User.id)).scalar()
        total_subs = db.query(func.count(Subscriber.id)).scalar()
        plans = {p or "unknown": c for p, c in db.query(User.plan, func.count(User.id)).group_by(User.plan).all()}
        today = datetime.now(timezone.utc).date()
        signups_7d = db.query(func.count(User.id)).filter(User.created_at >= str(today - timedelta(days=7))).scalar()
        signups_30d = db.query(func.count(User.id)).filter(User.created_at >= str(today - timedelta(days=30))).scalar()
        return JSONResponse({"app": "DeliveryMargin", "total_users": total_users, "total_subscribers": total_subs, "plans": plans, "signups_last_7_days": signups_7d, "signups_last_30_days": signups_30d})
    finally:
        db.close()


@app.get("/cron/trial-emails")
async def cron_trial_emails(key: str = ""):
    if key != ADMIN_KEY:
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    from brevo_email import send_trial_ending_email, send_trial_expired_email
    from billing import get_trial_days_remaining
    db = SessionLocal()
    sent = {"ending": 0, "expired": 0}
    _base = os.environ.get("APP_URL", os.environ.get("BASE_URL", "https://deliverymargin.onrender.com"))
    try:
        now = datetime.now(timezone.utc)
        trial_users = db.query(User).filter(User.plan == "trial").all()
        for u in trial_users:
            if not u.trial_ends_at:
                continue
            _te = u.trial_ends_at if u.trial_ends_at.tzinfo else u.trial_ends_at.replace(tzinfo=timezone.utc)
            days_left = (_te - now).days
            name = u.restaurant_name or u.email
            if days_left == 2:
                send_trial_ending_email(u.email, name, 2, "DeliveryMargin", _base)
                sent["ending"] += 1
            elif days_left == 1:
                send_trial_ending_email(u.email, name, 1, "DeliveryMargin", _base)
                sent["ending"] += 1
            elif days_left <= 0:
                send_trial_expired_email(u.email, name, "DeliveryMargin", _base, promo_code="LAUNCH20")
                sent["expired"] += 1
    finally:
        db.close()
    return JSONResponse({"status": "ok", "emails_sent": sent})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8007")))
