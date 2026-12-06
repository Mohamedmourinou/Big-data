"""Publish the pipeline outputs into MongoDB.

    python -m app.load data

Products are written to a new collection, indexed, then swapped in with a
rename: the API keeps serving the previous version until the load is complete.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.dataset as ds
from pymongo import DESCENDING, TEXT, MongoClient
from pymongo.database import Database

from app.config import get_settings

BATCH = 20_000
PRODUCT_FIELDS = [
    "code", "name", "brand", "category", "comparable_category", "nutriscore_grade", "nutriscore_score",
    "nova_group", "energy_kcal", "fat", "saturated_fat", "sugars", "salt", "fiber", "proteins",
    "additives_n", "scans", "image_url", "sugars_pct", "salt_pct", "saturated_fat_pct",
]  # fmt: skip
ALT_FIELDS = [
    "source_code", "rank", "alt_code", "score", "ingredient_similarity", "name_similarity", "grade_gain",
]  # fmt: skip


def read_alternatives(gold: Path, strategy: str) -> dict[str, list[dict]]:
    """source code -> its alternatives, best first."""
    table = ds.dataset(gold / "alternatives", format="parquet", partitioning="hive").to_table(
        columns=ALT_FIELDS, filter=ds.field("strategy") == strategy
    )
    by_source: dict[str, list[dict]] = defaultdict(list)
    for row in table.to_pylist():
        source = row.pop("source_code")
        row["code"] = row.pop("alt_code")
        by_source[source].append(row)
    for alternatives in by_source.values():
        alternatives.sort(key=lambda a: a["rank"])
    return by_source


def product_documents(silver: Path, alternatives: dict[str, list[dict]], category_names: dict[str, str]):
    for batch in ds.dataset(silver / "products", format="parquet").to_batches(columns=PRODUCT_FIELDS, batch_size=BATCH):
        docs = []
        for row in batch.to_pylist():
            doc = {k: v for k, v in row.items() if v is not None}
            doc["_id"] = doc.pop("code")
            if name := category_names.get(row["comparable_category"] or row["category"] or ""):
                doc["category_name"] = name
            if alts := alternatives.get(doc["_id"]):
                doc["alternatives"] = alts
            docs.append(doc)
        yield docs


def swap_in(db: Database, name: str, fill) -> int:
    """Fill a fresh collection, then atomically replace `name` with it."""
    staging = db[f"{name}_loading"]
    staging.drop()
    count = fill(staging)
    staging.rename(name, dropTarget=True)
    return count


def load(data: Path, db: Database, strategy: str) -> dict:
    started = time.time()
    silver, gold = data / "silver", data / "gold"
    report = json.loads((gold / "quality_report.json").read_text(encoding="utf-8"))

    categories = ds.dataset(gold / "categories", format="parquet").to_table().to_pylist()
    category_names = {c["tag"]: c["name"] for c in categories}
    swap_in(
        db,
        "categories",
        lambda col: len(col.insert_many([{"_id": c.pop("tag"), **c} for c in categories]).inserted_ids),
    )

    alternatives = read_alternatives(gold, strategy)
    grades: Counter[str] = Counter()

    def fill_products(col) -> int:
        n = 0
        for docs in product_documents(silver, alternatives, category_names):
            col.insert_many(docs, ordered=False)
            grades.update(d.get("nutriscore_grade", "inconnu") for d in docs)
            n += len(docs)
            print(f"  {n:,} produits", flush=True)
        col.create_index([("name", TEXT), ("brand", TEXT)], weights={"name": 10, "brand": 3},
                         default_language="french", name="search")  # fmt: skip
        col.create_index([("scans", DESCENDING)])
        return n

    n = swap_in(db, "products", fill_products)
    meta = {
        "_id": "pipeline",
        "loaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "strategy": strategy,
        "products": n,
        "products_with_alternatives": len(alternatives),
        "categories": len(categories),
        "grades": dict(grades),
        "quality": report,
    }
    db.meta.replace_one({"_id": "pipeline"}, meta, upsert=True)
    print(f"{n:,} produits chargés en {time.time() - started:.0f} s")
    return meta


if __name__ == "__main__":
    settings = get_settings()
    client = MongoClient(settings.mongo_url)
    load(Path(sys.argv[1] if len(sys.argv) > 1 else "data"), client[settings.mongo_db], settings.strategy)
