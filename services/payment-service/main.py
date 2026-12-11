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
class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    txn_id: Mapped[str] = mapped_column(String(30), unique=True)
    order_ref: Mapped[str] = mapped_column(String(30), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    amount: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


app = make_app("payment-service")


class Pay(BaseModel):
    order_ref: str
    user_id: int
    amount: int = Field(gt=0)
    method: str
    upi_id: str = ""
    card_last4: str = ""


class Ref(BaseModel):
    order_ref: str


def out(p):
    return {c.name: getattr(p, c.name) for c in Payment.__table__.columns}


@app.post("/pay", tags=["internal"], dependencies=[Depends(internal_only)])
def pay(b: Pay, db=Depends(get_db)):
    """Simulated gateway. Test values: a UPI id containing 'fail' or a card ending 0000 is declined."""
    existing = db.scalar(select(Payment).where(Payment.order_ref == b.order_ref))
    if existing:  # retries from the order service must never charge twice
        return out(existing)
    if b.method == "COD":
        status, detail = "COD_PENDING", "Pay in cash when the order arrives"
    elif b.method == "UPI" and ("@" not in b.upi_id or "fail" in b.upi_id.lower()):
        status, detail = "FAILED", "UPI request was declined"
    elif b.method == "CARD" and b.card_last4 == "0000":
        status, detail = "FAILED", "Card was declined by the bank"
    elif b.method not in ("UPI", "CARD"):
        status, detail = "FAILED", "Unknown payment method"
    else:
        status, detail = "SUCCESS", "Payment received"
    p = Payment(txn_id="TXN" + secrets.token_hex(6).upper(), order_ref=b.order_ref, user_id=b.user_id,
                amount=b.amount, method=b.method, status=status, detail=detail)
    db.add(p)
    db.commit()
    log.info("payment %s order=%s status=%s amount=%s", p.txn_id, b.order_ref, status, b.amount)
    return out(p)


@app.post("/refund", tags=["internal"], dependencies=[Depends(internal_only)])
def refund(b: Ref, db=Depends(get_db)):
    p = db.scalar(select(Payment).where(Payment.order_ref == b.order_ref))
    if not p:
        raise HTTPException(404, "No payment for this order")
    if p.status == "SUCCESS":
        p.status, p.detail = "REFUNDED", "Refund started, reaches your account in 3-5 working days"
    elif p.status == "COD_PENDING":
        p.status, p.detail = "CANCELLED", "Cash on delivery order cancelled"
    db.commit()
    return out(p)


@app.post("/payments/{order_ref}/cod-paid", tags=["internal"], dependencies=[Depends(internal_only)])
def cod_paid(order_ref: str, db=Depends(get_db)):
    p = db.scalar(select(Payment).where(Payment.order_ref == order_ref))
    if p and p.status == "COD_PENDING":
        p.status, p.detail = "SUCCESS", "Cash collected on delivery"
        db.commit()
    return {"ok": True}


@app.get("/payments", tags=["transactions"])
def history(all: bool = False, user=Depends(current_user), db=Depends(get_db)):
    st = select(Payment).order_by(Payment.id.desc()).limit(200)
    if not (all and user.get("role") == "admin"):
        st = st.where(Payment.user_id == int(user["sub"]))
    return [out(p) for p in db.scalars(st)]
