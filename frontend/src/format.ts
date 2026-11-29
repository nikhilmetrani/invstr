export type Ccy = "CAD" | "USD";

/** A share count for display: "10.5000" -> "10.5", "12.0000" -> "12", "3" -> "3". */
export function qty(value: string | number): string {
  const s = String(value);
  return s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s;
}

/** True for a share count the app accepts: more than 0, at most 4 decimal places. */
export const isQty = (s: string) => /^(\d+(\.\d{0,4})?|\.\d{1,4})$/.test(s.trim()) && Number(s) > 0;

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

/** Whole-dollar CAD for chart labels: 52000 -> "C$52,000". */
export function cadWhole(n: number): string {
  return `${n < 0 ? "-" : ""}C$${whole.format(Math.abs(n))}`;
}

/** Compact money for chart axes with a prefix: 66534 -> "C$67k", 1234000 -> "C$1.2M", 950 -> "C$950". One decimal only below 10 of the unit. */
function compact(n: number, prefix: string, step?: number): string {
  const sign = n < 0 ? "-" : "";
  const a = Math.abs(n);
  // With the axis step known, keep enough decimals that neighbouring ticks differ: step 200 at the k unit -> "60.2k".
  const unit = (v: number, u: string) => {
    if (step) {
      const s = step / (u === "M" ? 1e6 : 1e3);
      const dec = s >= 1 ? 0 : Math.min(2, Math.ceil(-Math.log10(s) - 1e-9));
      if (dec > 0) return `${sign}${prefix}${String(Number(v.toFixed(dec)))}${u}`;
    }
    return `${sign}${prefix}${v < 10 ? String(Number(v.toFixed(1))) : Math.round(v)}${u}`;
  };
  if (a >= 1e6 || Math.round(a / 1e3) >= 1000) return unit(a / 1e6, "M");
  if (a >= 1e3) return unit(a / 1e3, "k");
  return `${sign}${prefix}${Math.round(a)}`;
}

/** Compact CAD for chart axes: 66534 -> "C$67k". */
export const cadCompact = (n: number, step?: number): string => compact(n, "C$", step);

/** Compact USD for chart axes: 12400 -> "US$12k". */
export const usdCompact = (n: number, step?: number): string => compact(n, "US$", step);

/** Share price with cents: "118.4" -> "$118.40". */
export function price(value: string, ccy?: Ccy): string {
  const [sign, n] = split(value);
  return `${sign}$${cents.format(n)}${ccy ? ` ${ccy}` : ""}`;
}

/** Signed amount with cents: "12" -> "+$12.00", "-3.5" -> "-$3.50"; zero is neutral: "$0.00". */
/** "1 holding", "3 holdings". */
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function signedPrice(value: string, ccy?: Ccy): string {
  const n = Number(value);
  if (n === 0) return price("0", ccy);
  return `${n > 0 ? "+" : ""}${price(value, ccy)}`;
}

/** Share price in its own currency: "118.4" -> "$118.40" (CAD) or "US$118.40" (USD). */
export function priceIn(value: string, ccy: Ccy): string {
  const [sign, n] = split(value);
  return `${sign}${ccy === "USD" ? "US$" : "$"}${cents.format(n)}`;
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

/** Whole dollars in the currency's own style: "1138" -> "$1,138" (CAD) or "US$1,138" (USD). */
export function wholeIn(value: string, ccy: Ccy): string {
  const [sign, n] = split(value);
  const text = whole.format(n);
  return `${text === "0" ? "" : sign}${ccy === "USD" ? "US$" : "$"}${text}`;
}

/** Signed whole-dollar gain in the currency's own style: "+$1,138" / "-US$60". */
export function gainIn(value: string, ccy: Ccy): string {
  const w = wholeIn(value, ccy);
  return w.startsWith("-") ? w : `+${w}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** "2026-11-20" -> "Fri 20 Nov" (adds the year when it isn't this year). Dates are calendar days, not instants. */
export function day(iso: string, now: Date = new Date()): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const wd = WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${wd} ${d} ${MONTHS[m - 1]}${y !== now.getFullYear() ? ` ${y}` : ""}`;
}

/** An instant ("2026-11-22T17:14:59Z") in local time: "Sun 22 Nov, 12:14". */
export function dateTime(iso: string, now: Date = new Date()): string {
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return iso;
  const local = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
  return `${day(local, now)}, ${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`;
}

/** "3 min ago", "2 h ago", or a date and time when older than a day. */
export function ago(iso: string, now: Date = new Date()): string {
  const mins = Math.round((now.getTime() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 24 * 60) return `${Math.round(mins / 60)} h ago`;
  return dateTime(iso, now);
}

const pad2 = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

/** When a notification happened, in local time: "Today 10:30", "Yesterday 17:05", "Mon 23 Nov 17:05";
 * for a day alone "Today" or "Mon 23 Nov". Null when neither is known. */
export function noticeWhen(n: { at?: string | null; day?: string | null }, now: Date = new Date()): string | null {
  const today = ymd(now);
  if (n.at) {
    const t = new Date(n.at);
    if (Number.isNaN(t.getTime())) return null;
    const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
    const d = ymd(t);
    const clock = `${t.getHours()}:${pad2(t.getMinutes())}`;
    const label = d === today ? "Today" : d === ymd(yesterday) ? "Yesterday" : day(d, now);
    return `${label} ${clock}`;
  }
  if (n.day) return n.day === today ? "Today" : day(n.day, now);
  return null;
}

/** An order or trade side as a word: Buy, Sell, Short or Cover. */
export const sideName = (side: string): string =>
  ({ BUY: "Buy", SELL: "Sell", SHORT: "Short", COVER: "Cover" } as Record<string, string>)[side] ?? side;
