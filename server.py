from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel
from typing import Optional, List
from contextlib import asynccontextmanager
from bson import ObjectId
import stripe
import os

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "arlene_avis")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")

stripe.api_key = STRIPE_SECRET_KEY

db = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global db
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]
    yield
    client.close()


app = FastAPI(lifespan=lifespan)


def check_admin(password: str):
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")


def doc(d):
    if d:
        d["id"] = str(d.pop("_id"))
    return d


class ProductCreate(BaseModel):
    title: str
    category: str
    price: float
    description: str = ""
    images: List[str] = []
    featured: bool = False
    active: bool = True
    sort_order: int = 0


class ProductUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = None
    description: Optional[str] = None
    images: Optional[List[str]] = None
    featured: Optional[bool] = None
    active: Optional[bool] = None
    sort_order: Optional[int] = None


class OrderCreate(BaseModel):
    payment_intent_id: str
    items: List[dict]
    subtotal: float
    customer_name: str
    customer_email: str
    shipping_address: dict


@app.get("/api/config")
async def get_config():
    return {"stripe_publishable_key": STRIPE_PUBLISHABLE_KEY}


@app.get("/api/products")
async def get_products(category: Optional[str] = None):
    query = {"active": True}
    if category and category != "all":
        query["category"] = category
    cursor = db.products.find(query).sort("sort_order", 1)
    return [doc(p) async for p in cursor]


@app.get("/api/products/{product_id}")
async def get_product(product_id: str):
    try:
        p = await db.products.find_one({"_id": ObjectId(product_id)})
    except Exception:
        raise HTTPException(404, "Not found")
    if not p:
        raise HTTPException(404, "Not found")
    return doc(p)


@app.get("/api/categories")
async def get_categories():
    return ["earrings", "necklaces", "bracelets", "other"]


@app.post("/api/create-payment-intent")
async def create_payment_intent(request: Request):
    body = await request.json()
    amount = int(round(body.get("amount", 0) * 100))
    if amount < 50:
        raise HTTPException(400, "Amount too low")
    intent = stripe.PaymentIntent.create(
        amount=amount,
        currency="usd",
        automatic_payment_methods={"enabled": True},
    )
    return {"client_secret": intent.client_secret}


@app.post("/api/orders")
async def create_order(order: OrderCreate):
    try:
        intent = stripe.PaymentIntent.retrieve(order.payment_intent_id)
        if intent.status != "succeeded":
            raise HTTPException(400, "Payment not completed")
    except stripe.error.StripeError as e:
        raise HTTPException(400, str(e))

    existing = await db.orders.find_one({"payment_intent_id": order.payment_intent_id})
    if existing:
        return {"id": str(existing["_id"]), "status": "ok"}

    data = order.dict()
    data["status"] = "paid"
    result = await db.orders.insert_one(data)
    return {"id": str(result.inserted_id), "status": "ok"}


@app.get("/api/admin/products")
async def admin_get_products(password: str = Query(...)):
    check_admin(password)
    cursor = db.products.find({}).sort("sort_order", 1)
    return [doc(p) async for p in cursor]


@app.post("/api/admin/products")
async def admin_create_product(product: ProductCreate, password: str = Query(...)):
    check_admin(password)
    count = await db.products.count_documents({})
    data = product.dict()
    data["sort_order"] = count
    result = await db.products.insert_one(data)
    created = await db.products.find_one({"_id": result.inserted_id})
    return doc(created)


@app.put("/api/admin/products/{product_id}")
async def admin_update_product(product_id: str, product: ProductUpdate, password: str = Query(...)):
    check_admin(password)
    update = {k: v for k, v in product.dict().items() if v is not None}
    if not update:
        raise HTTPException(400, "Nothing to update")
    await db.products.update_one({"_id": ObjectId(product_id)}, {"$set": update})
    updated = await db.products.find_one({"_id": ObjectId(product_id)})
    return doc(updated)


@app.delete("/api/admin/products/{product_id}")
async def admin_delete_product(product_id: str, password: str = Query(...)):
    check_admin(password)
    await db.products.delete_one({"_id": ObjectId(product_id)})
    return {"deleted": product_id}


@app.put("/api/admin/reorder")
async def admin_reorder(request: Request, password: str = Query(...)):
    check_admin(password)
    body = await request.json()
    for i, pid in enumerate(body.get("order", [])):
        await db.products.update_one({"_id": ObjectId(pid)}, {"$set": {"sort_order": i}})
    return {"ok": True}


@app.get("/api/admin/orders")
async def admin_get_orders(password: str = Query(...)):
    check_admin(password)
    cursor = db.orders.find({}).sort("_id", -1)
    orders = []
    async for o in cursor:
        o["id"] = str(o.pop("_id"))
        orders.append(o)
    return orders


@app.put("/api/admin/orders/{order_id}")
async def admin_update_order(order_id: str, request: Request, password: str = Query(...)):
    check_admin(password)
    body = await request.json()
    await db.orders.update_one({"_id": ObjectId(order_id)}, {"$set": body})
    return {"ok": True}


app.mount("/", StaticFiles(directory="static", html=True), name="static")
