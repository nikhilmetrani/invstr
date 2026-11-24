import type { ReplayRow } from "../../api";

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
