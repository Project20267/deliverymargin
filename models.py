from sqlalchemy import Column, Integer, String, Float, Text, DateTime, Boolean, ForeignKey, JSON
from sqlalchemy.orm import relationship
from database import Base
from datetime import datetime, timezone


class User(Base):
    __tablename__ = "dm_users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    restaurant_name = Column(String(255), default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    stripe_customer_id = Column(String(255), nullable=True)
    stripe_subscription_id = Column(String(255), nullable=True)
    plan = Column(String(50), default="trial")
    trial_ends_at = Column(DateTime, nullable=True)
    subscription_status = Column(String(50), default="trialing")

    platforms = relationship("DeliveryPlatform", back_populates="user")
    orders = relationship("DeliveryOrder", back_populates="user")


class DeliveryPlatform(Base):
    __tablename__ = "dm_platforms"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("dm_users.id"), nullable=False)
    name = Column(String(100), nullable=False)  # doordash, ubereats, grubhub, custom
    display_name = Column(String(255), default="")
    commission_pct = Column(Float, default=25.0)
    delivery_fee_to_restaurant = Column(Float, default=0)
    marketing_fee_pct = Column(Float, default=0)
    payment_processing_pct = Column(Float, default=2.9)
    tablet_fee_monthly = Column(Float, default=0)
    notes = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    user = relationship("User", back_populates="platforms")
    orders = relationship("DeliveryOrder", back_populates="platform")


class DeliveryOrder(Base):
    __tablename__ = "dm_orders"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("dm_users.id"), nullable=False)
    platform_id = Column(Integer, ForeignKey("dm_platforms.id"), nullable=False)
    order_date = Column(String(50), default="")
    order_number = Column(String(100), default="")
    subtotal = Column(Float, default=0)
    commission = Column(Float, default=0)
    delivery_fee = Column(Float, default=0)
    marketing_fee = Column(Float, default=0)
    processing_fee = Column(Float, default=0)
    other_fees = Column(Float, default=0)
    tip = Column(Float, default=0)
    net_payout = Column(Float, default=0)
    food_cost = Column(Float, default=0)
    labor_cost = Column(Float, default=0)
    packaging_cost = Column(Float, default=0)
    true_profit = Column(Float, default=0)
    margin_pct = Column(Float, default=0)
    notes = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    user = relationship("User", back_populates="orders")
    platform = relationship("DeliveryPlatform", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "dm_order_items"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("dm_orders.id"), nullable=False)
    menu_item_name = Column(String(255), default="")
    quantity = Column(Integer, default=1)
    menu_price = Column(Float, default=0)
    food_cost = Column(Float, default=0)
    packaging_cost = Column(Float, default=0)

    order = relationship("DeliveryOrder", back_populates="items")

    @property
    def item_profit(self):
        total_fees_pct = 0.30
        revenue_after_fees = self.menu_price * self.quantity * (1 - total_fees_pct)
        total_cost = (self.food_cost + self.packaging_cost) * self.quantity
        return revenue_after_fees - total_cost


class MenuItem(Base):
    __tablename__ = "dm_menu_items"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("dm_users.id"), nullable=False)
    name = Column(String(255), nullable=False)
    category = Column(String(100), default="entree")
    dine_in_price = Column(Float, default=0)
    delivery_price = Column(Float, default=0)
    food_cost = Column(Float, default=0)
    packaging_cost = Column(Float, default=0.50)
    prep_time_min = Column(Integer, default=10)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Subscriber(Base):
    __tablename__ = "dm_subscribers"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False)
    source = Column(String(100), default="landing")
    subscribed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Unsubscribe(Base):
    __tablename__ = "dm_unsubscribes"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    unsubscribed_at = Column(DateTime, default=datetime.datetime.utcnow)
