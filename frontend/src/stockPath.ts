/** Stock page URLs use Yahoo-style symbols, the same mapping as the backend's `slug_for`:
 *  US `BRK B` -> `BRK-B`, TSX `CTC.A` -> `CTC-A.TO`. */
export interface StockRef { ticker: string; currency?: string | null; exchange?: string | null; slug?: string | null }

export function stockSlug(r: StockRef): string {
  if (r.slug) return r.slug;
  const t = r.ticker.trim().replace(/[. ]/g, "-");
  if (r.currency !== "CAD") return t;
  return `${t}${(r.exchange ?? "").toUpperCase() === "VENTURE" ? ".V" : ".TO"}`;
}

/** `/stocks/<slug>` from a ref or a slug. */
export function stockPath(x: StockRef | string): string {
  return `/stocks/${encodeURIComponent(typeof x === "string" ? x : stockSlug(x))}`;
}
