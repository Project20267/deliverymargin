"""JSON API endpoints for DeliveryMargin mobile app."""
import os
from fastapi import APIRouter, Depends, HTTPException, Header
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from pydantic import BaseModel
from typing import Optional
import bcrypt

from database import get_db
from models import User, DeliveryPlatform, DeliveryOrder, OrderItem, MenuItem

router = APIRouter(prefix="/api", tags=["api"])

SECRET_KEY = os.getenv("SECRET_KEY", "deliverymargin-secret-change-me")
from itsdangerous import URLSafeSerializer
_serializer = URLSafeSerializer(SECRET_KEY)


def get_api_user(authorization: str = Header(...), db: Session = Depends(get_db)) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header")
    token = authorization[7:]
    try:
        user_id = _serializer.loads(token)
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")


class LoginRequest(BaseModel):
    email: str
    password: str

class RegisterRequest(BaseModel):
    email: str
    password: str
    restaurant_name: Optional[str] = ""


@router.post("/auth/login")
def api_login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not bcrypt.checkpw(req.password.encode(), user.password_hash.encode()):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = _serializer.dumps(user.id)
    return {"token": token, "user": {"id": user.id, "email": user.email, "restaurant_name": user.restaurant_name, "plan": user.plan}}


@router.post("/auth/register")
def api_register(req: RegisterRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    hashed = bcrypt.hashpw(req.password.encode(), bcrypt.gensalt()).decode()
    user = User(email=req.email, password_hash=hashed, restaurant_name=req.restaurant_name or "")
    db.add(user)
    db.commit()
    db.refresh(user)
    token = _serializer.dumps(user.id)
    return {"token": token, "user": {"id": user.id, "email": user.email, "restaurant_name": user.restaurant_name, "plan": user.plan}}


@router.get("/me")
def api_me(user: User = Depends(get_api_user)):
    return {"id": user.id, "email": user.email, "restaurant_name": user.restaurant_name, "plan": user.plan}


@router.get("/dashboard")
def api_dashboard(user: User = Depends(get_api_user), db: Session = Depends(get_db)):
    total_orders = db.query(func.count(DeliveryOrder.id)).filter(DeliveryOrder.user_id == user.id).scalar() or 0
    total_revenue = db.query(func.sum(DeliveryOrder.order_total)).filter(DeliveryOrder.user_id == user.id).scalar() or 0
    total_net = db.query(func.sum(DeliveryOrder.net_profit)).filter(DeliveryOrder.user_id == user.id).scalar() or 0
    avg_margin = round((total_net / total_revenue * 100) if total_revenue > 0 else 0, 1)
    platforms = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).all()

    recent = db.query(DeliveryOrder).filter(DeliveryOrder.user_id == user.id).order_by(desc(DeliveryOrder.created_at)).limit(5).all()
    return {
        "stats": {"total_orders": total_orders, "total_revenue": round(total_revenue, 2), "total_net_profit": round(total_net, 2), "avg_margin_pct": avg_margin, "platforms_count": len(platforms)},
        "recent_orders": [{"id": o.id, "platform_name": o.platform_name, "order_total": o.order_total, "commission": o.commission, "net_profit": o.net_profit, "created_at": o.created_at.isoformat() if o.created_at else None} for o in recent],
    }


@router.get("/orders")
def api_orders(user: User = Depends(get_api_user), db: Session = Depends(get_db)):
    orders = db.query(DeliveryOrder).filter(DeliveryOrder.user_id == user.id).order_by(desc(DeliveryOrder.created_at)).all()
    return {"orders": [{"id": o.id, "platform_name": o.platform_name, "order_number": o.order_number, "order_total": o.order_total, "commission": o.commission, "delivery_fee": o.delivery_fee, "net_profit": o.net_profit, "margin_pct": o.margin_pct, "created_at": o.created_at.isoformat() if o.created_at else None} for o in orders]}


@router.get("/orders/{order_id}")
def api_order_detail(order_id: int, user: User = Depends(get_api_user), db: Session = Depends(get_db)):
    o = db.query(DeliveryOrder).filter(DeliveryOrder.id == order_id, DeliveryOrder.user_id == user.id).first()
    if not o:
        raise HTTPException(status_code=404, detail="Order not found")
    items = db.query(OrderItem).filter(OrderItem.order_id == o.id).all()
    return {
        "id": o.id, "platform_name": o.platform_name, "order_number": o.order_number, "order_total": o.order_total,
        "commission": o.commission, "delivery_fee": o.delivery_fee, "net_profit": o.net_profit, "margin_pct": o.margin_pct,
        "items": [{"id": i.id, "name": i.name, "quantity": i.quantity, "price": i.price} for i in items],
    }


@router.get("/platforms")
def api_platforms(user: User = Depends(get_api_user), db: Session = Depends(get_db)):
    platforms = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).all()
    result = []
    for p in platforms:
        orders = db.query(func.count(DeliveryOrder.id)).filter(DeliveryOrder.user_id == user.id, DeliveryOrder.platform_id == p.id).scalar() or 0
        revenue = db.query(func.sum(DeliveryOrder.order_total)).filter(DeliveryOrder.user_id == user.id, DeliveryOrder.platform_id == p.id).scalar() or 0
        net = db.query(func.sum(DeliveryOrder.net_profit)).filter(DeliveryOrder.user_id == user.id, DeliveryOrder.platform_id == p.id).scalar() or 0
        result.append({"id": p.id, "name": p.name, "commission_rate": p.commission_rate, "orders": orders, "revenue": round(revenue, 2), "net_profit": round(net, 2)})
    return {"platforms": result}


@router.get("/menu")
@router.get("/menu-items")
def api_menu_items(user: User = Depends(get_api_user), db: Session = Depends(get_db)):
    items = db.query(MenuItem).filter(MenuItem.user_id == user.id).order_by(MenuItem.name).all()
    return {"menu_items": [{"id": m.id, "name": m.name, "cost": m.cost, "price": m.price, "is_profitable_delivery": m.is_profitable_delivery} for m in items]}


@router.get("/settings")
def api_settings(user: User = Depends(get_api_user)):
    return {"email": user.email, "restaurant_name": user.restaurant_name, "plan": user.plan}
