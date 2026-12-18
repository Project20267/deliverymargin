"""Stripe billing integration for DeliveryMargin."""
import os
import stripe
from datetime import datetime, timezone, timedelta

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
APP_URL = os.getenv("APP_URL", "https://deliverymargin.onrender.com")

stripe.api_key = STRIPE_SECRET_KEY

TRIAL_DAYS = 7

STARTER_PRICE_ID = os.getenv("DM_STARTER_PRICE_ID", "")
PRO_PRICE_ID = os.getenv("DM_PRO_PRICE_ID", "")

PLANS = {
    "starter": {
        "name": "Starter",
        "price": 79_00,
        "price_display": "$79",
        "stripe_price_id": STARTER_PRICE_ID,
        "interval": "month",
        "features": [
            "1 location",
            "Up to 3 delivery platforms",
            "Order profitability tracking",
            "Commission breakdown",
            "Monthly profit reports",
            "Email support",
        ],
    },
    "pro": {
        "name": "Pro",
        "price": 149_00,
        "price_display": "$149",
        "stripe_price_id": PRO_PRICE_ID,
        "interval": "month",
        "features": [
            "Up to 4 locations",
            "Unlimited delivery platforms",
            "Order profitability tracking",
            "Commission breakdown",
            "AI margin optimization",
            "Menu item profit analysis",
            "Platform comparison reports",
            "Priority support",
            "Export reports",
        ],
    },
}

TRIAL_LIMITS = {
    "max_orders": 25,
    "max_platforms": 2,
    "max_menu_items": 20,
}


def is_stripe_configured() -> bool:
    return bool(STRIPE_SECRET_KEY and (STRIPE_SECRET_KEY.startswith("sk_") or STRIPE_SECRET_KEY.startswith("rk_")))


def get_trial_end(user) -> datetime:
    if user.trial_ends_at:
        return user.trial_ends_at
    return user.created_at + timedelta(days=TRIAL_DAYS)


def get_trial_days_remaining(user) -> int:
    trial_end = get_trial_end(user)
    now = datetime.now(timezone.utc)
    if trial_end.tzinfo is None:
        trial_end = trial_end.replace(tzinfo=timezone.utc)
    remaining = (trial_end - now).days
    return max(0, remaining)


def is_trial_active(user) -> bool:
    if user.plan != "trial":
        return False
    return get_trial_days_remaining(user) > 0


def is_subscription_active(user) -> bool:
    if user.subscription_status in ("active", "trialing"):
        return True
    if user.plan == "trial" and is_trial_active(user):
        return True
    return False


def check_trial_limit(user, db, limit_type: str) -> dict:
    if user.plan != "trial":
        return {"allowed": True, "message": ""}

    if not is_trial_active(user):
        return {
            "allowed": False,
            "message": "Your 14-day trial has ended. Subscribe to continue using DeliveryMargin.",
        }

    from models import DeliveryOrder, DeliveryPlatform, MenuItem
    if limit_type == "order":
        count = db.query(DeliveryOrder).filter(DeliveryOrder.user_id == user.id).count()
        if count >= TRIAL_LIMITS["max_orders"]:
            return {
                "allowed": False,
                "message": f"Trial limit: {TRIAL_LIMITS['max_orders']} orders. Subscribe to add more.",
            }
    elif limit_type == "platform":
        count = db.query(DeliveryPlatform).filter(DeliveryPlatform.user_id == user.id).count()
        if count >= TRIAL_LIMITS["max_platforms"]:
            return {
                "allowed": False,
                "message": f"Trial limit: {TRIAL_LIMITS['max_platforms']} platforms. Subscribe to add more.",
            }
    elif limit_type == "menu_item":
        count = db.query(MenuItem).filter(MenuItem.user_id == user.id).count()
        if count >= TRIAL_LIMITS["max_menu_items"]:
            return {
                "allowed": False,
                "message": f"Trial limit: {TRIAL_LIMITS['max_menu_items']} menu items. Subscribe to add more.",
            }
    return {"allowed": True, "message": ""}


def create_checkout_session(user, plan_key: str, db=None) -> str | None:
    if not is_stripe_configured():
        return None

    plan = PLANS.get(plan_key)
    if not plan:
        return None

    customer_id = user.stripe_customer_id
    if customer_id:
        try:
            stripe.Customer.retrieve(customer_id)
        except Exception:
            customer_id = None
    if not customer_id:
        customer = stripe.Customer.create(
            email=user.email,
            name=user.restaurant_name or user.email,
            metadata={"user_id": str(user.id)},
        )
        customer_id = customer.id
        if db:
            user.stripe_customer_id = customer_id
            db.commit()

    if plan.get("stripe_price_id"):
        line_items = [{"price": plan["stripe_price_id"], "quantity": 1}]
    else:
        line_items = [{
            "price_data": {
                "currency": "usd",
                "product_data": {"name": f"DeliveryMargin {plan['name']}"},
                "unit_amount": plan["price"],
                "recurring": {"interval": plan["interval"]},
            },
            "quantity": 1,
        }]

    session = stripe.checkout.Session.create(
        customer=customer_id,
        payment_method_types=["card"],
        line_items=line_items,
        mode="subscription",
        allow_promotion_codes=True,
        success_url=f"{APP_URL}/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{APP_URL}/billing",
        metadata={"user_id": str(user.id), "plan": plan_key},
    )

    return session.url


def create_portal_session(user) -> str | None:
    if not is_stripe_configured() or not user.stripe_customer_id:
        return None

    session = stripe.billing_portal.Session.create(
        customer=user.stripe_customer_id,
        return_url=f"{APP_URL}/billing",
    )
    return session.url


def handle_webhook_event(payload: bytes, sig_header: str) -> dict:
    if not is_stripe_configured():
        return {"error": "Stripe not configured"}

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.error.SignatureVerificationError):
        return {"error": "Invalid webhook signature"}

    event_type = event["type"]
    data = event["data"]["object"]

    result = {"event_type": event_type, "data": data}

    if event_type == "checkout.session.completed":
        result["user_id"] = int(data.get("metadata", {}).get("user_id", 0))
        result["plan"] = data.get("metadata", {}).get("plan", "starter")
        result["customer_id"] = data.get("customer")
        result["subscription_id"] = data.get("subscription")

    elif event_type in ("customer.subscription.updated", "customer.subscription.deleted"):
        result["subscription_id"] = data.get("id")
        result["status"] = data.get("status")
        result["customer_id"] = data.get("customer")

    elif event_type == "invoice.payment_failed":
        result["customer_id"] = data.get("customer")

    return result
