"""Healthier alternatives: same category, strictly better Nutri-Score, ranked.

Candidate pairs are built with a join on the category (39 M pairs for France),
then each ranking strategy keeps its top k per product. The strategies are
compared in evals/: "balanced" is the one served by the API.
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

TOP_K = 5
DEFAULT_STRATEGY = "balanced"
# A product nobody has ever scanned is often a discontinued or badly filled entry.
MIN_CANDIDATE_SCANS = 1


def jaccard(a: Column, b: Column) -> Column:
    """|a ∩ b| / |a ∪ b| of two arrays, 0 when both are empty."""
    union = F.size(F.array_union(a, b))
    return F.coalesce(F.try_divide(F.size(F.array_intersect(a, b)), union), F.lit(0.0)).cast("double")


STRATEGIES = ("balanced", "balanced_v1", "similar", "healthiest", "random")


def strategy_scores() -> dict[str, Column]:
    """Score of a pair under each strategy (built lazily: PySpark needs a session to build a column)."""
    return {
        # Served. Weights chosen from the first evaluation: the name is the best predictor
        # of a relevant substitute (see the README), then the ingredients.
        "balanced": (
            0.45 * F.col("name_similarity")
            + 0.3 * F.col("ingredient_similarity")
            + 0.15 * F.col("popularity")
            + 0.1 * F.col("grade_gain") / 4
        ),
        # First version, kept to measure the change.
        "balanced_v1": (
            0.4 * F.col("ingredient_similarity")
            + 0.3 * F.col("name_similarity")
            + 0.2 * F.col("popularity")
            + 0.1 * F.col("grade_gain") / 4
        ),
        # Closest product, whatever its popularity.
        "similar": 0.5 * F.col("ingredient_similarity") + 0.5 * F.col("name_similarity"),
        # Best Nutri-Score of the category (lowest score), the naive approach.
        "healthiest": -F.col("alt_nutriscore_score") + 0.001 * F.col("popularity"),
        # Baseline: any better product of the same category.
        "random": (F.abs(F.xxhash64("source_code", "alt_code")) % 1_000_000) / 1_000_000,
    }


def comparable(products: DataFrame) -> DataFrame:
    """Products that can take part in a comparison, with a 0-1 popularity within their category."""
    in_category = Window.partitionBy("comparable_category")
    return products.where(F.col("comparable_category").isNotNull() & F.col("grade_rank").isNotNull()).withColumn(
        "popularity",
        F.coalesce(F.try_divide(F.log1p("scans"), F.log1p(F.max("scans").over(in_category))), F.lit(0.0)),
    )


def scored_pairs(products: DataFrame) -> DataFrame:
    """(product, better product of the same category) pairs with features and one score per strategy."""
    pool = comparable(products)
    source = pool.select(
        F.col("code").alias("source_code"),
        F.col("comparable_category").alias("category"),
        F.col("grade_rank").alias("source_rank"),
        F.col("brand").alias("source_brand"),
        F.col("ingredients").alias("source_ingredients"),
        F.col("name_tokens").alias("source_tokens"),
    )
    candidate = pool.where((F.col("scans") >= MIN_CANDIDATE_SCANS) & F.col("plausible")).select(
        F.col("code").alias("alt_code"),
        F.col("comparable_category").alias("alt_category"),
        F.col("grade_rank").alias("alt_rank"),
        F.col("brand").alias("alt_brand"),
        F.col("nutriscore_score").alias("alt_nutriscore_score"),
        F.col("ingredients").alias("alt_ingredients"),
        F.col("name_tokens").alias("alt_tokens"),
        "popularity",
    )
    pairs = source.join(
        candidate,
        (F.col("category") == F.col("alt_category")) & (F.col("alt_rank") < F.col("source_rank")),
    )
    # Same brand and same name with a better grade is the same product filled in twice, not an alternative.
    same_product = (F.lower("source_brand") == F.lower("alt_brand")) & (
        F.array_sort("source_tokens") == F.array_sort("alt_tokens")
    )
    pairs = pairs.where(~F.coalesce(same_product, F.lit(False))).select(
        "source_code",
        "alt_code",
        "category",
        jaccard(F.col("source_ingredients"), F.col("alt_ingredients")).alias("ingredient_similarity"),
        jaccard(F.col("source_tokens"), F.col("alt_tokens")).alias("name_similarity"),
        "popularity",
        (F.col("source_rank") - F.col("alt_rank")).alias("grade_gain"),
        "alt_nutriscore_score",
    )
    return pairs.select("*", *[score.alias(f"score_{name}") for name, score in strategy_scores().items()])


def top_alternatives(pairs: DataFrame, strategy: str, k: int = TOP_K) -> DataFrame:
    """The k best alternatives of every product for one strategy."""
    best_first = Window.partitionBy("source_code").orderBy(F.col(f"score_{strategy}").desc(), "alt_code")
    return (
        pairs.withColumn("rank", F.row_number().over(best_first))
        .where(F.col("rank") <= k)
        .select(
            F.lit(strategy).alias("strategy"),
            "source_code",
            "rank",
            "alt_code",
            F.round(F.col(f"score_{strategy}"), 4).alias("score"),
            F.round("ingredient_similarity", 3).alias("ingredient_similarity"),
            F.round("name_similarity", 3).alias("name_similarity"),
            "grade_gain",
        )
    )


def all_strategies(pairs: DataFrame, k: int = TOP_K) -> DataFrame:
    result = None
    for name in STRATEGIES:
        top = top_alternatives(pairs, name, k)
        result = top if result is None else result.unionByName(top)
    return result
