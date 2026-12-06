import { useEffect, useState } from "react";
import Data from "./pages/Data";
import ProductView from "./pages/ProductView";
import Search from "./pages/Search";

// Hash routes keep the static build simple: #/, #/p/<barcode>, #/donnees
function useRoute(): string {
  const [route, setRoute] = useState(() => window.location.hash.slice(1) || "/");
  useEffect(() => {
    const update = () => {
      setRoute(window.location.hash.slice(1) || "/");
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

export default function App() {
  const [route, queryString] = useRoute().split("?");
  const product = route.match(/^\/p\/(\d+)$/);
  const query = new URLSearchParams(queryString ?? "").get("q") ?? "";

  return (
    <>
      <header className="topbar">
        <a className="brand" href="#/">
          <span className="logo">M</span>
          <span>
            <strong>Mieux choisir</strong>
            <small>des alternatives plus saines, dans le même rayon</small>
          </span>
        </a>
        <nav>
          <a href="#/" className={product || route === "/" ? "active" : ""}>
            Rechercher
          </a>
          <a href="#/donnees" className={route === "/donnees" ? "active" : ""}>
            Données
          </a>
        </nav>
      </header>
      <main>{product ? <ProductView code={product[1]} /> : route === "/donnees" ? <Data /> : <Search query={query} />}</main>
      <footer>
        Données <a href="https://world.openfoodfacts.org">Open Food Facts</a> (licence ODbL), produits vendus en France.
        Les fiches sont remplies par des contributeurs : vérifiez l'étiquette.
      </footer>
    </>
  );
}
