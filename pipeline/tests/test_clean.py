from __future__ import annotations

from conftest import raw_product
from foodalt.clean import clean_products


def by_code(df) -> dict:
    return {row["code"]: row for row in df.collect()}


def test_keeps_products_sold_in_france_and_still_listed(raw):
    rows = by_code(
        clean_products(
            raw(
                raw_product("3000000000001"),
                raw_product("3000000000002", countries=["en:belgium"]),
                raw_product("3000000000003", obsolete=True),
                raw_product("3000000000004", countries=["en:belgium", "en:france"], obsolete=None),
            )
        )
    )
    assert set(rows) == {"3000000000001", "3000000000004"}


def test_drops_invalid_barcodes_and_keeps_the_latest_duplicate(raw):
    rows = by_code(
        clean_products(
            raw(
                raw_product("12345", name="trop court"),
                raw_product("ABC12345678", name="lettres"),
                raw_product("3000000000001", name="ancienne fiche", modified=1),
                raw_product("3000000000001", name="nouvelle fiche", modified=2),
            )
        )
    )
    assert list(rows) == ["3000000000001"]
    assert rows["3000000000001"]["name"] == "nouvelle fiche"


def test_name_falls_back_to_french_and_unnamed_products_are_dropped(raw):
    french_only = raw_product("3000000000001")
    french_only["product_name"] = [{"lang": "de", "text": "Kekse"}, {"lang": "fr", "text": "Biscuits"}]
    rows = by_code(clean_products(raw(french_only, raw_product("3000000000002", name=None))))
    assert list(rows) == ["3000000000001"]
    assert rows["3000000000001"]["name"] == "Biscuits"


def test_implausible_nutrients_become_null(raw):
    nutriments = [
        {"name": "sugars", "100g": 150.0},
        {"name": "salt", "100g": -1.0},
        {"name": "energy-kcal", "100g": 539.0},
        {"name": "fiber", "100g": 0.0},
    ]
    row = clean_products(raw(raw_product("3000000000001", nutriments=nutriments))).first()
    assert row["sugars"] is None and row["salt"] is None
    assert row["energy_kcal"] == 539.0 and row["fiber"] == 0.0
    assert row["proteins"] is None


def test_grades_outside_a_to_e_are_unknown(raw):
    rows = by_code(
        clean_products(
            raw(
                raw_product("3000000000001", grade="B", score=1),
                raw_product("3000000000002", grade="unknown", score=7),
                raw_product("3000000000003", grade="not-applicable"),
            )
        )
    )
    assert (rows["3000000000001"]["nutriscore_grade"], rows["3000000000001"]["grade_rank"]) == ("b", 2)
    for code in ("3000000000002", "3000000000003"):
        assert rows[code]["nutriscore_grade"] is None and rows[code]["grade_rank"] is None
        assert rows[code]["nutriscore_score"] is None


def test_broad_categories_are_not_comparable(raw):
    top_level = raw_product("3000000000003", category="en:snacks")
    top_level["categories_tags"] = ["en:snacks"]
    rows = by_code(
        clean_products(
            raw(
                raw_product("3000000000001", category="en:biscuits"),
                raw_product("3000000000002", category="en:groceries"),
                top_level,
                raw_product("3000000000004", category=None),
            )
        )
    )
    assert rows["3000000000001"]["comparable_category"] == "en:biscuits"
    assert rows["3000000000002"]["category"] == "en:groceries"
    for code in ("3000000000002", "3000000000003", "3000000000004"):
        assert rows[code]["comparable_category"] is None


def test_image_url_follows_open_food_facts_layout(raw):
    images = [{"key": "front_en", "rev": 3}, {"key": "front_fr", "rev": 1024}]
    rows = by_code(
        clean_products(
            raw(
                raw_product("3017620422003", images=images),
                raw_product("12345678", images=[{"key": "front_en", "rev": 7}]),
                raw_product("3000000000001", images=None),
            )
        )
    )
    base = "https://images.openfoodfacts.org/images/products/"
    assert rows["3017620422003"]["image_url"] == base + "301/762/042/2003/front_fr.1024.400.jpg"
    assert rows["12345678"]["image_url"] == base + "12345678/front_en.7.400.jpg"
    assert rows["3000000000001"]["image_url"] is None


def test_name_tokens_are_normalised(raw):
    row = clean_products(raw(raw_product("3000000000001", name="Pâte à tartiner BIO aux Noisettes, 400g"))).first()
    assert row["name_tokens"] == ["pate", "tartiner", "noisettes", "400g"]


def test_sugar_percentile_within_category(raw):
    rows = by_code(
        clean_products(
            raw(
                raw_product("3000000000001", sugars=5.0),
                raw_product("3000000000002", sugars=20.0),
                raw_product("3000000000003", sugars=40.0),
                raw_product("3000000000004", sugars=None),
                raw_product("3000000000005", sugars=90.0, category="en:candies"),
            )
        )
    )
    assert [rows[f"300000000000{i}"]["sugars_pct"] for i in (1, 2, 3)] == [0.0, 0.5, 1.0]
    assert rows["3000000000004"]["sugars_pct"] is None
    assert rows["3000000000005"]["sugars_pct"] == 0.0  # alone in its category


def test_badly_filled_entries_are_not_plausible(raw):
    def kcal(value):
        return [{"name": "energy-kcal", "100g": value}, {"name": "sugars", "100g": 10.0}]

    errors = raw_product("3000000000004", nutriments=kcal(480.0))
    errors["data_quality_errors_tags"] = ["en:nutrition-value-total-over-105"]
    rows = by_code(
        clean_products(
            raw(
                raw_product("3000000000001", nutriments=kcal(500.0)),
                raw_product("3000000000002", nutriments=kcal(520.0)),
                raw_product("3000000000003", nutriments=kcal(99.0)),  # values per serving
                errors,
                raw_product("3000000000005", nutriments=kcal(1.0), category="en:waters"),  # low-energy category
            )
        )
    )
    assert rows["3000000000001"]["plausible"] and rows["3000000000002"]["plausible"]
    assert not rows["3000000000003"]["plausible"]
    assert not rows["3000000000004"]["plausible"]
    assert rows["3000000000005"]["plausible"]
