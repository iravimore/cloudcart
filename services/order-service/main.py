"""Common setup (database, auth, app factory).

This block is copied into every service so each image stays self-contained.
"""
import hashlib
import hmac
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import jwt
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import (JSON, DateTime, Float, Integer, String, Text,
                        UniqueConstraint, create_engine, func, or_, select,
                        text, update)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
log = logging.getLogger("cloudcart")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./cloudcart.db")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me-in-production-0123456789")
INTERNAL_KEY = os.getenv("INTERNAL_KEY", "dev-internal-key")
INTERNAL = {"X-Internal-Key": INTERNAL_KEY}

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    **({"connect_args": {"check_same_thread": False}} if DATABASE_URL.startswith("sqlite") else {}),
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def now():
    return datetime.now(timezone.utc)


def get_db():
    with SessionLocal() as session:
        yield session


@contextmanager
def startup_lock():
    """Stops replicas that start together from creating tables or seeding at the same time."""
    if engine.dialect.name != "postgresql":
        yield
        return
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(7342)"))
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(7342)"))
            conn.commit()


def bootstrap(seed):
    for attempt in range(40):
        try:
            with startup_lock():
                Base.metadata.create_all(engine)
                seed()
            return
        except Exception as exc:  # database still booting
            log.warning("waiting for database (%s): %s", attempt + 1, exc)
            time.sleep(2)
    raise RuntimeError("database unavailable")


def make_app(name, seed=lambda: None):
    @asynccontextmanager
    async def lifespan(_):
        bootstrap(seed)
        yield

    app = FastAPI(title=f"CloudCart {name}", version="1.0.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.get("/health", tags=["ops"])
    def health():
        return {"status": "ok", "service": name}

    return app


def current_user(authorization: str = Header(default="")):
    try:
        return jwt.decode(authorization.removeprefix("Bearer ").strip(), JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired, please log in again")


def admin_only(user=Depends(current_user)):
    if user.get("role") != "admin":
        raise HTTPException(403, "Admins only")
    return user


def internal_only(x_internal_key: str = Header(default="")):
    if not hmac.compare_digest(x_internal_key.encode(), INTERNAL_KEY.encode()):
        raise HTTPException(403, "Internal endpoint")


def call(method, url, retries=3, **kwargs):
    """HTTP call to a sibling service with exponential backoff on 5xx / network errors."""
    for attempt in range(retries):
        try:
            resp = httpx.request(method, url, timeout=5, **kwargs)
            if resp.status_code < 500:
                return resp
            log.warning("%s %s -> %s (try %s)", method, url, resp.status_code, attempt + 1)
        except httpx.TransportError as exc:
            log.warning("%s %s failed: %s (try %s)", method, url, exc, attempt + 1)
        time.sleep(0.3 * 2 ** attempt)
    raise HTTPException(503, "A backend service is busy, please try again")


# ---------------------------------------------------------------- service code
CART_URL = os.getenv("CART_URL", "http://cart-service:8000")
INVENTORY_URL = os.getenv("INVENTORY_URL", "http://inventory-service:8000")
PAYMENT_URL = os.getenv("PAYMENT_URL", "http://payment-service:8000")
NOTIFICATION_URL = os.getenv("NOTIFICATION_URL", "")  # API Gateway -> Lambda, empty = just log
NOTIFY_TOKEN = os.getenv("NOTIFY_TOKEN", "change-me-notify-token")

FLOW = ["CONFIRMED", "PACKED", "SHIPPED", "OUT_FOR_DELIVERY", "DELIVERED"]


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("user_id", "idem_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(120))
    items: Mapped[list] = mapped_column(JSON)
    subtotal: Mapped[int] = mapped_column(Integer)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer)
    coupon: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="CONFIRMED")
    payment_method: Mapped[str] = mapped_column(String(10))
    payment_status: Mapped[str] = mapped_column(String(16))
    txn_id: Mapped[str] = mapped_column(String(30), default="")
    address: Mapped[dict] = mapped_column(JSON)
    idem_key: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


app = make_app("order-service")


class Addr(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(pattern=r"^[6-9]\d{9}$")
    line1: str = Field(min_length=3, max_length=160)
    city: str = Field(min_length=2, max_length=60)
    state: str = Field(min_length=2, max_length=60)
    pincode: str = Field(pattern=r"^[1-9]\d{5}$")


class Checkout(BaseModel):
    address: Addr
    method: str = Field(pattern=r"^(UPI|CARD|COD)$")
    upi_id: str = ""
    card_last4: str = Field(default="", pattern=r"^(\d{4})?$")


class NewStatus(BaseModel):
    status: str


def out(o):
    return {c.name: getattr(o, c.name) for c in Order.__table__.columns if c.name != "idem_key"}


def notify(kind, o):
    log.info("notify kind=%s order=%s", kind, o.order_no)
    if not NOTIFICATION_URL:
        return
    try:
        httpx.post(NOTIFICATION_URL, timeout=4, headers={"X-Notify-Token": NOTIFY_TOKEN},
                   json={"type": kind, "order_no": o.order_no, "email": o.email, "name": o.name,
                         "total": o.total, "status": o.status, "payment_method": o.payment_method})
    except httpx.HTTPError as exc:  # never fail an order because an email could not be sent
        log.warning("notification failed: %s", exc)


def release(lines):
    call("POST", f"{INVENTORY_URL}/stock/release", json={"items": lines}, headers=INTERNAL)


@app.post("/orders", status_code=201, tags=["orders"])
def place_order(b: Checkout, bg: BackgroundTasks, idempotency_key: str = Header(min_length=8, max_length=64),
                authorization: str = Header(default=""), user=Depends(current_user), db=Depends(get_db)):
    uid = int(user["sub"])
    # Idempotency: the same key from the same user always returns the same order.
    old = db.scalar(select(Order).where(Order.user_id == uid, Order.idem_key == idempotency_key))
    if old:
        return out(old)

    cart = call("GET", f"{CART_URL}/cart", headers={"Authorization": authorization}).json()
    if not cart["items"]:
        raise HTTPException(400, "Your cart is empty")
    lines = [{"product_id": i["product_id"], "qty": i["qty"]} for i in cart["items"]]

    r = call("POST", f"{INVENTORY_URL}/stock/reserve", json={"items": lines}, headers=INTERNAL)
    if r.status_code == 409:
        raise HTTPException(409, r.json()["detail"])
    if r.status_code >= 400:
        raise HTTPException(502, "Inventory is unavailable right now")

    digest = hashlib.sha1(f"{uid}:{idempotency_key}".encode()).hexdigest()[:8].upper()
    order_no = f"CC-{now():%y%m}-{digest}"
    try:
        pay = call("POST", f"{PAYMENT_URL}/pay", headers=INTERNAL, json={
            "order_ref": order_no, "user_id": uid, "amount": cart["total"], "method": b.method,
            "upi_id": b.upi_id, "card_last4": b.card_last4}).json()
    except HTTPException:
        release(lines)
        raise
    if pay["status"] == "FAILED":
        release(lines)
        raise HTTPException(402, f"Payment failed: {pay['detail']}. Your cart is safe, please try again.")

    o = Order(order_no=order_no, user_id=uid, name=user["name"], email=user["email"], items=cart["items"],
              subtotal=cart["subtotal"], discount=cart["discount"], total=cart["total"], coupon=cart["coupon"],
              payment_method=b.method, payment_status=pay["status"], txn_id=pay["txn_id"],
              address=b.address.model_dump(), idem_key=idempotency_key)
    db.add(o)
    try:
        db.commit()
    except IntegrityError:  # two identical requests raced; keep the first order
        db.rollback()
        release(lines)
        return out(db.scalar(select(Order).where(Order.user_id == uid, Order.idem_key == idempotency_key)))

    call("DELETE", f"{CART_URL}/cart", headers={"Authorization": authorization})
    bg.add_task(notify, "ORDER_CONFIRMED", o)
    return out(o)


@app.get("/orders", tags=["orders"])
def my_orders(all: bool = False, user=Depends(current_user), db=Depends(get_db)):
    st = select(Order).order_by(Order.id.desc()).limit(200)
    if not (all and user.get("role") == "admin"):
        st = st.where(Order.user_id == int(user["sub"]))
    return [out(o) for o in db.scalars(st)]


def owned(db, order_no, user):
    o = db.scalar(select(Order).where(Order.order_no == order_no))
    if not o or (o.user_id != int(user["sub"]) and user.get("role") != "admin"):
        raise HTTPException(404, "Order not found")
    return o


@app.get("/orders/{order_no}", tags=["orders"])
def get_order(order_no: str, user=Depends(current_user), db=Depends(get_db)):
    return out(owned(db, order_no, user))


@app.post("/orders/{order_no}/cancel", tags=["orders"])
def cancel(order_no: str, bg: BackgroundTasks, user=Depends(current_user), db=Depends(get_db)):
    o = owned(db, order_no, user)
    if o.status not in ("CONFIRMED", "PACKED"):
        raise HTTPException(400, "This order has already shipped and can't be cancelled")
    release([{"product_id": i["product_id"], "qty": i["qty"]} for i in o.items])
    r = call("POST", f"{PAYMENT_URL}/refund", json={"order_ref": o.order_no}, headers=INTERNAL)
    o.status = "CANCELLED"
    o.payment_status = r.json().get("status", o.payment_status) if r.status_code == 200 else o.payment_status
    db.commit()
    bg.add_task(notify, "ORDER_CANCELLED", o)
    return out(o)


@app.put("/orders/{order_no}/status", tags=["admin"], dependencies=[Depends(admin_only)])
def set_status(order_no: str, b: NewStatus, bg: BackgroundTasks, db=Depends(get_db)):
    o = db.scalar(select(Order).where(Order.order_no == order_no))
    if not o:
        raise HTTPException(404, "Order not found")
    if o.status == "CANCELLED" or b.status not in FLOW:
        raise HTTPException(400, f"Status must be one of {', '.join(FLOW)}")
    o.status = b.status
    if b.status == "DELIVERED" and o.payment_method == "COD":
        call("POST", f"{PAYMENT_URL}/payments/{o.order_no}/cod-paid", headers=INTERNAL)
        o.payment_status = "SUCCESS"
    db.commit()
    bg.add_task(notify, "ORDER_" + b.status, o)
    return out(o)
