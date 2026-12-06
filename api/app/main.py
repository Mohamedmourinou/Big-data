from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pymongo import AsyncMongoClient

from app.config import get_settings

NUTRIENTS = ("energy_kcal", "fat", "saturated_fat", "sugars", "salt", "fiber", "proteins")
SUMMARY = {
    "name": 1, "brand": 1, "nutriscore_grade": 1, "nova_group": 1, "image_url": 1, "category_name": 1,
    "scans": 1, **dict.fromkeys(NUTRIENTS, 1),
}  # fmt: skip


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    client = AsyncMongoClient(settings.mongo_url)
    app.state.db = client[settings.mongo_db]
    yield
    await client.close()


app = FastAPI(title="Alternatives plus saines", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_methods=["GET"])


def public(doc: dict) -> dict:
    doc["code"] = doc.pop("_id")
    return doc


@app.get("/api/health")
async def health(request: Request) -> dict:
    await request.app.state.db.command("ping")
    return {"status": "ok"}


@app.get("/api/search")
async def search(
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[dict]:
    """Search by barcode or by words of the name / brand."""
    products = request.app.state.db.products
    q = q.strip()
    if q.isdigit():
        doc = await products.find_one({"_id": q}, SUMMARY)
        return [public(doc)] if doc else []
    # Text relevance alone favours short names ("Nutella" from a reseller over the real one):
    # weight it by popularity, and prefer products that have a Nutri-Score.
    rank = {
        "$multiply": [
            {"$meta": "textScore"},
            {"$ln": {"$add": [{"$ifNull": ["$scans", 0]}, 2]}},
            {"$cond": [{"$ifNull": ["$nutriscore_grade", False]}, 1.5, 1]},
        ]
    }
    cursor = await products.aggregate(
        [
            {"$match": {"$text": {"$search": q}}},
            {"$addFields": {"rank": rank}},
            {"$sort": {"rank": -1, "_id": 1}},
            {"$limit": limit},
            {"$project": SUMMARY},
        ]
    )
    return [public(doc) for doc in await cursor.to_list(limit)]


def differences(source: dict, alternative: dict) -> dict[str, float]:
    """alternative - source, per 100 g, when both values are known."""
    return {
        n: round(alternative[n] - source[n], 2)
        for n in NUTRIENTS
        if source.get(n) is not None and alternative.get(n) is not None
    }


@app.get("/api/products/{code}")
async def product(request: Request, code: str) -> dict:
    db = request.app.state.db
    doc = await db.products.find_one({"_id": code})
    if doc is None:
        raise HTTPException(404, "Produit inconnu")
    ranked = doc.pop("alternatives", [])
    found = {d["_id"]: d async for d in db.products.find({"_id": {"$in": [a["code"] for a in ranked]}}, SUMMARY)}
    alternatives = []
    for a in ranked:
        if alt := found.get(a["code"]):
            alternatives.append({**public(alt), **a, "differences": differences(doc, alt)})
    category = None
    if doc.get("comparable_category"):
        category = await db.categories.find_one({"_id": doc["comparable_category"]})
        if category:
            category["tag"] = category.pop("_id")
    return {"product": public(doc), "category": category, "alternatives": alternatives}


@app.get("/api/stats")
async def stats(request: Request) -> dict:
    meta = await request.app.state.db.meta.find_one({"_id": "pipeline"}, {"_id": 0})
    if meta is None:
        raise HTTPException(503, "Données pas encore chargées : lancez python -m app.load")
    return meta
