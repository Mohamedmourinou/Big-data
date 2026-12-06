"""Loader + API on a real MongoDB (docker compose up -d mongo), with a tiny pipeline output."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pymongo import AsyncMongoClient, MongoClient
from pymongo.errors import PyMongoError

from app.load import load
from app.main import app

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27018")
DB = "foodalt_test"


def product(code, name, grade, sugars, **extra):
    return {
        "code": code, "name": name, "brand": extra.get("brand", "Marque"), "category": "en:spreads",
        "comparable_category": "en:spreads", "nutriscore_grade": grade, "nutriscore_score": extra.get("score", 10),
        "nova_group": 4, "energy_kcal": 500.0, "fat": 30.0, "saturated_fat": extra.get("saturated_fat", 10.0),
        "sugars": sugars, "salt": 0.1, "fiber": None, "proteins": 6.0, "additives_n": 1,
        "scans": extra.get("scans", 10), "image_url": None, "sugars_pct": 0.5, "salt_pct": 0.5,
        "saturated_fat_pct": 0.5,
    }  # fmt: skip


def write_pipeline_output(root: Path) -> None:
    products = [
        product("3000000000001", "Pâte à tartiner chocolat noisettes", "e", 56.0, brand="Ferro", scans=900),
        product("3000000000002", "Pâte à tartiner noisettes cacao", "c", 40.0, brand="Bonne", saturated_fat=4.0),
        product("3000000000003", "Purée d'amandes", "a", 4.0, brand="Nature"),
    ]
    (root / "silver" / "products").mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(products), root / "silver" / "products" / "part-0.parquet")

    alternatives = [
        {"source_code": "3000000000001", "rank": 1, "alt_code": "3000000000002", "score": 0.6,
         "ingredient_similarity": 0.75, "name_similarity": 0.6, "grade_gain": 2},
        {"source_code": "3000000000001", "rank": 2, "alt_code": "3000000000003", "score": 0.3,
         "ingredient_similarity": 0.0, "name_similarity": 0.0, "grade_gain": 4},
    ]  # fmt: skip
    for strategy in ("balanced", "random"):
        folder = root / "gold" / "alternatives" / f"strategy={strategy}"
        folder.mkdir(parents=True)
        rows = alternatives if strategy == "balanced" else alternatives[::-1]
        pq.write_table(pa.Table.from_pylist(rows), folder / "part-0.parquet")

    (root / "gold" / "categories").mkdir(parents=True)
    category = {"tag": "en:spreads", "name": "Pâtes à tartiner", "products": 3, "grade_a": 1, "grade_b": 0,
                "grade_c": 1, "grade_d": 0, "grade_e": 1, "median_sugars": 40.0, "median_salt": 0.1,
                "median_saturated_fat": 4.0}  # fmt: skip
    pq.write_table(pa.Table.from_pylist([category]), root / "gold" / "categories" / "part-0.parquet")
    (root / "gold" / "quality_report.json").write_text(json.dumps({"checks": []}))


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=1500)
    try:
        client.admin.command("ping")
    except PyMongoError:
        pytest.skip(f"MongoDB unreachable at {MONGO_URL} (docker compose up -d mongo)")
    client.drop_database(DB)
    root = tmp_path_factory.mktemp("data")
    write_pipeline_output(root)
    meta = load(root, client[DB], "balanced")
    yield meta
    client.drop_database(DB)
    client.close()


@pytest.fixture
async def api(loaded):
    client = AsyncMongoClient(MONGO_URL)
    app.state.db = client[DB]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        yield http
    await client.close()


def test_load_summary(loaded):
    assert loaded["products"] == 3
    assert loaded["products_with_alternatives"] == 1
    assert loaded["grades"] == {"a": 1, "c": 1, "e": 1}


async def test_search_by_words_and_barcode(api):
    response = await api.get("/api/search", params={"q": "pâte tartiner"})
    assert response.status_code == 200
    codes = [p["code"] for p in response.json()]
    assert set(codes) == {"3000000000001", "3000000000002"}
    assert codes[0] == "3000000000001"  # the most scanned first

    by_barcode = (await api.get("/api/search", params={"q": "3000000000003"})).json()
    assert [p["name"] for p in by_barcode] == ["Purée d'amandes"]
    assert (await api.get("/api/search", params={"q": "9999999999999"})).json() == []


async def test_product_with_ranked_alternatives(api):
    body = (await api.get("/api/products/3000000000001")).json()
    assert body["product"]["name"] == "Pâte à tartiner chocolat noisettes"
    assert body["product"]["category_name"] == "Pâtes à tartiner"
    assert body["category"]["median_sugars"] == 40.0
    first, second = body["alternatives"]
    assert (first["code"], first["rank"], first["nutriscore_grade"]) == ("3000000000002", 1, "c")
    assert first["differences"]["sugars"] == -16.0
    assert first["differences"]["saturated_fat"] == -6.0
    assert "fiber" not in first["differences"]  # unknown on both sides
    assert second["code"] == "3000000000003"


async def test_unknown_product_and_validation(api):
    assert (await api.get("/api/products/123")).status_code == 404
    assert (await api.get("/api/search", params={"q": "a"})).status_code == 422


async def test_stats(api):
    body = (await api.get("/api/stats")).json()
    assert body["products"] == 3 and body["strategy"] == "balanced"
