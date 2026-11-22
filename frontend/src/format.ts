export type Ccy = "CAD" | "USD";

const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const cents = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function split(value: string): [string, number] {
  const n = Number(value);
  return n < 0 ? ["-", -n] : ["", n];
}

/** "10110.4" -> "$10,110 CAD". Display only; no arithmetic on money. */
export function money(value: string, ccy: Ccy): string {
  const [sign, n] = split(value);
  return `${sign}$${whole.format(n)} ${ccy}`;
}

/** Share price with cents: "118.4" -> "$118.40". */
export function price(value: string, ccy?: Ccy): string {
  const [sign, n] = split(value);
  return `${sign}$${cents.format(n)}${ccy ? ` ${ccy}` : ""}`;
}

/** Fraction -> signed percent: "0.043" -> "+4.3%". */
export function pct(value: string): string {
  return pctPoints(String(Number(value) * 100));
}

/** Value already in percent units: "4.30" -> "+4.3%". */
export function pctPoints(value: string): string {
  const n = Number(value);
  return `${n < 0 ? "-" : "+"}${Math.abs(n).toFixed(1)}%`;
}

/** Signed money gain: "+$1,240" / "-$60". */
export function gain(value: string, ccy?: Ccy): string {
  const [sign, n] = split(value);
  return `${sign || "+"}$${whole.format(n)}${ccy ? ` ${ccy}` : ""}`;
}
