"""Batch job: Open Food Facts export -> clean products -> healthier alternatives.

    data/raw/food.parquet           4.8 M products, all countries (scripts/fetch_data.sh)
    data/silver/products            products sold in France, cleaned
    data/gold/alternatives          top 5 alternatives per product, for every ranking strategy
    data/gold/categories            category names in French and nutrient medians
    data/gold/quality_report.json   checks; the job fails before writing gold if a blocking one fails

Run with spark-submit (docker compose run --rm spark), see the README.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from foodalt.alternatives import DEFAULT_STRATEGY, TOP_K, all_strategies, scored_pairs
from foodalt.clean import clean_products
from foodalt.quality import run_checks

DATA = Path(sys.argv[1] if len(sys.argv) > 1 else "data")


def category_names(spark: SparkSession, taxonomy: Path) -> DataFrame:
    """French name of each category tag, from the Open Food Facts taxonomy."""
    entries = json.loads(taxonomy.read_text(encoding="utf-8"))
    rows = []
    for tag, entry in entries.items():
        names = entry.get("name", {})
        name = names.get("fr") or names.get("en")
        if name:
            rows.append((tag, name[:1].upper() + name[1:]))
    return spark.createDataFrame(rows, "tag string, name string")


def categories(products: DataFrame, names: DataFrame) -> DataFrame:
    """One row per comparable category: name, size, Nutri-Score mix and nutrient medians."""
    stats = (
        products.where(F.col("comparable_category").isNotNull())
        .groupBy(F.col("comparable_category").alias("tag"))
        .agg(
            F.count("*").alias("products"),
            *[F.sum(F.when(F.col("nutriscore_grade") == g, 1).otherwise(0)).alias(f"grade_{g}") for g in "abcde"],
            *[F.round(F.median(c), 2).alias(f"median_{c}") for c in ("sugars", "salt", "saturated_fat")],
        )
    )
    fallback = F.initcap(F.regexp_replace(F.regexp_replace("tag", "^[a-z]+:", ""), "-", " "))
    return stats.join(names, "tag", "left").withColumn("name", F.coalesce("name", fallback))


def main() -> None:
    started = time.time()
    spark = SparkSession.builder.appName("foodalt").getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    def step(message: str) -> None:
        print(f"[{time.time() - started:6.0f} s] {message}", flush=True)

    step("nettoyage des produits")
    clean_products(spark.read.parquet(str(DATA / "raw" / "food.parquet"))).write.mode("overwrite").parquet(
        str(DATA / "silver" / "products")
    )
    products = spark.read.parquet(str(DATA / "silver" / "products")).cache()
    step(f"{products.count():,} produits vendus en France")

    step("paires produit -> alternative et classements")
    # Written once, then ranked by every strategy (instead of re-joining four times).
    scored_pairs(products).write.mode("overwrite").parquet(str(DATA / "staging" / "pairs"))
    pairs = spark.read.parquet(str(DATA / "staging" / "pairs"))
    step(f"{pairs.count():,} paires candidates")
    staging = DATA / "staging" / "alternatives"
    all_strategies(pairs).write.mode("overwrite").partitionBy("strategy").parquet(str(staging))
    alternatives = spark.read.parquet(str(staging))

    step("contrôles qualité")
    served = alternatives.where(F.col("strategy") == DEFAULT_STRATEGY)
    checks = run_checks(products, served, TOP_K)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),  # noqa: UP017 (Python 3.10)
        "products": products.count(),
        "products_with_alternatives": served.select("source_code").distinct().count(),
        "duration_s": round(time.time() - started),
        "checks": [c.as_dict() for c in checks],
    }
    for c in checks:
        step(f"  {'OK  ' if c.passed else 'FAIL'} {c.name}: {c.value}")
    failed = [c.name for c in checks if c.blocking and not c.passed]
    if failed:
        raise SystemExit(f"contrôles bloquants en échec : {failed}")

    step("publication (gold)")
    alternatives.write.mode("overwrite").partitionBy("strategy").parquet(str(DATA / "gold" / "alternatives"))
    names = category_names(spark, DATA / "raw" / "categories.json")
    categories(products, names).coalesce(1).write.mode("overwrite").parquet(str(DATA / "gold" / "categories"))
    report["duration_s"] = round(time.time() - started)
    (DATA / "gold" / "quality_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    step("terminé")
    spark.stop()


if __name__ == "__main__":
    main()
