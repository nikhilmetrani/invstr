import type { ReplayRow } from "../../api";
import { money, pctPoints, price } from "../../format";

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

/** "6 months · broader list · Nov 24", or "10 days · scan · Stopped" when it did not finish. */
export function periodLine(r: ReplayRow): string {
  const length = r.kind === "INVESTING" && r.months != null
    ? `${r.months} ${r.months === 1 ? "month" : "months"}`
    : `${r.days_requested} ${r.days_requested === 1 ? "day" : "days"}`;
  const stocks = r.stocks === "BROADER" ? (r.kind === "DAY" ? "scan" : "broader list") : "strategy's stocks";
  const tail = r.status === "DONE" ? shortDate(r.end) : (STATUS_TEXT[r.status] ?? r.status);
  return `${length} · ${stocks} · ${tail}`;
}

export const dash = (v: string | null | undefined, f: (v: string) => string) => (v == null ? "—" : f(v));
export const whole = (v: string) => `${Math.round(Number(v))}%`;
export const tone = (v: string | null) => (v == null ? "" : Number(v) < 0 ? "dn" : "up");

export function stocksText(r: ReplayRow): string {
  const list = r.stocks === "BROADER" ? (r.kind === "DAY" ? "Morning scan" : "Broader list") : "Strategy's stocks";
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
export function settingRows(r: ReplayRow): [string, string][] {
  const s = r.settings;
  const rows: [string, string][] = [["Stocks", stocksText(r)]];
  if (r.kind === "INVESTING") rows.push(["Starting cash", `C$${Number(r.cash_cad).toLocaleString("en-US")} + US$${Number(r.cash_usd).toLocaleString("en-US")}`]);
  if (s) {
    rows.push(["Risk per trade", `${s.risk_pct}%`], ["Stop", `${s.stop_pct}%`], ["Commission", price(s.commission_per_trade)],
      ["FX fee", s.fx_fee_kind === "PCT" ? `${s.fx_fee_value}%` : `${price(s.fx_fee_value)} per conversion`]);
  }
  return rows;
}
