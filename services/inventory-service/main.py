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
SEED_COUNT = int(os.getenv("SEED_PRODUCT_COUNT", "24"))


class Stock(Base):
    __tablename__ = "stock"
    product_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    qty: Mapped[int] = mapped_column(Integer, default=0)
    low_threshold: Mapped[int] = mapped_column(Integer, default=5)


def seed():
    with SessionLocal() as db:
        for pid in range(1, SEED_COUNT + 1):
            if not db.get(Stock, pid):
                db.add(Stock(product_id=pid, qty=4 if pid % 7 == 0 else 30 + (pid * 3) % 40))
        db.commit()


app = make_app("inventory-service", seed)


class Line(BaseModel):
    product_id: int
    qty: int = Field(gt=0, le=50)


class Lines(BaseModel):
    items: list[Line]


class Restock(BaseModel):
    qty: int = Field(gt=0, le=100_000)


@app.get("/stock", tags=["stock"])
def all_stock(db=Depends(get_db)):
    return {s.product_id: s.qty for s in db.scalars(select(Stock))}


@app.get("/stock/low", tags=["stock"], dependencies=[Depends(admin_only)])
def low_stock(db=Depends(get_db)):
    rows = db.scalars(select(Stock).where(Stock.qty <= Stock.low_threshold).order_by(Stock.qty))
    return [{"product_id": s.product_id, "qty": s.qty, "threshold": s.low_threshold} for s in rows]


@app.get("/stock/{pid}", tags=["stock"])
def one_stock(pid: int, db=Depends(get_db)):
    s = db.get(Stock, pid)
    return {"product_id": pid, "qty": s.qty if s else 0}


@app.post("/stock/reserve", tags=["internal"], dependencies=[Depends(internal_only)])
def reserve(b: Lines, db=Depends(get_db)):
    """All-or-nothing decrement. The qty >= n guard inside the UPDATE is what stops overselling."""
    for line in b.items:
        res = db.execute(update(Stock).where(Stock.product_id == line.product_id, Stock.qty >= line.qty)
                         .values(qty=Stock.qty - line.qty))
        if res.rowcount != 1:
            db.rollback()
            raise HTTPException(409, {"message": f"Stock ran out for product #{line.product_id}",
                                      "product_id": line.product_id})
    db.commit()
    ids = [line.product_id for line in b.items]
    for s in db.scalars(select(Stock).where(Stock.product_id.in_(ids))):
        if s.qty <= s.low_threshold:
            log.warning("LOW_STOCK product_id=%s qty=%s", s.product_id, s.qty)
    return {"reserved": True}


@app.post("/stock/release", tags=["internal"], dependencies=[Depends(internal_only)])
def release(b: Lines, db=Depends(get_db)):
    for line in b.items:
        db.execute(update(Stock).where(Stock.product_id == line.product_id).values(qty=Stock.qty + line.qty))
    db.commit()
    return {"released": True}


@app.post("/stock/{pid}/restock", tags=["admin"], dependencies=[Depends(admin_only)])
def restock(pid: int, b: Restock, db=Depends(get_db)):
    s = db.get(Stock, pid)
    if not s:
        s = Stock(product_id=pid, qty=0)
        db.add(s)
    s.qty += b.qty
    db.commit()
    return {"product_id": pid, "qty": s.qty}
