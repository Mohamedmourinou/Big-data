import { useEffect, useState } from "react";
import { api, type Summary } from "../api";
import { ProductLine } from "../components";

const EXAMPLES = ["Nutella", "Coca-Cola", "Kinder Bueno", "Cordon bleu", "Céréales chocolat", "Chips"];

export default function Search({ query }: { query: string }) {
  const [text, setText] = useState(query);
  const [results, setResults] = useState<Summary[] | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setText(query);
    if (query.trim().length < 2) {
      setResults(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .search(query)
      .then((r) => !cancelled && setResults(r))
      .catch((e) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [query]);

  const go = (q: string) => {
    window.location.hash = `#/?q=${encodeURIComponent(q.trim())}`;
  };

  return (
    <div className="search-page">
      {!query && (
        <section className="hero">
          <h1>Trouvez une version plus saine de ce que vous achetez</h1>
          <p className="muted">
            Cherchez un produit par son nom, sa marque ou son code-barres. Vous verrez des produits du même rayon avec
            un meilleur Nutri-Score, classés par ressemblance.
          </p>
        </section>
      )}
      <form
        className="search-box"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim().length >= 2) go(text);
        }}
      >
        <input
          autoFocus
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Ex. : pâte à tartiner, 3017620422003…"
          aria-label="Produit à rechercher"
        />
        <button className="primary" disabled={text.trim().length < 2}>
          Rechercher
        </button>
      </form>
      {!query && (
        <div className="examples">
          {EXAMPLES.map((e) => (
            <button key={e} className="chip" onClick={() => go(e)}>
              {e}
            </button>
          ))}
        </div>
      )}
      {loading && <p className="muted">Recherche…</p>}
      {error && <p className="error">{error}</p>}
      {results && !loading && (
        <section className="card results">
          {results.length === 0 ? (
            <p className="muted">Aucun produit trouvé pour « {query} ».</p>
          ) : (
            results.map((p) => <ProductLine key={p.code} product={p} />)
          )}
        </section>
      )}
    </div>
  );
}
