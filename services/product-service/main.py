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
class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    brand: Mapped[str] = mapped_column(String(60), default="")
    category: Mapped[str] = mapped_column(String(40), index=True)
    price: Mapped[int] = mapped_column(Integer)  # rupees, GST included
    mrp: Mapped[int] = mapped_column(Integer)
    rating: Mapped[float] = mapped_column(Float, default=4.3)
    reviews: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text, default="")
    specs: Mapped[list] = mapped_column(JSON, default=list)
    colors: Mapped[list] = mapped_column(JSON, default=list)


def C(*pairs):
    return [{"n": n, "h": h} for n, h in pairs]


# Prices are rough street prices in rupees, GST included. Change them from the admin page.
CATALOG = [
    ("iPhone 17 Pro", "Apple", "Mobiles", 134900, 139900, 4.8, 2310,
     "Aluminium unibody, a very bright display and the quickest Apple chip yet.",
     ["6.3-inch Super Retina XDR, 120Hz", "A19 Pro chip", "48MP triple camera", "256GB storage"],
     C(("Silver", "#d9dbde"), ("Cosmic Orange", "#e0803a"), ("Deep Blue", "#2c3e6b"))),
    ("vivo X300 5G", "vivo", "Mobiles", 75999, 79999, 4.5, 1180,
     "ZEISS-tuned cameras and a huge battery for people who shoot everything.",
     ["6.3-inch AMOLED, 120Hz", "Dimensity flagship chip", "200MP ZEISS main camera", "90W FlashCharge"],
     C(("Glacier Blue", "#cfe8ee"), ("Midnight", "#1f2a3a"))),
    ("Samsung Galaxy S25 Ultra", "Samsung", "Mobiles", 129999, 134999, 4.7, 3405,
     "Built-in S Pen, titanium frame and a camera that zooms like a telescope.",
     ["6.9-inch Dynamic AMOLED 2X", "Snapdragon 8 Elite for Galaxy", "200MP quad camera", "5000 mAh, 45W"],
     C(("Titanium Black", "#2b2b2d"), ("Titanium Silverblue", "#9fb3c8"))),
    ("iPhone 17", "Apple", "Mobiles", 82900, 85900, 4.7, 4102,
     "The everyday iPhone, now with a smooth 120Hz screen.",
     ["6.3-inch Super Retina XDR, 120Hz", "A19 chip", "48MP dual camera", "256GB storage"],
     C(("Lavender", "#cfc6e6"), ("Sage", "#b6c9a8"), ("Black", "#2d2d30"))),
    ("iPhone Air", "Apple", "Mobiles", 119900, 124900, 4.4, 640,
     "The thinnest iPhone yet. Barely there in your pocket.",
     ["6.5-inch Super Retina XDR", "A19 Pro chip", "48MP single camera", "Ultra-thin titanium"],
     C(("Sky Blue", "#cfe3f5"), ("Space Black", "#2a2a2c"))),
    ("OnePlus 13", "OnePlus", "Mobiles", 69999, 72999, 4.6, 5210,
     "Fast, clean software and a battery that lasts two days.",
     ["6.82-inch LTPO AMOLED, 120Hz", "Snapdragon 8 Elite", "50MP Hasselblad triple camera", "6000 mAh, 100W"],
     C(("Arctic Dawn", "#ecebef"), ("Black Eclipse", "#1d1d20"), ("Midnight Ocean", "#27434f"))),
    ("Samsung Galaxy S25+", "Samsung", "Mobiles", 99999, 104999, 4.6, 1890,
     "The all-rounder in the Galaxy family. Compact enough, powerful enough.",
     ["6.7-inch Dynamic AMOLED 2X", "Snapdragon 8 Elite for Galaxy", "50MP triple camera", "4900 mAh, 45W"],
     C(("Navy", "#27407a"), ("Icyblue", "#bcd4ea"), ("Mint", "#b5dcc9"))),
    ("iQOO 15", "iQOO", "Mobiles", 72999, 76999, 4.5, 920,
     "Gaming first. Big cooling, big battery, big refresh rate.",
     ["6.85-inch AMOLED, 144Hz", "Snapdragon 8 Elite Gen 5", "50MP triple camera", "7000 mAh, 100W"],
     C(("Legend White", "#eeeeef"), ("Alpha Black", "#212125"))),
    ("realme GT 7T", "realme", "Mobiles", 34999, 37999, 4.3, 2760,
     "Flagship-class speed without the flagship bill.",
     ["6.78-inch AMOLED, 120Hz", "Dimensity 8400-Max", "50MP Sony camera", "7000 mAh, 120W"],
     C(("Ice Blue", "#bddcf0"), ("Racing Grey", "#4c5057"))),
    ("Nothing Phone (3a)", "Nothing", "Mobiles", 24999, 27999, 4.3, 3980,
     "See-through design with the Glyph light. Looks like nothing else.",
     ["6.77-inch AMOLED, 120Hz", "Snapdragon 7s Gen 3", "50MP triple camera", "5000 mAh, 50W"],
     C(("White", "#efeff0"), ("Black", "#1c1c1e"))),
    ("Redmi Note 14 Pro+ 5G", "Xiaomi", "Mobiles", 29999, 34999, 4.2, 8450,
     "Curved AMOLED, 200MP camera, and the best value on the shelf.",
     ["6.67-inch curved AMOLED, 120Hz", "Snapdragon 7s Gen 3", "200MP OIS camera", "5110 mAh, 90W"],
     C(("Spectre Blue", "#4e66c9"), ("Phantom Purple", "#8d6cc4"))),
    ("Google Pixel 9", "Google", "Mobiles", 74999, 79999, 4.5, 1330,
     "Clean Android, seven years of updates and the camera everyone talks about.",
     ["6.3-inch Actua OLED, 120Hz", "Tensor G4", "50MP dual camera", "7 years of updates"],
     C(("Peony", "#f1c9cf"), ("Obsidian", "#26272b"), ("Wintergreen", "#bfd5c4"))),
    ("Aashirvaad Shudh Chakki Atta 10kg", "Aashirvaad", "Grocery", 545, 590, 4.6, 12040,
     "Stone-ground whole wheat flour for soft phulkas every day.",
     ["10 kg pack", "100% whole wheat", "No maida"], C(("Pack", "#e9b44c"))),
    ("India Gate Basmati Rice 5kg", "India Gate", "Grocery", 749, 825, 4.5, 8120,
     "Long, fragrant grains that stay separate in biryani and pulao.",
     ["5 kg pack", "Aged basmati", "Extra long grain"], C(("Pack", "#d96f32"))),
    ("Tata Tea Gold 1kg", "Tata Tea", "Grocery", 585, 640, 4.6, 6670,
     "Rich, strong chai with a little bit of elaichi in every cup.",
     ["1 kg pack", "Assam leaf + long leaf", "Kadak blend"], C(("Pack", "#b5362b"))),
    ("Amul Pure Ghee 1L", "Amul", "Grocery", 735, 790, 4.8, 15200,
     "Slow-cooked desi ghee. Good on rotis, great in halwa.",
     ["1 litre tin", "Cow ghee", "Rich aroma"], C(("Pack", "#f0c13c"))),
    ("Campus Maxico Running Shoes", "Campus", "Shoes", 1499, 2299, 4.1, 9020,
     "Light daily runners, easy on the knees and the wallet.",
     ["Mesh upper", "EVA midsole", "Sizes UK 6-11"], C(("Navy", "#2c3f7d"))),
    ("Woodland Trek Leather Boots", "Woodland", "Shoes", 4295, 4995, 4.4, 5410,
     "Proper boots for the Sahyadris, Himachal or just Monday.",
     ["Genuine leather", "Rubber grip sole", "Sizes UK 6-11"], C(("Camel", "#b78247"))),
    ("Puma Softride Sneakers", "Puma", "Shoes", 2999, 4499, 4.2, 3480,
     "Cushioned everyday sneakers that go with everything.",
     ["Soft foam sole", "Breathable knit", "Sizes UK 6-11"], C(("Red", "#d1342f"))),
    ("Handmade Kolhapuri Chappals", "Kolhapur Karigars", "Shoes", 899, 1299, 4.5, 2210,
     "Vegetable-tanned leather, stitched by hand in Kolhapur.",
     ["Real leather", "Handmade", "Sizes UK 5-10"], C(("Tan", "#c28a52"))),
    ("Sheesham Wood Coffee Table", "Woodcraft Jaipur", "Furniture", 8499, 11999, 4.4, 860,
     "Solid sheesham with a hand-carved edge. Heavy, honest wood.",
     ["Solid sheesham", "90 x 50 x 45 cm", "Walnut finish"], C(("Walnut", "#7a4a2b"))),
    ("Block-print Three Seater Sofa", "Sanganer Home", "Furniture", 24999, 32999, 4.3, 410,
     "Hand block-printed cotton from Sanganer on a sturdy sal frame.",
     ["Sal wood frame", "Cotton cover", "3 seater"], C(("Indigo", "#314a8a"))),
    ("Cane Rocking Chair", "Cane & Co", "Furniture", 6499, 8999, 4.2, 530,
     "Woven cane back, teak legs. Built for slow Sunday afternoons.",
     ["Teak frame", "Hand-woven cane", "Cushion included"], C(("Natural", "#c99a5b"))),
    ("Teak Study Desk", "Woodcraft Jaipur", "Furniture", 12999, 16999, 4.5, 690,
     "Roomy desk with two drawers. Takes a laptop and three chai cups.",
     ["Solid teak", "120 x 60 cm", "2 drawers"], C(("Teak", "#9a6a3a"))),
]


def seed():
    with SessionLocal() as db:
        for n, brand, cat, price, mrp, rating, reviews, desc, specs, colors in CATALOG:
            if not db.scalar(select(Product.id).where(Product.name == n)):
                db.add(Product(name=n, brand=brand, category=cat, price=price, mrp=mrp, rating=rating,
                               reviews=reviews, description=desc, specs=specs, colors=colors))
        db.commit()


app = make_app("product-service", seed)


class ProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    brand: str = Field(default="", max_length=60)
    category: str = Field(min_length=2, max_length=40)
    price: int = Field(gt=0, le=10_000_000)
    mrp: int = Field(gt=0, le=10_000_000)
    rating: float = Field(default=4.3, ge=0, le=5)
    reviews: int = Field(default=0, ge=0)
    description: str = ""
    specs: list[str] = []
    colors: list[dict] = [{"n": "Default", "h": "#cccccc"}]


def out(p):
    return {c.name: getattr(p, c.name) for c in Product.__table__.columns}


@app.get("/products", tags=["catalog"])
def list_products(category: Optional[str] = None, q: Optional[str] = None, min_price: int = 0,
                  max_price: int = 10_000_000, sort: str = "featured", db=Depends(get_db)):
    st = select(Product).where(Product.price.between(min_price, max_price))
    if category:
        st = st.where(Product.category == category)
    if q:
        like = f"%{q.strip()}%"
        st = st.where(or_(Product.name.ilike(like), Product.brand.ilike(like), Product.category.ilike(like)))
    order = {"price_asc": Product.price.asc(), "price_desc": Product.price.desc(),
             "rating": Product.rating.desc()}.get(sort, Product.id.asc())
    return [out(p) for p in db.scalars(st.order_by(order))]


@app.get("/products/batch", tags=["catalog"])
def batch(ids: str, db=Depends(get_db)):
    wanted = [int(i) for i in ids.split(",") if i.strip().isdigit()][:100]
    return [out(p) for p in db.scalars(select(Product).where(Product.id.in_(wanted)))]


@app.get("/products/{pid}", tags=["catalog"])
def get_product(pid: int, db=Depends(get_db)):
    p = db.get(Product, pid)
    if not p:
        raise HTTPException(404, "Product not found")
    return out(p)


@app.get("/categories", tags=["catalog"])
def categories(db=Depends(get_db)):
    rows = db.execute(select(Product.category, func.count()).group_by(Product.category).order_by(func.min(Product.id)))
    return [{"name": n, "count": c} for n, c in rows]


@app.post("/products", status_code=201, tags=["admin"], dependencies=[Depends(admin_only)])
def create_product(b: ProductIn, db=Depends(get_db)):
    if db.scalar(select(Product.id).where(Product.name == b.name)):
        raise HTTPException(409, "A product with this name already exists")
    p = Product(**b.model_dump())
    db.add(p)
    db.commit()
    return out(p)


@app.put("/products/{pid}", tags=["admin"], dependencies=[Depends(admin_only)])
def update_product(pid: int, b: ProductIn, db=Depends(get_db)):
    p = db.get(Product, pid)
    if not p:
        raise HTTPException(404, "Product not found")
    for k, v in b.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return out(p)


@app.delete("/products/{pid}", tags=["admin"], dependencies=[Depends(admin_only)])
def delete_product(pid: int, db=Depends(get_db)):
    p = db.get(Product, pid)
    if not p:
        raise HTTPException(404, "Product not found")
    db.delete(p)
    db.commit()
    return {"deleted": pid}
