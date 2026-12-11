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
PRODUCT_URL = os.getenv("PRODUCT_URL", "http://product-service:8000")
MAX_QTY = 10

COUPONS = {
    "CLOUD12": {"type": "pct", "value": 12, "cap": 5000, "min": 0, "label": "12% off, up to ₹5,000"},
    "NAMASTE10": {"type": "pct", "value": 10, "cap": 3000, "min": 999, "label": "10% off above ₹999, up to ₹3,000"},
    "FESTIVE500": {"type": "flat", "value": 500, "min": 5000, "label": "Flat ₹500 off above ₹5,000"},
}


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("user_id", "product_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    product_id: Mapped[int] = mapped_column(Integer)
    qty: Mapped[int] = mapped_column(Integer, default=1)


class CartMeta(Base):
    __tablename__ = "cart_meta"
    user_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    coupon: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)


app = make_app("cart-service")


def summary(db, uid):
    items = db.scalars(select(CartItem).where(CartItem.user_id == uid).order_by(CartItem.id)).all()
    lines, subtotal = [], 0
    if items:
        r = call("GET", f"{PRODUCT_URL}/products/batch", params={"ids": ",".join(str(i.product_id) for i in items)})
        products = {p["id"]: p for p in r.json()}
        for i in items:
            p = products.get(i.product_id)
            if not p:
                continue
            amount = p["price"] * i.qty
            subtotal += amount
            lines.append({"product_id": p["id"], "name": p["name"], "brand": p["brand"], "category": p["category"],
                          "colors": p["colors"], "price": p["price"], "mrp": p["mrp"], "qty": i.qty,
                          "line_total": amount})
    meta = db.get(CartMeta, uid)
    code = meta.coupon if meta else None
    c = COUPONS.get(code or "")
    discount = 0
    if c and subtotal >= c["min"]:
        discount = min(c["cap"], subtotal * c["value"] // 100) if c["type"] == "pct" else min(c["value"], subtotal)
    return {"items": lines, "count": sum(x["qty"] for x in lines), "subtotal": subtotal, "discount": discount,
            "total": subtotal - discount, "coupon": code if discount else None}


class Add(BaseModel):
    product_id: int
    qty: int = Field(default=1, ge=1, le=MAX_QTY)


class SetQty(BaseModel):
    qty: int = Field(ge=0, le=MAX_QTY)


class Code(BaseModel):
    code: str = Field(max_length=20)


def uid_of(user):
    return int(user["sub"])


@app.get("/coupons", tags=["coupons"])
def coupons():
    return [{"code": k, "label": v["label"]} for k, v in COUPONS.items()]


@app.get("/cart", tags=["cart"])
def get_cart(user=Depends(current_user), db=Depends(get_db)):
    return summary(db, uid_of(user))


@app.post("/cart/items", tags=["cart"])
def add_item(b: Add, user=Depends(current_user), db=Depends(get_db)):
    if call("GET", f"{PRODUCT_URL}/products/{b.product_id}").status_code != 200:
        raise HTTPException(404, "That product is no longer available")
    uid = uid_of(user)
    item = db.scalar(select(CartItem).where(CartItem.user_id == uid, CartItem.product_id == b.product_id))
    if item:
        item.qty = min(MAX_QTY, item.qty + b.qty)
    else:
        db.add(CartItem(user_id=uid, product_id=b.product_id, qty=b.qty))
    db.commit()
    return summary(db, uid)


@app.put("/cart/items/{pid}", tags=["cart"])
def set_qty(pid: int, b: SetQty, user=Depends(current_user), db=Depends(get_db)):
    uid = uid_of(user)
    item = db.scalar(select(CartItem).where(CartItem.user_id == uid, CartItem.product_id == pid))
    if item:
        if b.qty == 0:
            db.delete(item)
        else:
            item.qty = b.qty
        db.commit()
    return summary(db, uid)


@app.delete("/cart/items/{pid}", tags=["cart"])
def remove_item(pid: int, user=Depends(current_user), db=Depends(get_db)):
    return set_qty(pid, SetQty(qty=0), user, db)


@app.delete("/cart", tags=["cart"])
def clear_cart(user=Depends(current_user), db=Depends(get_db)):
    uid = uid_of(user)
    for item in db.scalars(select(CartItem).where(CartItem.user_id == uid)):
        db.delete(item)
    meta = db.get(CartMeta, uid)
    if meta:
        db.delete(meta)
    db.commit()
    return summary(db, uid)


@app.post("/cart/coupon", tags=["coupons"])
def apply_coupon(b: Code, user=Depends(current_user), db=Depends(get_db)):
    uid, code = uid_of(user), b.code.strip().upper()
    c = COUPONS.get(code)
    if not c:
        raise HTTPException(400, "That coupon code doesn't exist")
    current = summary(db, uid)
    if current["subtotal"] < c["min"]:
        raise HTTPException(400, f"Add items worth ₹{c['min']:,} to use {code}")
    meta = db.get(CartMeta, uid) or CartMeta(user_id=uid)
    meta.coupon = code
    db.add(meta)
    db.commit()
    return summary(db, uid)


@app.delete("/cart/coupon", tags=["coupons"])
def remove_coupon(user=Depends(current_user), db=Depends(get_db)):
    uid = uid_of(user)
    meta = db.get(CartMeta, uid)
    if meta:
        db.delete(meta)
        db.commit()
    return summary(db, uid)
