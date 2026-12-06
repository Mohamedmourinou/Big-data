"""Compare the ranking strategies of the pipeline.

1. Health gain, on every product (DuckDB over the gold Parquet): how much better
   are the top 3 alternatives (Nutri-Score levels, sugars, salt, saturated fat)?
2. Relevance, on a sample of popular D/E products: an LLM judge says, for each
   alternative, whether a shopper could buy it instead for the same use. The
   alternatives of all strategies are pooled and shuffled, so the judge does not
   know which strategy proposed which product.

    uv run python evals/run.py              # both parts (COHERE_API_KEY in .env)
    uv run python evals/run.py --no-judge   # health gain only, no API call
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time
from datetime import date
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RESULTS = ROOT / "evals" / "results"
STRATEGIES = ["balanced", "balanced_v1", "similar", "healthiest", "random"]
TOP = 3
JUDGE_MODEL = "command-a-03-2025"

JUDGE_PROMPT = """Tu aides un consommateur à remplacer un produit alimentaire par un autre.

Produit habituel : {source}
Rayon : {category}

Pour chaque produit proposé ci-dessous, réponds si le consommateur pourrait raisonnablement l'acheter À LA PLACE \
du produit habituel, pour le même usage et le même moment de consommation (par exemple : une pâte à tartiner \
chocolatée remplace une autre pâte à tartiner chocolatée, mais pas une purée d'amandes nature ; un soda au cola \
remplace un soda au cola, une eau aromatisée beaucoup moins). Ne juge pas la qualité nutritionnelle.

Produits proposés :
{candidates}

Réponds uniquement en JSON : {{"verdicts": [{{"n": 1, "remplace": true}}, ...]}} avec un verdict par produit."""


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"CREATE VIEW products AS SELECT * FROM read_parquet('{DATA}/silver/products/*.parquet')")
    con.execute(
        f"CREATE VIEW alternatives AS SELECT * FROM read_parquet('{DATA}/gold/alternatives/*/*.parquet', "
        "hive_partitioning = true)"
    )
    con.execute(f"CREATE VIEW categories AS SELECT * FROM read_parquet('{DATA}/gold/categories/*.parquet')")
    return con


def health_gain(con: duckdb.DuckDBPyConnection) -> list[dict]:
    rows = con.execute(
        f"""
        SELECT a.strategy,
               count(DISTINCT a.source_code) AS products,
               avg(a.grade_gain) AS grade_gain,
               avg((c.sugars < s.sugars)::int)
                   FILTER (WHERE c.sugars IS NOT NULL AND s.sugars IS NOT NULL) AS less_sugar,
               avg((c.salt < s.salt)::int) FILTER (WHERE c.salt IS NOT NULL AND s.salt IS NOT NULL) AS less_salt,
               avg((c.saturated_fat < s.saturated_fat)::int)
                   FILTER (WHERE c.saturated_fat IS NOT NULL AND s.saturated_fat IS NOT NULL) AS less_sat_fat,
               median(c.sugars - s.sugars) AS sugars_delta,
               median(c.scans) AS median_scans,
               avg(a.ingredient_similarity) AS ingredient_similarity,
               avg(a.name_similarity) AS name_similarity
        FROM alternatives a
        JOIN products s ON s.code = a.source_code
        JOIN products c ON c.code = a.alt_code
        WHERE a.rank <= {TOP}
        GROUP BY a.strategy
        """
    ).fetchall()
    columns = [d[0] for d in con.description]
    by_strategy = {r[0]: dict(zip(columns, r, strict=True)) for r in rows}
    return [by_strategy[s] for s in STRATEGIES if s in by_strategy]


def sample_sources(con: duckdb.DuckDBPyConnection, n: int, seed: int) -> list[dict]:
    """Popular D/E products, one per category, that every strategy can improve."""
    rows = con.execute(
        f"""
        WITH eligible AS (
            SELECT p.code, p.name, p.brand, p.comparable_category, c.name AS category, p.scans
            FROM products p JOIN categories c ON c.tag = p.comparable_category
            WHERE p.nutriscore_grade IN ('d', 'e') AND p.scans >= 50
              AND (SELECT count(DISTINCT strategy) FROM alternatives a WHERE a.source_code = p.code) = {len(STRATEGIES)}
        ),
        one_per_category AS (
            SELECT *, row_number() OVER (PARTITION BY comparable_category ORDER BY hash(code || '{seed}')) AS k
            FROM eligible
        )
        SELECT code, name, brand, category FROM one_per_category WHERE k = 1
        ORDER BY hash(code || '{seed}') LIMIT {n}
        """
    ).fetchall()
    return [dict(zip(["code", "name", "brand", "category"], r, strict=True)) for r in rows]


def top_alternatives(con: duckdb.DuckDBPyConnection, code: str) -> dict[str, list[dict]]:
    rows = con.execute(
        f"""
        SELECT a.strategy, a.alt_code, c.name, c.brand
        FROM alternatives a JOIN products c ON c.code = a.alt_code
        WHERE a.source_code = ? AND a.rank <= {TOP}
        ORDER BY a.strategy, a.rank
        """,
        [code],
    ).fetchall()
    out: dict[str, list[dict]] = {s: [] for s in STRATEGIES}
    for strategy, alt_code, name, brand in rows:
        out[strategy].append({"code": alt_code, "name": name, "brand": brand})
    return out


def label(product: dict) -> str:
    return f"{product['name']} ({product['brand']})" if product.get("brand") else product["name"]


def judge(client, source: dict, candidates: list[dict]) -> dict[str, bool]:
    numbered = "\n".join(f"{i}. {label(c)}" for i, c in enumerate(candidates, 1))
    prompt = JUDGE_PROMPT.format(source=label(source), category=source["category"], candidates=numbered)
    for attempt in range(5):
        try:
            response = client.chat(
                model=JUDGE_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                response_format={"type": "json_object"},
            )
            verdicts = json.loads(response.message.content[0].text)["verdicts"]
            by_number = {int(v["n"]): bool(v["remplace"]) for v in verdicts}
            return {c["code"]: by_number[i] for i, c in enumerate(candidates, 1)}
        except Exception as error:  # rate limit, malformed JSON, missing verdict
            print(f"  nouvel essai ({error.__class__.__name__})")
            time.sleep(6 * (attempt + 1))
    raise RuntimeError(f"no verdict for {source['code']}")


def relevance(con: duckdb.DuckDBPyConnection, n: int, seed: int) -> tuple[list[dict], list[dict]]:
    import cohere

    client = cohere.ClientV2(api_key=os.environ["COHERE_API_KEY"])
    rng = random.Random(seed)
    cases = []
    for i, source in enumerate(sample_sources(con, n, seed), 1):
        tops = top_alternatives(con, source["code"])
        pool = list({c["code"]: c for top in tops.values() for c in top}.values())
        rng.shuffle(pool)  # no strategy order, no position bias
        started = time.time()
        verdicts = judge(client, source, pool)
        cases.append({"source": source, "top": tops, "verdicts": verdicts})
        print(f"[{i}/{n}] {label(source)} : {sum(verdicts.values())}/{len(pool)} pertinents")
        time.sleep(max(0.0, 3.2 - (time.time() - started)))  # trial key: 20 calls / minute

    if not cases:
        raise SystemExit("aucun produit à juger : le pipeline a-t-il tourné avec toutes les stratégies ?")
    summary = []
    for strategy in STRATEGIES:
        precision = [sum(c["verdicts"][a["code"]] for a in c["top"][strategy]) / len(c["top"][strategy]) for c in cases]
        first = [c["verdicts"][c["top"][strategy][0]["code"]] for c in cases]
        hit = [any(c["verdicts"][a["code"]] for a in c["top"][strategy]) for c in cases]
        summary.append(
            {
                "strategy": strategy,
                "precision_at_3": sum(precision) / len(cases),
                "first_relevant": sum(first) / len(cases),
                "at_least_one": sum(hit) / len(cases),
            }
        )
    return summary, cases


def pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.0f} %"


def report(health: list[dict], judged: list[dict] | None, cases: list[dict], meta: dict) -> str:
    lines = [
        "# Évaluation des alternatives",
        "",
        f"{meta['date']} · {meta['products']:,} produits · top {TOP} de chaque stratégie".replace(",", " "),
        "",
        "## Gain santé (tous les produits qui ont des alternatives)",
        "",
        "| Stratégie | Nutri-Score gagné | Moins sucré | Moins salé | Moins de graisses saturées "
        "| Écart médian de sucres | Scans médians | Ingrédients communs |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for h in health:
        lines.append(
            f"| {h['strategy']} | +{h['grade_gain']:.2f} niveau | {pct(h['less_sugar'])} | {pct(h['less_salt'])} "
            f"| {pct(h['less_sat_fat'])} | {h['sugars_delta']:+.1f} g | {h['median_scans']:.0f} "
            f"| {pct(h['ingredient_similarity'])} |"
        )
    if judged:
        lines += [
            "",
            f"## Pertinence (juge LLM `{JUDGE_MODEL}`, {len(cases)} produits populaires notés D ou E)",
            "",
            "| Stratégie | Alternatives pertinentes (top 3) | 1re alternative pertinente | Au moins une pertinente |",
            "|---|---|---|---|",
        ]
        for j in judged:
            lines.append(
                f"| {j['strategy']} | {pct(j['precision_at_3'])} | {pct(j['first_relevant'])} "
                f"| {pct(j['at_least_one'])} |"
            )
        lines += ["", "## Exemples (stratégie balanced)", ""]
        for case in cases[:8]:
            alts = ", ".join(
                f"{label(a)} {'✓' if case['verdicts'][a['code']] else '✗'}" for a in case["top"]["balanced"]
            )
            lines.append(f"- **{label(case['source'])}** → {alts}")
    return "\n".join(lines) + "\n"


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("-n", type=int, default=80, help="products judged")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    load_env()

    con = connect()
    meta = {"date": date.today().isoformat(), "products": con.execute("SELECT count(*) FROM products").fetchone()[0]}
    health = health_gain(con)
    judged, cases = (None, []) if args.no_judge else relevance(con, args.n, args.seed)

    RESULTS.mkdir(parents=True, exist_ok=True)
    markdown = report(health, judged, cases, meta)
    (RESULTS / "report.md").write_text(markdown, encoding="utf-8")
    (RESULTS / "report.json").write_text(
        json.dumps({"meta": meta, "health": health, "relevance": judged, "cases": cases}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(markdown)


if __name__ == "__main__":
    main()
