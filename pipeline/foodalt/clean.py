"""Open Food Facts raw export -> clean table of products sold in France.

Pure DataFrame -> DataFrame functions, tested in tests/test_clean.py.
Runs on the Spark image's Python 3.10: no 3.11+ syntax here.
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

COUNTRY = "en:france"
GRADES = ["a", "b", "c", "d", "e"]

# Columns read from the 111-column export (Parquet only reads these).
RAW_COLUMNS = [
    "code",
    "product_name",
    "brands",
    "countries_tags",
    "categories_tags",
    "compared_to_category",
    "nutriscore_grade",
    "nutriscore_score",
    "nova_group",
    "nutriments",
    "ingredients_tags",
    "additives_n",
    "unique_scans_n",
    "images",
    "data_quality_errors_tags",
    "last_modified_t",
    "obsolete",
]

# output column -> (Open Food Facts nutrient name, max plausible value per 100 g)
NUTRIENTS = {
    "energy_kcal": ("energy-kcal", 900.0),
    "fat": ("fat", 100.0),
    "saturated_fat": ("saturated-fat", 100.0),
    "sugars": ("sugars", 100.0),
    "salt": ("salt", 100.0),
    "fiber": ("fiber", 100.0),
    "proteins": ("proteins", 100.0),
}

# Too broad to compare products ("groceries" mixes pasta and olive oil).
GENERIC_CATEGORIES = ["en:groceries", "en:beverages", "en:unknown"]

# A candidate alternative whose energy per 100 g is far from its category's median is
# usually a badly filled entry (values per serving, all zeros), not a lighter product.
ENERGY_RATIO_RANGE = (0.4, 2.5)
# Below this category median (water, diet sodas) the ratio means nothing.
MIN_MEDIAN_KCAL_FOR_RATIO = 50.0

# Words that say nothing about what the product is.
STOPWORDS = [
    "and", "aux", "avec", "bio", "dans", "des", "du", "en", "for", "les", "par",
    "pour", "sans", "sur", "the", "une", "with", "lot", "pack", "format", "x",
]  # fmt: skip

_ACCENTS = "àâäáãåéèêëíìîïóòôöõúùûüçñÿ"
_PLAIN = "aaaaaaeeeeiiiiooooouuuucny"


def localized(column: str) -> Column:
    """Text of a [{lang, text}] field: the main language, else French."""

    def pick(lang: str) -> Column:
        match = F.filter(F.col(column), lambda x: x["lang"] == lang)
        return F.try_element_at(match, F.lit(1))["text"]

    return F.trim(F.coalesce(pick("main"), pick("fr")))


def nutrient(name: str, max_value: float) -> Column:
    """Value per 100 g of one nutrient, null when missing or implausible."""
    match = F.filter(F.col("nutriments"), lambda n: n["name"] == name)
    value = F.try_element_at(match, F.lit(1))["100g"].cast("double")
    return F.when((value >= 0) & (value <= max_value), F.round(value, 2))


def name_tokens(name: Column) -> Column:
    """Distinct meaningful words of a product name, lower case, no accents."""
    words = F.split(F.translate(F.lower(name), _ACCENTS, _PLAIN), "[^a-z0-9]+")
    words = F.filter(words, lambda w: (F.length(w) >= 3) & ~w.isin(STOPWORDS))
    return F.array_distinct(words)


def image_url(code: Column, images: Column) -> Column:
    """URL of the front picture (French one first), as served by Open Food Facts."""

    def front(key: str) -> Column:
        return F.try_element_at(F.filter(images, lambda i: i["key"] == key), F.lit(1))

    image = F.coalesce(front("front_fr"), front("front_en"))
    # Barcodes longer than 8 digits are padded to 13 and split as 123/456/789/0123.
    padded = F.when(F.length(code).between(9, 12), F.lpad(code, 13, "0")).otherwise(code)
    folder = F.when(
        F.length(padded) > 8,
        F.concat_ws(
            "/",
            padded.substr(1, 3),
            padded.substr(4, 3),
            padded.substr(7, 3),
            padded.substr(F.lit(10), F.length(padded)),
        ),
    ).otherwise(padded)
    url = F.concat(
        F.lit("https://images.openfoodfacts.org/images/products/"),
        folder,
        F.lit("/"),
        image["key"],
        F.lit("."),
        image["rev"].cast("string"),
        F.lit(".400.jpg"),
    )
    return F.when(image.isNotNull(), url)


def select_france(raw: DataFrame) -> DataFrame:
    """Products sold in France, still listed."""
    return raw.select(*RAW_COLUMNS).where(
        F.array_contains("countries_tags", COUNTRY) & ~F.coalesce(F.col("obsolete"), F.lit(False))
    )


def clean_products(raw: DataFrame) -> DataFrame:
    """One row per valid barcode, typed and validated."""
    df = select_france(raw).withColumn("code", F.trim("code"))
    df = df.where(F.col("code").rlike("^[0-9]{8,14}$"))

    # Same barcode exported twice: keep the latest edit.
    latest = Window.partitionBy("code").orderBy(F.col("last_modified_t").desc_nulls_last())
    df = df.withColumn("_n", F.row_number().over(latest)).where("_n = 1").drop("_n")

    grade = F.lower(F.col("nutriscore_grade"))
    category = F.col("compared_to_category")
    generic = (
        category.isNull()
        | category.isin(GENERIC_CATEGORIES)
        | (category == F.try_element_at("categories_tags", F.lit(1)))  # top level
    )

    out = df.select(
        "code",
        localized("product_name").alias("name"),
        F.trim(F.split(F.col("brands"), ",").getItem(0)).alias("brand"),
        category.alias("category"),
        F.when(~generic, category).alias("comparable_category"),
        F.when(grade.isin(GRADES), grade).alias("nutriscore_grade"),
        F.when(grade.isin(GRADES), F.array_position(F.array(*map(F.lit, GRADES)), grade).cast("int")).alias(
            "grade_rank"
        ),
        F.when(grade.isin(GRADES), F.col("nutriscore_score")).alias("nutriscore_score"),
        F.when(F.col("nova_group").between(1, 4), F.col("nova_group")).alias("nova_group"),
        *[nutrient(off_name, max_value).alias(col) for col, (off_name, max_value) in NUTRIENTS.items()],
        F.coalesce(F.col("ingredients_tags"), F.array().cast("array<string>")).alias("ingredients"),
        F.coalesce(F.col("additives_n"), F.lit(0)).alias("additives_n"),
        F.coalesce(F.col("unique_scans_n"), F.lit(0)).alias("scans"),
        image_url(F.col("code"), F.col("images")).alias("image_url"),
        (F.size(F.coalesce("data_quality_errors_tags", F.array())) > 0).alias("has_data_errors"),
    )
    out = out.where(F.col("name").isNotNull() & (F.length("name") > 0))
    out = out.withColumn("name_tokens", name_tokens(F.col("name")))
    out = out.withColumn("brand", F.when(F.length("brand") > 0, F.col("brand")))
    return with_plausibility(with_category_percentiles(out))


def with_category_percentiles(products: DataFrame) -> DataFrame:
    """Rank of sugars, salt and saturated fat within the product's category (0 = lowest)."""
    for col in ("sugars", "salt", "saturated_fat"):
        window = Window.partitionBy("comparable_category", F.col(col).isNull()).orderBy(col)
        rank = F.when(F.col("comparable_category").isNotNull() & F.col(col).isNotNull(), F.percent_rank().over(window))
        products = products.withColumn(f"{col}_pct", F.round(rank, 3))
    return products


def with_plausibility(products: DataFrame) -> DataFrame:
    """plausible: the entry can be trusted as an alternative (see ENERGY_RATIO_RANGE)."""
    medians = (
        products.where(F.col("comparable_category").isNotNull())
        .groupBy("comparable_category")
        .agg(F.median("energy_kcal").alias("_median_kcal"))
    )
    low, high = ENERGY_RATIO_RANGE
    ratio = F.try_divide(F.col("energy_kcal"), F.col("_median_kcal"))
    energy_ok = F.when(F.col("_median_kcal") < MIN_MEDIAN_KCAL_FOR_RATIO, F.col("energy_kcal").isNotNull()).otherwise(
        ratio.between(low, high)
    )
    plausible = ~F.col("has_data_errors") & F.coalesce(energy_ok, F.lit(False))
    return products.join(medians, "comparable_category", "left").withColumn("plausible", plausible).drop("_median_kcal")
