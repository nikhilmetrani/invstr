import { useQuery } from "@tanstack/react-query";
import { getWatchlists, type ReplayRow, type ReplayTrade } from "../../api";
import { money, pctPoints, price, priceIn, sideName } from "../../format";

export const BUSY = new Set(["QUEUED", "RUNNING"]);
export const STATUS_TEXT: Record<string, string> = { QUEUED: "Waiting", RUNNING: "Running", DONE: "Done", FAILED: "Failed", STOPPED: "Stopped" };

/** The API's timestamps are UTC without a zone. */
export const utcMs = (iso: string) => Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);

/** "under a minute", "4 min", "1 h 5 min". */
export function duration(ms: number): string {
  const min = Math.round(ms / 60000);
  if (min < 1) return "under a minute";
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`;
}

/** Time running so far and, once the current step has counted something, its time left. */
export function timing(r: ReplayRow, now: number): string {
  const parts: string[] = [];
  if (r.started_at) parts.push(`running for ${duration(now - utcMs(r.started_at))}`);
  const { step_done: done, step_total: total, step_started_at: since } = r;
  if (done && total && since && done < total) {
    parts.push(`about ${duration(((now - utcMs(since)) / done) * (total - done))} left in this step`);
  }
  const text = parts.join(" · ");
  return text && text[0].toUpperCase() + text.slice(1);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-11-24" -> "Nov 24". */
export const shortDate = (iso: string) => {
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}`;
};

/** "Buy NVDA 12 sh at US$118.40", "Sell SHOP 30 sh at $96.10 · +6.2%" or "Cover AMD 35 sh at US$139.34 · +2.0%": one fill,
 *  as the latest trades and the graph tooltips read. A sell or cover carries its result. */
export const tradeText = (t: ReplayTrade) =>
  `${sideName(t.side)} ${t.ticker} ${t.shares} sh at ${priceIn(t.price, t.currency)}${(t.side === "SELL" || t.side === "COVER") && t.result_pct != null ? ` · ${pctPoints(t.result_pct)}` : ""}`;

/** A graph mark's direction: a buy or cover is shares coming in (up), a sell or short shares going out (down). */
export const markKind = (side: ReplayTrade["side"]): "up" | "down" => (side === "BUY" || side === "COVER" ? "up" : "down");

/** "1 trade" / "3 trades". */
export const tradesText = (n: number) => `${n} ${n === 1 ? "trade" : "trades"}`;

/** "Broader list", "scan (US, 10/day)" or "watchlists + scan (US, 10/day)": what a list row says it replays. */
function stocksShort(r: ReplayRow): string {
  if (r.broader) return "broader list";
  const scan = r.scan_on ? `scan (${r.scan_markets.join(" + ")}, ${r.scan_top_n}/day)` : "";
  const lists = r.watchlists_all || r.watchlist_ids.length > 0 ? "watchlists" : "";
  return [lists, scan].filter(Boolean).join(" + ") || "no stocks";
}

/** "6 months · broader list · Nov 24", or "10 days · scan · Stopped" when it did not finish. */
export function periodLine(r: ReplayRow): string {
  const length = r.kind === "INVESTING" && r.months != null
    ? `${r.months} ${r.months === 1 ? "month" : "months"}`
    : `${r.days_requested} ${r.days_requested === 1 ? "day" : "days"}`;
  const stocks = stocksShort(r);
  const tail = r.status === "DONE" ? shortDate(r.started_at ?? r.start) : (STATUS_TEXT[r.status] ?? r.status);
  return `${length} · ${stocks} · ${tail}`;
}

export const dash = (v: string | null | undefined, f: (v: string) => string) => (v == null ? "—" : f(v));
export const whole = (v: string) => `${Math.round(Number(v))}%`;
export const tone = (v: string | null) => (v == null ? "" : Number(v) < 0 ? "dn" : "up");

/** Watchlist names by id, for the settings text. */
export function useListNames(): Map<number, string> {
  const q = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  return new Map((q.data ?? []).map((w) => [w.id, w.name]));
}

/** "Tech, Banks + scan (US, 10/day)" or "Broader list"; with the count once it is known. */
export function stocksText(r: ReplayRow, listNames?: Map<number, string>): string {
  const names = r.watchlists_all ? "All watchlists" : r.watchlist_ids.map((id) => listNames?.get(id) ?? "A watchlist").join(", ");
  const parts = [names, r.scan_on ? `scan (${r.scan_markets.join(" + ")}, ${r.scan_top_n}/day)` : ""].filter(Boolean);
  const list = r.broader ? "Broader list" : parts.join(" + ") || "No stocks";
  return r.stock_count != null ? `${list} · ${r.stock_count}` : list;
}

/** The rows of the Measures table: label and text. */
export function measureRows(r: ReplayRow): [string, string][] {
  return [
    ["Return", dash(r.return_pct, pctPoints)],
    ["Largest drop", dash(r.largest_drop_pct, pctPoints)],
    ["Win rate", dash(r.win_rate, whole)],
    ["Average win", dash(r.avg_win_pct, pctPoints)],
    ["Average loss", dash(r.avg_loss_pct, pctPoints)],
    ["Closed trades", String(r.closed_trades)],
    ["End value", dash(r.end_value_cad, (v) => money(v, "CAD"))],
    r.kind === "INVESTING" ? ["Trades a month", dash(r.trades_per_month, (v) => v)] : ["Trades a day", dash(r.trades_per_day, (v) => v)],
  ];
}

/** The rows of the Settings table before Rules: label and text. */
export function settingRows(r: ReplayRow, listNames?: Map<number, string>): [string, string][] {
  const s = r.settings;
  const rows: [string, string][] = [["Stocks", stocksText(r, listNames)]];
  rows.push(["Starting cash", `${money(r.cash_cad, "CAD")} + ${money(r.cash_usd, "USD")}`]);
  if (s) {
    rows.push(["Risk per trade", `${s.risk_pct}%`], ["Stop", `${s.stop_pct}%`], ["Commission", price(s.commission_per_trade)],
      ["FX fee", s.fx_fee_kind === "PCT" ? `${s.fx_fee_value}%` : `${price(s.fx_fee_value)} per conversion`]);
  }
  return rows;
}

export type Side = "COMBINED" | "CAD" | "USD";
export interface RunPrefs { side: Side; trades: boolean }
const PREFS_KEY = "invstr.replayRun";

/** The open replay's remembered currency switch and trade markers; Combined and off when nothing is stored. */
export function loadRunPrefs(): RunPrefs {
  const prefs: RunPrefs = { side: "COMBINED", trades: false };
  try {
    const raw = JSON.parse(localStorage.getItem(PREFS_KEY) ?? "{}") as Partial<RunPrefs>;
    if (raw.side === "CAD" || raw.side === "USD") prefs.side = raw.side;
    if (raw.trades === true) prefs.trades = true;
  } catch { /* storage blocked or not JSON: use the defaults */ }
  return prefs;
}

export function saveRunPrefs(p: RunPrefs): void {
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(p)); } catch { /* storage blocked */ }
}
