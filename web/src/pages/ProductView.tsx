import { useEffect, useState } from "react";
import { type Alternative, api, NUTRIENTS, type Nutrient, type Product, type ProductPage } from "../api";
import { formatNumber, GradeBadge, LOWER_IS_BETTER, NUTRIENT_LABELS, Thumbnail, unit } from "../components";

const PERCENTILES: [Nutrient, keyof Product, string][] = [
  ["sugars", "sugars_pct", "sucré"],
  ["salt", "salt_pct", "salé"],
  ["saturated_fat", "saturated_fat_pct", "riche en graisses saturées"],
];

export default function ProductView({ code }: { code: string }) {
  const [page, setPage] = useState<ProductPage | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setPage(null);
    setError("");
    api.product(code).then(setPage).catch((e) => setError(e.message));
  }, [code]);

  if (error) return <p className="error">{error}</p>;
  if (!page) return <p className="muted">Chargement…</p>;
  const { product, category, alternatives } = page;

  return (
    <div className="product-page">
      <section className="card product-card">
        <div className="product-head">
          <Thumbnail product={product} size={120} />
          <div>
            <h1>{product.name}</h1>
            <p className="muted">
              {[product.brand, product.category_name].filter(Boolean).join(" · ")}
              <br />
              Code-barres {product.code}
            </p>
            <div className="badges">
              <GradeBadge grade={product.nutriscore_grade} size="lg" />
              {product.nova_group && (
                <span className="nova" title="Groupe NOVA : degré de transformation (1 à 4)">
                  NOVA {product.nova_group}
                </span>
              )}
              {product.additives_n ? <span className="tag">{product.additives_n} additif(s)</span> : null}
            </div>
          </div>
        </div>

        <table className="nutrients">
          <thead>
            <tr>
              <th>Pour 100 g</th>
              <th>Ce produit</th>
              <th>Médiane du rayon</th>
            </tr>
          </thead>
          <tbody>
            {NUTRIENTS.map((n) => (
              <tr key={n}>
                <td>{NUTRIENT_LABELS[n]}</td>
                <td>{product[n] != null ? `${formatNumber(product[n]!)} ${unit(n)}` : "—"}</td>
                <td className="muted">
                  {category && n in MEDIANS && category[MEDIANS[n]!] != null
                    ? `${formatNumber(category[MEDIANS[n]!] as number)} ${unit(n)}`
                    : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        {category && (
          <ul className="percentiles">
            {PERCENTILES.map(([n, key, adjective]) => {
              const pct = product[key] as number | undefined;
              if (pct == null) return null;
              return (
                <li key={n}>
                  <span>
                    Plus {adjective} que <strong>{Math.round(pct * 100)} %</strong> du rayon
                  </span>
                  <span className="bar">
                    <span style={{ width: `${Math.max(2, pct * 100)}%` }} className={pct > 0.66 ? "high" : ""} />
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="alternatives">
        <h2>Alternatives mieux notées</h2>
        {category && (
          <p className="muted">
            Rayon « {category.name} » : {category.products.toLocaleString("fr-FR")} produits comparés.
          </p>
        )}
        {!product.nutriscore_grade ? (
          <p className="notice">Ce produit n'a pas de Nutri-Score : impossible de proposer mieux.</p>
        ) : !product.comparable_category ? (
          <p className="notice">Sa catégorie est trop large ou inconnue pour comparer des produits équivalents.</p>
        ) : alternatives.length === 0 ? (
          <p className="notice">
            {product.nutriscore_grade === "a"
              ? "Déjà noté A : c'est le meilleur Nutri-Score."
              : "Aucun produit mieux noté et fiable dans ce rayon."}
          </p>
        ) : (
          alternatives.map((a) => <AlternativeCard key={a.code} alternative={a} />)
        )}
      </section>
    </div>
  );
}

const MEDIANS: Partial<Record<Nutrient, "median_sugars" | "median_salt" | "median_saturated_fat">> = {
  sugars: "median_sugars",
  salt: "median_salt",
  saturated_fat: "median_saturated_fat",
};

function AlternativeCard({ alternative: a }: { alternative: Alternative }) {
  const changes = (Object.entries(a.differences) as [Nutrient, number][])
    .filter(([n, d]) => n !== "energy_kcal" && Math.abs(d) >= 0.1)
    .sort(([, x], [, y]) => Math.abs(y) - Math.abs(x))
    .slice(0, 4);

  return (
    <a className="card alternative" href={`#/p/${a.code}`}>
      <Thumbnail product={a} size={72} />
      <div className="alt-body">
        <div className="alt-title">
          <strong>{a.name}</strong>
          <GradeBadge grade={a.nutriscore_grade} />
        </div>
        <span className="muted">{a.brand ?? "Marque inconnue"}</span>
        <div className="changes">
          {changes.map(([n, d]) => {
            const better = LOWER_IS_BETTER.includes(n) ? d < 0 : d > 0;
            return (
              <span key={n} className={`change ${better ? "better" : "worse"}`}>
                {NUTRIENT_LABELS[n]} {d > 0 ? "+" : "−"}
                {formatNumber(Math.abs(d))} {unit(n)}
              </span>
            );
          })}
        </div>
        <span className="why muted">
          Nom proche {Math.round(a.name_similarity * 100)} % · ingrédients en commun{" "}
          {Math.round(a.ingredient_similarity * 100)} %{a.scans ? ` · ${a.scans} scans` : ""}
        </span>
      </div>
    </a>
  );
}
