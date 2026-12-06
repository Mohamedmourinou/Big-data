import { useEffect, useState } from "react";
import { api, type Stats } from "../api";

const GRADES = ["a", "b", "c", "d", "e"] as const;
const percent = (x: number) => `${(x * 100).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} %`;

export default function Data() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.stats().then(setStats).catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="error">{error}</p>;
  if (!stats) return <p className="muted">Chargement…</p>;

  const graded = GRADES.reduce((sum, g) => sum + (stats.grades[g] ?? 0), 0);
  const date = (iso: string) => new Date(iso).toLocaleString("fr-FR");

  return (
    <div className="data-page">
      <section className="tiles">
        <div className="card tile">
          <strong>{stats.products.toLocaleString("fr-FR")}</strong>
          <span className="muted">produits vendus en France</span>
        </div>
        <div className="card tile">
          <strong>{stats.products_with_alternatives.toLocaleString("fr-FR")}</strong>
          <span className="muted">ont des alternatives mieux notées</span>
        </div>
        <div className="card tile">
          <strong>{stats.categories.toLocaleString("fr-FR")}</strong>
          <span className="muted">rayons comparables</span>
        </div>
      </section>

      <section className="card">
        <h2>Nutri-Score des produits</h2>
        <p className="muted">
          {graded.toLocaleString("fr-FR")} produits notés ; les autres n'ont pas assez d'informations nutritionnelles.
        </p>
        <div className="grade-bar">
          {GRADES.map((g) => (
            <span
              key={g}
              className={`grade-${g}`}
              style={{ flex: stats.grades[g] ?? 0 }}
              title={`${g.toUpperCase()} : ${(stats.grades[g] ?? 0).toLocaleString("fr-FR")}`}
            >
              {g.toUpperCase()} {percent((stats.grades[g] ?? 0) / graded)}
            </span>
          ))}
        </div>
      </section>

      <section className="card">
        <h2>Contrôles qualité du pipeline</h2>
        <p className="muted">
          Calculés par le job Spark le {date(stats.quality.generated_at)} ({Math.round(stats.quality.duration_s / 60)}{" "}
          min). Un contrôle bloquant en échec empêche la publication des données.
        </p>
        <table className="checks">
          <tbody>
            {stats.quality.checks.map((c) => (
              <tr key={c.name}>
                <td>{c.passed ? "✅" : c.blocking ? "⛔" : "⚠️"}</td>
                <td>
                  {c.description}
                  {c.blocking && <span className="tag">bloquant</span>}
                </td>
                <td className="value">{c.value <= 1 && !Number.isInteger(c.value) ? percent(c.value) : c.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted">
          Classement servi : « {stats.strategy} ». Chargé dans MongoDB le {date(stats.loaded_at)}.
        </p>
      </section>
    </div>
  );
}
