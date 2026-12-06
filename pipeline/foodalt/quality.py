"""Data quality checks on the pipeline outputs.

Blocking checks stop the job before anything is published; the others are
reported (data/gold/quality_report.json) and shown in the web app.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from pyspark.sql import DataFrame
from pyspark.sql import functions as F


@dataclass
class Check:
    name: str
    description: str
    value: float
    passed: bool
    blocking: bool

    def as_dict(self) -> dict:
        return asdict(self)


def run_checks(products: DataFrame, alternatives: DataFrame, k: int) -> list[Check]:
    """products: clean table; alternatives: top k of ONE strategy."""
    n = products.count()
    distinct = products.select("code").distinct().count()

    joined = (
        alternatives.alias("a")
        .join(products.alias("s"), F.col("a.source_code") == F.col("s.code"))
        .join(products.alias("c"), F.col("a.alt_code") == F.col("c.code"))
    )
    violations = joined.select(
        F.sum(F.when(F.col("c.grade_rank") >= F.col("s.grade_rank"), 1).otherwise(0)).alias("not_better"),
        F.sum(F.when(F.col("c.comparable_category") != F.col("s.comparable_category"), 1).otherwise(0)).alias(
            "other_category"
        ),
        F.sum(F.when(F.col("a.alt_code") == F.col("a.source_code"), 1).otherwise(0)).alias("self"),
    ).first()
    max_per_source = alternatives.groupBy("source_code").count().agg(F.max("count")).first()[0] or 0

    # Products a shopper would want to replace: Nutri-Score C, D or E in a comparable category.
    to_improve = products.where(F.col("comparable_category").isNotNull() & (F.col("grade_rank") >= 3))
    n_to_improve = to_improve.count()
    covered = to_improve.join(alternatives.select(F.col("source_code").alias("code")).distinct(), "code").count()
    coverage = covered / n_to_improve if n_to_improve else 0.0

    graded = products.where(F.col("grade_rank").isNotNull())
    n_graded = graded.count()
    implausible = graded.where(~F.col("plausible")).count() / n_graded if n_graded else 0.0

    def share(condition) -> float:
        return products.where(condition).count() / n if n else 0.0

    return [
        Check("unique_codes", "Un seul produit par code-barres", n - distinct, n == distinct, True),
        Check(
            "alternatives_better_grade",
            "Chaque alternative a un Nutri-Score strictement meilleur",
            violations["not_better"] or 0,
            not violations["not_better"],
            True,
        ),
        Check(
            "alternatives_same_category",
            "Chaque alternative est dans la même catégorie",
            violations["other_category"] or 0,
            not violations["other_category"],
            True,
        ),
        Check(
            "no_self_alternative",
            "Aucun produit n'est sa propre alternative",
            violations["self"] or 0,
            not violations["self"],
            True,
        ),  # fmt: skip
        Check(
            f"at_most_{k}_alternatives",
            f"Au plus {k} alternatives par produit",
            max_per_source,
            max_per_source <= k,
            True,
        ),  # fmt: skip
        Check(
            "coverage",
            "Produits notés C, D ou E qui ont au moins une alternative (seuil 80 %)",
            round(coverage, 4),
            coverage >= 0.8,
            False,
        ),
        Check(
            "with_nutriscore",
            "Produits avec un Nutri-Score",
            round(share(F.col("nutriscore_grade").isNotNull()), 4),
            True,
            False,
        ),  # fmt: skip
        Check(
            "implausible_entries",
            "Produits notés écartés des alternatives (fiche en erreur ou énergie incohérente avec la catégorie)",
            round(implausible, 4),
            True,
            False,
        ),
        Check("with_image", "Produits avec une photo", round(share(F.col("image_url").isNotNull()), 4), True, False),
    ]
