"""
Imports products from wingedpennydesigns.com Shopify API into MongoDB.
Run once: python seed.py
Set MONGO_URL env var if not using local MongoDB.
"""
import asyncio
import json
import os
import urllib.request
from motor.motor_asyncio import AsyncIOMotorClient

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "arlene_avis")


def fetch_all_products():
    products = []
    page = 1
    while True:
        url = f"https://wingedpennydesigns.com/products.json?limit=250&page={page}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode())
        batch = data.get("products", [])
        if not batch:
            break
        products.extend(batch)
        if len(batch) < 250:
            break
        page += 1
    return products


def categorize(title):
    t = title.lower()
    if "earring" in t:
        return "earrings"
    if "necklace" in t or "pendant" in t or "choker" in t:
        return "necklaces"
    if "bracelet" in t or "wrap" in t:
        return "bracelets"
    return "other"


async def seed():
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]

    existing = await db.products.count_documents({})
    if existing > 0:
        print(f"Database already has {existing} products. Skipping.")
        print("Drop the products collection first to re-seed.")
        client.close()
        return

    print("Fetching products from Shopify...")
    shopify_products = fetch_all_products()
    print(f"Found {len(shopify_products)} products. Inserting...")

    docs = []
    for i, p in enumerate(shopify_products):
        title = p.get("title", "")
        images = [img["src"] for img in p.get("images", []) if img.get("src")]
        variants = p.get("variants", [])
        price = float(variants[0]["price"]) if variants else 0.0
        docs.append({
            "title": title,
            "category": categorize(title),
            "price": price,
            "description": p.get("body_html", ""),
            "images": images,
            "featured": i < 8,
            "active": True,
            "sort_order": i,
        })

    await db.products.insert_many(docs)
    print(f"Done. Inserted {len(docs)} products into '{DB_NAME}'.")
    client.close()


if __name__ == "__main__":
    asyncio.run(seed())
