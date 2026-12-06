import type { Grade, Nutrient, Summary } from "./api";

export const NUTRIENT_LABELS: Record<Nutrient, string> = {
  energy_kcal: "Énergie",
  fat: "Matières grasses",
  saturated_fat: "dont saturées",
  sugars: "Sucres",
  salt: "Sel",
  fiber: "Fibres",
  proteins: "Protéines",
};

export const unit = (n: Nutrient) => (n === "energy_kcal" ? "kcal" : "g");

// Less is better for these; more is better for fibre and protein.
export const LOWER_IS_BETTER: Nutrient[] = ["energy_kcal", "fat", "saturated_fat", "sugars", "salt"];

export const formatNumber = (value: number, digits = 1) =>
  value.toLocaleString("fr-FR", { maximumFractionDigits: digits });

export function GradeBadge({ grade, size = "md" }: { grade?: Grade; size?: "sm" | "md" | "lg" }) {
  return (
    <span
      className={`grade grade-${grade ?? "none"} ${size}`}
      title={grade ? `Nutri-Score ${grade.toUpperCase()}` : "Nutri-Score inconnu"}
    >
      {grade ? grade.toUpperCase() : "?"}
    </span>
  );
}

export function Thumbnail({ product, size = 56 }: { product: Summary; size?: number }) {
  return product.image_url ? (
    <img className="thumb" src={product.image_url} alt="" width={size} height={size} loading="lazy" />
  ) : (
    <span className="thumb empty" style={{ width: size, height: size }} />
  );
}

export function ProductLine({ product }: { product: Summary }) {
  return (
    <a className="product-line" href={`#/p/${product.code}`}>
      <Thumbnail product={product} />
      <span className="product-text">
        <strong>{product.name}</strong>
        <span className="muted">
          {[product.brand, product.category_name].filter(Boolean).join(" · ") || " "}
        </span>
      </span>
      <GradeBadge grade={product.nutriscore_grade} />
    </a>
  );
}
