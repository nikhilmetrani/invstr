import { useQuery } from "@tanstack/react-query";
import { getScan, type ScanPick, type ScanToday } from "../api";
import Drawer from "./Drawer";
import ResearchBadge, { CopyRequestLink } from "./ResearchBadge";
import { useResearch } from "./useResearch";

export const marketName = (m: string) => (m === "CA" ? "Canada" : m);

/** "9:51" in Toronto time, from a UTC instant (with or without a trailing Z). */
export function scanTime(iso: string): string {
  const t = new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(t.getTime())) return iso;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto", hour: "numeric", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(t);
  const get = (k: string) => parts.find((p) => p.type === k)?.value ?? "";
  return `${Number(get("hour"))}:${get("minute")}`;
}

const SOURCES: Record<string, string> = { ibkr: "IBKR", yahoo: "Yahoo" };
export const sourceName = (s: string) => SOURCES[s.toLowerCase()] ?? s.charAt(0).toUpperCase() + s.slice(1);

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const dayMonth = (iso: string) => {
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${d} ${MONTHS[m - 1]}`;
};

/** Whether the scan ran after 10:30 Toronto. */
export function scanIsLate(iso: string): boolean {
  const [h, m] = scanTime(iso).split(":").map(Number);
  return h * 60 + m > 10 * 60 + 30;
}

export function todayLabel(p: Pick<ScanPick, "today" | "strategies" | "held">): string {
  const t: ScanToday = p.today;
  if (t === "BUY") return p.strategies.length ? `Buy signal · ${p.strategies.join(", ")}` : "Buy signal";
  if (t === "HOLDING" || (t === "NONE" && p.held)) return "Holding";
  if (t === "NONE") return "No signal";
  return p.held ? "Holding · checked at the close" : "Checked at the close";
}
const tagClass = (p: Pick<ScanPick, "today" | "held">) =>
  p.today === "BUY" ? "tag buy" : p.today === "HOLDING" || p.held ? "tag held" : "tag no";
const gap = (v: number | null) => (v == null ? "—" : `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(1)}%`);
const rel = (v: number | null) => (v == null ? "—" : `${v.toFixed(1)}×`);

/** The day's picks for an account, one table per market, in a drawer. `date` omitted = today. `withResearch` (INVESTING accounts only) shows research badges and copy links. */
export default function ScanPicks({ accountId, date, withResearch = false, onClose }: {
  accountId: number; date?: string; withResearch?: boolean; onClose: () => void;
}) {
  const q = useQuery({ queryKey: ["scan", accountId, date ?? "today"], queryFn: () => getScan(accountId, date) });
  const d = q.data;
  const research = useResearch(accountId, d && withResearch ? d.picks.map((p) => p.symbol_id) : []);
  const title = d ? `${date ? "Picks" : "Today's picks"} · ${dayMonth(d.date)}` : "Today's picks";
  const markets = d ? d.markets.filter((m) => d.picks.some((p) => p.market === m)) : [];
  return (
    <>
    <Drawer title={title} onClose={onClose}>
      {q.isPending && <p className="muted">Loading…</p>}
      {q.isError && <p className="error small" role="alert">Could not load the picks: {q.error.message}</p>}
      {d && (
        <>
          <p className="muted small">
            {d.scanned_at ? `scanned ${scanTime(d.scanned_at)}` : "not scanned"}
            {d.sources.length > 0 && ` from ${d.sources.map(sourceName).join(", ")}`} · ranked by relative volume
          </p>
          {markets.length === 0 && <p className="muted">No picks.</p>}
          {markets.map((m) => {
            const rows = d.picks.filter((p) => p.market === m);
            return (
              <div key={m}>
                <div className="mkt">{marketName(m)} · {rows.length} {rows.length === 1 ? "pick" : "picks"}</div>
                <table className="scantable">
                  <thead>
                    <tr><th>#</th><th>Stock</th><th className="num">Gap at open</th>
                      <th className="num">Relative volume</th><th>Today</th></tr>
                  </thead>
                  <tbody>
                    {rows.map((p) => (
                      <tr key={p.symbol_id}>
                        <td>{p.rank}</td><td><b>{p.ticker}</b>{" "}
                          {withResearch && (research.api.latest[p.symbol_id]
                            ? <ResearchBadge note={research.api.latest[p.symbol_id]} onOpen={() => research.api.open(p.symbol_id, p.ticker)} />
                            : <CopyRequestLink ticker={p.ticker} onCopy={() => research.api.copy(p.symbol_id)} />)}</td>
                        <td className="num">{gap(p.gap_pct)}</td><td className="num">{rel(p.rel_volume)}</td>
                        <td><span className={tagClass(p)}>{todayLabel(p)}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })}
        </>
      )}
    </Drawer>
      {research.ui}
    </>
  );
}
