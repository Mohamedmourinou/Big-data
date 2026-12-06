from __future__ import annotations

import pytest
from pyspark.sql import SparkSession

# The columns of the Open Food Facts export that the pipeline reads (nested fields reduced to what it uses).
RAW_SCHEMA = (
    "code string, product_name array<struct<lang:string,text:string>>, brands string, "
    "countries_tags array<string>, categories_tags array<string>, compared_to_category string, "
    "nutriscore_grade string, nutriscore_score int, nova_group int, "
    "nutriments array<struct<name:string,`100g`:float>>, ingredients_tags array<string>, "
    "additives_n int, unique_scans_n int, images array<struct<key:string,rev:int>>, "
    "data_quality_errors_tags array<string>, "
    "last_modified_t bigint, obsolete boolean"
)


@pytest.fixture(scope="session")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("foodalt-tests")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


def raw_product(
    code: str,
    name: str | None = "Produit",
    *,
    category: str | None = "en:biscuits",
    grade: str | None = "c",
    score: int | None = 10,
    sugars: float | None = 20.0,
    kcal: float | None = 450.0,
    ingredients: list[str] | None = None,
    brand: str | None = "Marque",
    scans: int | None = 5,
    countries: list[str] | None = None,
    modified: int = 1,
    obsolete: bool | None = False,
    images: list[dict] | None = None,
    nutriments: list[dict] | None = None,
) -> dict:
    return {
        "code": code,
        "product_name": [{"lang": "main", "text": name}] if name is not None else [],
        "brands": brand,
        "countries_tags": countries if countries is not None else ["en:france"],
        "categories_tags": ["en:snacks", category] if category else ["en:snacks"],
        "compared_to_category": category,
        "nutriscore_grade": grade,
        "nutriscore_score": score,
        "nova_group": 4,
        "nutriments": nutriments
        if nutriments is not None
        else [{"name": "sugars", "100g": sugars}, {"name": "energy-kcal", "100g": kcal}],
        "ingredients_tags": ingredients if ingredients is not None else ["en:wheat-flour", "en:sugar"],
        "additives_n": 1,
        "unique_scans_n": scans,
        "images": images,
        "data_quality_errors_tags": [],
        "last_modified_t": modified,
        "obsolete": obsolete,
    }


@pytest.fixture
def raw(spark):
    def make(*products: dict):
        return spark.createDataFrame(list(products), RAW_SCHEMA)

    return make
