export type Grade = "a" | "b" | "c" | "d" | "e";

export const NUTRIENTS = ["energy_kcal", "fat", "saturated_fat", "sugars", "salt", "fiber", "proteins"] as const;
export type Nutrient = (typeof NUTRIENTS)[number];

export type Summary = {
  code: string;
  name: string;
  brand?: string;
  nutriscore_grade?: Grade;
  nova_group?: number;
  image_url?: string;
  category_name?: string;
  scans?: number;
} & Partial<Record<Nutrient, number>>;

export type Product = Summary & {
  category?: string;
  comparable_category?: string;
  nutriscore_score?: number;
  additives_n?: number;
  sugars_pct?: number;
  salt_pct?: number;
  saturated_fat_pct?: number;
};

export type Alternative = Summary & {
  rank: number;
  score: number;
  ingredient_similarity: number;
  name_similarity: number;
  grade_gain: number;
  differences: Partial<Record<Nutrient, number>>;
};

export type Category = {
  tag: string;
  name: string;
  products: number;
  median_sugars?: number;
  median_salt?: number;
  median_saturated_fat?: number;
} & Record<`grade_${Grade}`, number>;

export type ProductPage = { product: Product; category: Category | null; alternatives: Alternative[] };

export type Check = { name: string; description: string; value: number; passed: boolean; blocking: boolean };

export type Stats = {
  loaded_at: string;
  strategy: string;
  products: number;
  products_with_alternatives: number;
  categories: number;
  grades: Record<string, number>;
  quality: { generated_at: string; duration_s: number; checks: Check[] };
};

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `Erreur ${response.status}`);
  }
  return response.json();
}

export const api = {
  search: (q: string) => get<Summary[]>(`/search?q=${encodeURIComponent(q)}`),
  product: (code: string) => get<ProductPage>(`/products/${encodeURIComponent(code)}`),
  stats: () => get<Stats>("/stats"),
};
