import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getScan, type ScanPick, type ScanToday } from "../api";
import Drawer from "./Drawer";
import ResearchBadge from "./ResearchBadge";
import { priceIn, type Ccy } from "../format";
import type { TicketSymbol } from "./OrderTicket";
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

/** Whether `now` falls in a weekday market session (9:30-16:00 Toronto). */
export function marketHours(now: Date = new Date()): boolean {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto", weekday: "short", hour: "numeric", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const get = (k: string) => parts.find((p) => p.type === k)?.value ?? "";
  if (get("weekday") === "Sat" || get("weekday") === "Sun") return false;
  const mins = Number(get("hour")) * 60 + Number(get("minute"));
  return mins >= 9 * 60 + 30 && mins < 16 * 60;
}

/** Whole minutes between a UTC instant and now, when that is 2 or more; else 0. */
function behind(iso: string, now: Date = new Date()): number {
  const t = new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  const m = Math.floor((now.getTime() - t.getTime()) / 60_000);
  return m >= 2 ? m : 0;
}

function CopyIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" /><path d="M3.5 10.5h-.5a1 1 0 0 1-1-1v-6.5a1 1 0 0 1 1-1h6.5a1 1 0 0 1 1 1v.5" />
    </svg>
  );
}

/** The day's picks for an account, two lines each, with a switch between markets, in a drawer. `date` omitted = today.
 * `withResearch` (INVESTING accounts only) shows research badges and copy icons. `onPick` makes a row open an order ticket. */
export default function ScanPicks({ accountId, date, withResearch = false, onClose, onPick }: {
  accountId: number; date?: string; withResearch?: boolean; onClose: () => void; onPick?: (symbol: TicketSymbol) => void;
}) {
  const q = useQuery({
    queryKey: ["scan", accountId, date ?? "today"], queryFn: () => getScan(accountId, date),
    // Minute prices change while the market is open.
    refetchInterval: date ? false : () => (marketHours() ? 60_000 : false),
  });
  const d = q.data;
  const research = useResearch(accountId, d && withResearch ? d.picks.map((p) => p.symbol_id) : []);
  const [chosen, setChosen] = useState<string | null>(null);
  const title = d ? `${date ? "Picks" : "Today's picks"} · ${dayMonth(d.date)}` : "Today's picks";
  const withPicks = d ? d.markets.filter((m) => d.picks.some((p) => p.market === m)) : [];
  const market = chosen && withPicks.includes(chosen as "US" | "CA") ? chosen : withPicks[0];
  const rows = d ? d.picks.filter((p) => p.market === market) : [];
  const maxRel = Math.max(0, ...rows.map((p) => p.rel_volume ?? 0));
  const failed = d ? d.failed.filter((f) => !withPicks.includes(f.market)) : [];
  const late = d ? (d.late ?? []).filter((m) => !withPicks.includes(m)) : [];
  const statusOf = (m: "US" | "CA") => {
    if (!d) return "";
    if (withPicks.includes(m)) return String(d.picks.filter((p) => p.market === m).length);
    if (d.failed.some((f) => f.market === m)) return "didn't run";
    if ((d.late ?? []).includes(m)) return "running late";
    return "not yet";
  };
  const pick = (p: ScanPick) => onPick?.({
    id: p.symbol_id, ticker: p.ticker, currency: (p.currency ?? "USD") as Ccy, exchange: p.exchange ?? "",
    last_close: p.price ?? null,
    ...(p.price_kind === "minute" && p.price_at ? { price_label: `price at ${scanTime(p.price_at)}` } : {}),
  });
  return (
    <>
    <Drawer title={title} onClose={onClose}>
      {q.isPending && <p className="muted">Loading…</p>}
      {q.isError && <p className="error small" role="alert">Could not load the picks: {q.error.message}</p>}
      {d && (
        <>
          <p className="muted small picks-meta">
            {d.scanned_at && scanIsLate(d.scanned_at)
              ? <span className="warn">Scanned late at {scanTime(d.scanned_at)}</span>
              : d.scanned_at ? `Scanned ${scanTime(d.scanned_at)}` : "Not scanned"}
            {d.sources.length > 0 && ` from ${d.sources.map(sourceName).join(", ")}`} · ranked by relative volume
          </p>
          {!date && d.prices_as_of && (
            <p className="muted small picks-meta">Prices as of {scanTime(d.prices_as_of)}{behind(d.prices_as_of) ? ` · about ${behind(d.prices_as_of)} min behind` : ""} · updates every minute</p>
          )}
          {d.markets.length > 1 && (
            <div className="picks-seg" role="group" aria-label="Market">
              {d.markets.map((m) => {
                const ok = withPicks.includes(m);
                return (
                  <button key={m} type="button" className={m === market ? "on" : ""} aria-pressed={m === market}
                    disabled={!ok} onClick={() => setChosen(m)}>{marketName(m)} · {statusOf(m)}</button>
                );
              })}
            </div>
          )}
          {withPicks.length === 0 && <p className="muted">No picks.</p>}
          {rows.length > 0 && (
            <div className="picks-list">
              {rows.map((p) => {
                const note = withResearch ? research.api.latest[p.symbol_id] : undefined;
                const ccy = (p.currency ?? "USD") as Ccy;
                const gapCls = p.gap_pct == null ? "" : p.gap_pct < 0 ? "dn" : "up";
                const click = onPick ? {
                  role: "button" as const, tabIndex: 0, title: `Buy ${p.ticker}`,
                  onClick: (e: React.MouseEvent) => { if (!(e.target as HTMLElement).closest("button")) pick(p); },
                  onKeyDown: (e: React.KeyboardEvent) => { if ((e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); pick(p); } },
                } : {};
                return (
                  <div key={p.symbol_id} className={`pick${onPick ? " clickable" : ""}`} {...click}>
                    <span className="pk-rk">{p.rank}</span>
                    <div className="pk-nm"><b>{p.ticker}</b>{p.name && <span className="pk-co">{p.name}</span>}</div>
                    <div className="pk-nums">
                      <div className="pk-px">
                        {p.price ? priceIn(p.price, ccy) : "—"}
                        {p.price && p.price_kind === "close" && <span className="pk-cl"> close</span>}
                      </div>
                      <div className={`pk-gap ${gapCls}`}>{gap(p.gap_pct)}</div>
                      <div className="pk-rv">
                        {p.rel_volume != null && maxRel > 0 && (
                          <span className="pk-bar"><i style={{ width: `${Math.round((p.rel_volume / maxRel) * 100)}%` }} /></span>
                        )}
                        {rel(p.rel_volume)}
                      </div>
                    </div>
                    <div className="pk-sub">
                      <span className={tagClass(p)}>{todayLabel(p)}</span>
                      {note && <ResearchBadge note={note} onOpen={() => research.api.open(p.symbol_id, p.ticker)} />}
                      {withResearch && (
                        <button type="button" className="pk-ico" title="Copy research request" aria-label="Copy research request"
                          onClick={(e) => { e.stopPropagation(); research.api.copy(p.symbol_id); }}><CopyIcon /></button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {failed.map((f) => (
            <p key={f.market} className="muted small picks-foot">{marketName(f.market)}: {f.reason}</p>
          ))}
          {late.map((m) => <p key={m} className="muted small picks-foot warn">{marketName(m)}: running late</p>)}
        </>
      )}
    </Drawer>
      {research.ui}
    </>
  );
}
