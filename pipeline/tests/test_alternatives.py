from __future__ import annotations

import pytest

from conftest import raw_product
from foodalt.alternatives import STRATEGIES, all_strategies, scored_pairs, top_alternatives
from foodalt.clean import clean_products
from foodalt.quality import run_checks

CHOCOLATE = ["en:sugar", "en:cocoa", "en:hazelnut", "en:palm-oil"]


@pytest.fixture
def products(raw):
    return clean_products(
        raw(
            # the product to improve
            raw_product(
                "3000000000001",
                "Pâte à tartiner chocolat noisettes",
                category="en:spreads",
                grade="e",
                score=25,
                ingredients=CHOCOLATE,
                brand="Ferro",
                scans=1000,
            ),
            # similar and popular, better
            raw_product(
                "3000000000002",
                "Pâte à tartiner noisettes cacao",
                category="en:spreads",
                grade="c",
                score=8,
                ingredients=["en:sugar", "en:cocoa", "en:hazelnut"],
                brand="Bonne",
                scans=800,
            ),
            # healthiest of the category, but nothing alike
            raw_product(
                "3000000000003",
                "Purée d'amandes",
                category="en:spreads",
                grade="a",
                score=-2,
                ingredients=["en:almond"],
                brand="Nature",
                scans=50,
            ),
            # same grade: not an alternative
            raw_product(
                "3000000000004",
                "Pâte à tartiner chocolat",
                category="en:spreads",
                grade="e",
                score=24,
                ingredients=CHOCOLATE,
                brand="Autre",
                scans=300,
            ),
            # better but another category
            raw_product(
                "3000000000005",
                "Biscuits chocolat",
                category="en:biscuits",
                grade="b",
                score=2,
                ingredients=CHOCOLATE,
                scans=900,
            ),
            # same product filled in twice with a better grade
            raw_product(
                "3000000000006",
                "Pâte à tartiner chocolat noisettes",
                category="en:spreads",
                grade="b",
                score=1,
                ingredients=CHOCOLATE,
                brand="FERRO",
                scans=10,
            ),
            # never scanned: not suggested
            raw_product(
                "3000000000007",
                "Pâte à tartiner chocolat noisettes allégée",
                category="en:spreads",
                grade="b",
                score=1,
                ingredients=CHOCOLATE,
                brand="Inconnue",
                scans=0,
            ),
        )  # fmt: skip
    ).cache()


def alternatives_of(alternatives, code: str) -> list[str]:
    rows = alternatives.where(f"source_code = '{code}'").orderBy("rank").collect()
    return [r["alt_code"] for r in rows]


def test_candidates_are_better_same_category_and_distinct_products(products):
    pairs = scored_pairs(products)
    assert sorted(alternatives_of(top_alternatives(pairs, "balanced"), "3000000000001")) == [
        "3000000000002",
        "3000000000003",
    ]
    # the A product has nothing better
    assert alternatives_of(top_alternatives(pairs, "balanced"), "3000000000003") == []


def test_strategies_rank_differently(products):
    pairs = scored_pairs(products)
    assert alternatives_of(top_alternatives(pairs, "balanced"), "3000000000001")[0] == "3000000000002"
    assert alternatives_of(top_alternatives(pairs, "similar"), "3000000000001")[0] == "3000000000002"
    assert alternatives_of(top_alternatives(pairs, "healthiest"), "3000000000001")[0] == "3000000000003"


def test_features_of_a_pair(products):
    row = scored_pairs(products).where("source_code = '3000000000001' AND alt_code = '3000000000002'").first()
    assert row["ingredient_similarity"] == pytest.approx(3 / 4)
    assert row["name_similarity"] == pytest.approx(3 / 5)  # {pate, tartiner, noisettes} / 5 words
    assert row["grade_gain"] == 2
    assert 0 < row["popularity"] < 1


def test_top_k_and_every_strategy(products):
    alternatives = all_strategies(scored_pairs(products), k=1)
    counts = alternatives.groupBy("strategy", "source_code").count().collect()
    assert {r["strategy"] for r in counts} == set(STRATEGIES)
    assert all(r["count"] == 1 for r in counts)


def test_quality_checks_pass_on_valid_output(products):
    served = top_alternatives(scored_pairs(products), "balanced")
    checks = {c.name: c for c in run_checks(products, served, k=5)}
    assert all(c.passed for c in checks.values() if c.blocking)


def test_quality_checks_catch_a_worse_alternative(products, spark):
    broken = spark.createDataFrame(
        [("balanced", "3000000000002", 1, "3000000000001", 1.0, 0.0, 0.0, -2)],
        "strategy string, source_code string, rank int, alt_code string, score double, "
        "ingredient_similarity double, name_similarity double, grade_gain int",
    )
    checks = {c.name: c for c in run_checks(products, broken, k=5)}
    assert not checks["alternatives_better_grade"].passed
    assert checks["alternatives_same_category"].passed


def test_balanced_prefers_a_close_name_over_a_close_recipe(raw):
    def spread(code, name, grade, ingredients):
        return raw_product(code, name, category="en:spreads", grade=grade, scans=100, ingredients=ingredients,
                           brand=code)  # fmt: skip

    products = clean_products(
        raw(
            spread("3000000000001", "Pâte à tartiner chocolat noisettes", "e", ["en:sugar", "en:cocoa", "en:hazelnut"]),
            # same ingredient list (ingredient similarity 1) but nothing in common in the name
            spread("3000000000002", "Confiture de fraises", "c", ["en:sugar", "en:cocoa", "en:hazelnut"]),
            spread("3000000000003", "Pâte à tartiner cacao noisettes", "c", ["en:sugar", "en:hazelnut", "en:milk"]),
        )
    )
    pairs = scored_pairs(products)
    assert alternatives_of(top_alternatives(pairs, "balanced"), "3000000000001")[0] == "3000000000003"
    assert alternatives_of(top_alternatives(pairs, "balanced_v1"), "3000000000001")[0] == "3000000000002"
