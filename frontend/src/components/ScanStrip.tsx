import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getScan, type AccountScan, type ScanPick } from "../api";
import { useRetryScan } from "./useRetryScan";
import type { TicketSymbol } from "./OrderTicket";
import { Button, Notice, Tag } from "./ui";
import TickerLink from "./TickerLink";
import ScanPicks, { dayMonth, marketName, scanIsLate, scanTime, sourceName, type ScanTicketSide } from "./ScanPicks";

const MAX_CHIPS = 8;
const sentence = (r: string) => (r.endsWith(".") ? r : `${r}.`);
const markets = (ms: string[]) => ms.map(marketName).join(" and ");

function chipOrder(picks: ScanPick[]): ScanPick[] {
  const rank = (p: ScanPick) => (p.today === "BUY" ? 0 : p.held ? 1 : 2);
  return picks.map((p, i) => ({ p, i })).sort((a, b) => rank(a.p) - rank(b.p) || a.i - b.i).map((x) => x.p);
}

/** The picks as chips; with falling picks (losers, for short strategies) they sit in their own "Falling" group. */
function Chips({ picks }: { picks: ScanPick[] }) {
  const down = picks.filter((p) => p.side === "DOWN");
  if (down.length === 0) return <ChipRow picks={picks} />;
  return (
    <>
      <ChipRow picks={picks.filter((p) => p.side !== "DOWN")} label="Rising" />
      <ChipRow picks={down} label="Falling" />
    </>
  );
}

function ChipRow({ picks, label }: { picks: ScanPick[]; label?: string }) {
  const sorted = chipOrder(picks);
  const shown = sorted.slice(0, MAX_CHIPS);
  if (sorted.length === 0) return null;
  return (
    <div className="chips" {...(label ? { role: "group", "aria-label": label } : {})}>
      {label && <span className="chips-label">{label}</span>}
      {shown.map((p) => (
        <Tag key={p.symbol_id} tone={p.today === "BUY" ? "up" : p.held ? "line" : "neutral"}><TickerLink symbolId={p.symbol_id} ticker={p.ticker} currency={p.currency} /></Tag>
      ))}
      {sorted.length > shown.length && <span className="muted small">+{sorted.length - shown.length} more</span>}
    </div>
  );
}

/** Why the scan needs a look (for the Scan tab's warning mark), or null: it didn't run, failed in a market, or is late. */
export function scanNeedsLook(s: AccountScan | undefined): string | null {
  if (!s) return null;
  if (s.state === "FAILED" || s.state === "NOT_RUN") return "The morning scan didn't run";
  if (s.state === "LATE" || (s.late ?? []).length > 0) return "The morning scan is running late";
  if ((s.failed ?? []).length > 0) return "Part of the morning scan didn't run";
  return null;
}

/** The query behind the scan strip, shared with the home's Scan tab label (same cache entry). */
export const scanQueryKey = (accountId: number) => ["scan", accountId, "today"] as const;

/** The Scan tab's label info: the picks when it ran, and a warning when it needs a look. */
export function useScanTabInfo(accountId: number): { count?: number; warn?: string | null } {
  const q = useQuery({ queryKey: scanQueryKey(accountId), queryFn: () => getScan(accountId) });
  const s = q.data;
  return { count: s?.state === "RAN" ? s.picks.length : undefined, warn: scanNeedsLook(s) };
}

/** The morning scan's state for an account: the home's Scan tab. */
export default function ScanStrip({ accountId, onSettings, onPick, empty = false }: {
  accountId: number; onSettings: () => void; onPick?: (symbol: TicketSymbol, side: ScanTicketSide) => void;
  /** Say so while there is nothing to show yet (the Scan tab), instead of rendering nothing. */
  empty?: boolean;
}) {
  const [all, setAll] = useState(false);
  const q = useQuery({
    queryKey: scanQueryKey(accountId), queryFn: () => getScan(accountId),
    refetchInterval: (query) => {
      const s = query.state.data;
      if (!s) return false;
      if (s.retrying) return 5_000;
      if (s.state === "WAITING" || (s.pending ?? []).length > 0) return 60_000;
      // After the close the tags change with the evening run.
      return s.state === "RAN" && s.picks.some((p) => p.today === "PENDING") ? 300_000 : false;
    },
  });
  const retry = useRetryScan();
  const s = q.data;
  if (!s?.state) return empty ? <p className="muted small">{q.isPending ? "Loading…" : "No morning scan information yet."}</p> : null;
  const busy = retry.isPending || s.retrying;
  const worthRetry = s.failed.some((f) => f.open && f.retryable !== false);
  const tryAgain = s.state === "LATE" || worthRetry ? (
    <Button size="sm" disabled={busy} onClick={() => retry.mutate()}>{busy ? "Scanning…" : "Try again"}</Button>
  ) : null;
  const waiting = s.state === "LATE" || (s.late ?? []).length > 0 || worthRetry;
  const note = retry.data?.busy && !retry.isPending && waiting && <p className="muted small" role="status">{retry.data.message}</p>;
  const err = retry.isError && <p className="error small" role="alert">{retry.error.message}</p>;
  const body = strip(s, { tryAgain, onSettings, onAll: () => setAll(true) });
  return (
    <>
      <div role="region" aria-label="Morning scan">
        <Notice tone={body.tone} title={body.title} action={body.right}>{body.main}</Notice>
      </div>
      {note}
      {err}
      {all && <ScanPicks accountId={accountId} withResearch onClose={() => setAll(false)}
        onPick={onPick && ((sym, side) => { setAll(false); onPick(sym, side); })} />}
    </>
  );
}

type Strip = { tone: "idle" | "ok" | "warn"; title: string; main?: React.ReactNode; right?: React.ReactNode };

function strip(s: AccountScan, a: { tryAgain: React.ReactNode; onSettings: () => void; onAll: () => void }): Strip {
  const title = `Today's morning scan (${dayMonth(s.date)})`;
  const ghost = (label: string, f: () => void) => <Button size="sm" onClick={f}>{label}</Button>;
  switch (s.state) {
    case "OFF":
      return { tone: "idle", title: "Morning scan is off", main: <span className="meta">This account buys only from its watchlists.</span>,
        right: <Button size="sm" onClick={a.onSettings}>Turn on</Button> };
    case "IDLE":
      return { tone: "idle", title: "Morning scan", main: <span className="meta">Morning scan is on, but no active strategy uses it</span>,
        right: <Button size="sm" aria-label="Scan settings" onClick={a.onSettings}>Settings</Button> };
    case "CLOSED":
      return { tone: "idle", title: "Morning scan", main: <span className="meta">No scan today · markets closed</span> };
    case "WAITING":
      return { tone: "idle", title,
        main: <span className="meta">runs after the open, about 9:50 · {markets(s.markets)}, {s.top_n} picks each</span> };
    case "LATE":
      return { tone: "warn", right: a.tryAgain, title: `${title} is running late`,
        main: <span className="meta">The app was off this morning; it scans as soon as it catches up.</span> };
    case "RAN": {
      const counts = s.markets.filter((m) => s.picks.some((p) => p.market === m))
        .map((m) => `${marketName(m)} ${s.picks.filter((p) => p.market === m).length}`);
      const src = s.sources.map(sourceName).join(", ");
      const falling = s.picks.filter((p) => p.side === "DOWN").length;
      return { tone: s.failed.length || (s.late ?? []).length ? "warn" : "ok", right: ghost("See all picks", a.onAll),
        title: `${title}${s.scanned_at ? (scanIsLate(s.scanned_at) ? ` · ran late at ${scanTime(s.scanned_at)}` : ` · ${scanTime(s.scanned_at)}`) : ""}`,
        main: <>
        <span className="meta">{s.picks.length} picks ({counts.join(", ")}{falling > 0 && `; ${falling} falling`}){src && ` from ${src}`} · {s.picks.some((p) => p.today === "PENDING")
          ? "buy signals are checked at the close" : `${s.buy_signals} gave buy signals today`}</span>
        {s.failed.map((f) => (
          <div key={f.market}>
            <div className="meta warn">{marketName(f.market)} didn't run: {f.reason}</div>
            {f.hint && <div className="meta">{f.hint}</div>}
          </div>
        ))}
        {(s.late ?? []).map((m) => (
          <div key={m} className="meta warn">{marketName(m)}: running late</div>
        ))}
        <Chips picks={s.picks} /></> };
    }
    default: // FAILED, NOT_RUN
      return { tone: "warn", right: a.tryAgain, title: `${title} didn't run`, main: <>
        <span className="meta">{[...new Set(s.failed.map((f) => sentence(f.reason)))].join(" ")} This account buys from its watchlists only today.</span>
        {[...new Set(s.failed.map((f) => f.hint).filter(Boolean))].map((h) => <div key={h} className="meta">{h}</div>)}</> };
  }
}
