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
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(15), default="")
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10), default="customer")
    addresses: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${digest}"


def check_pw(password, stored):
    salt = stored.split("$")[0]
    return hmac.compare_digest(hash_pw(password, salt), stored)


def seed():
    with SessionLocal() as db:
        if not db.scalar(select(User).where(User.role == "admin")):
            db.add(User(name="CloudCart Admin", email="admin@cloudcart.in",
                        password_hash=hash_pw(os.getenv("ADMIN_PASSWORD", "Admin@123")), role="admin"))
            db.commit()


app = make_app("user-service", seed)


class Address(BaseModel):
    name: str = Field(max_length=80)
    phone: str = Field(pattern=r"^[6-9]\d{9}$")
    line1: str = Field(max_length=160)
    city: str = Field(max_length=60)
    state: str = Field(max_length=60)
    pincode: str = Field(pattern=r"^[1-9]\d{5}$")


class Register(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=120)
    password: str = Field(min_length=8, max_length=100)
    phone: str = Field(default="", pattern=r"^([6-9]\d{9})?$")


class Login(BaseModel):
    email: str
    password: str


class Profile(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    phone: Optional[str] = Field(default=None, pattern=r"^([6-9]\d{9})?$")
    addresses: Optional[list[Address]] = None


def public(u):
    return {"id": u.id, "name": u.name, "email": u.email, "phone": u.phone, "role": u.role,
            "addresses": u.addresses or []}


def issue_token(u):
    claims = {"sub": str(u.id), "name": u.name, "email": u.email, "role": u.role,
              "exp": now() + timedelta(hours=12)}
    return jwt.encode(claims, JWT_SECRET, algorithm="HS256")


@app.post("/register", status_code=201, tags=["auth"])
def register(b: Register, db=Depends(get_db)):
    email = b.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "This email is already registered, try logging in")
    u = User(name=b.name.strip(), email=email, phone=b.phone, password_hash=hash_pw(b.password))
    db.add(u)
    db.commit()
    return {"token": issue_token(u), "user": public(u)}


@app.post("/login", tags=["auth"])
def login(b: Login, db=Depends(get_db)):
    u = db.scalar(select(User).where(User.email == b.email.lower()))
    if not u or not check_pw(b.password, u.password_hash):
        raise HTTPException(401, "Email or password is wrong")
    return {"token": issue_token(u), "user": public(u)}


@app.get("/me", tags=["profile"])
def me(claims=Depends(current_user), db=Depends(get_db)):
    u = db.get(User, int(claims["sub"]))
    if not u:
        raise HTTPException(404, "Account not found")
    return public(u)


@app.put("/me", tags=["profile"])
def update_me(b: Profile, claims=Depends(current_user), db=Depends(get_db)):
    u = db.get(User, int(claims["sub"]))
    if not u:
        raise HTTPException(404, "Account not found")
    if b.name is not None:
        u.name = b.name.strip()
    if b.phone is not None:
        u.phone = b.phone
    if b.addresses is not None:
        u.addresses = [a.model_dump() for a in b.addresses][:5]
    db.commit()
    return public(u)
