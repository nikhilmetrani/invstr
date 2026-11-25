import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getScan, type AccountScan, type ScanPick } from "../api";
import { useRetryScan } from "./useRetryScan";
import type { TicketSymbol } from "./OrderTicket";
import ScanPicks, { dayMonth, marketName, scanIsLate, scanTime, sourceName } from "./ScanPicks";

const MAX_CHIPS = 8;
const sentence = (r: string) => (r.endsWith(".") ? r : `${r}.`);
const markets = (ms: string[]) => ms.map(marketName).join(" and ");

function chipOrder(picks: ScanPick[]): ScanPick[] {
  const rank = (p: ScanPick) => (p.today === "BUY" ? 0 : p.held ? 1 : 2);
  return picks.map((p, i) => ({ p, i })).sort((a, b) => rank(a.p) - rank(b.p) || a.i - b.i).map((x) => x.p);
}

function Chips({ picks }: { picks: ScanPick[] }) {
  const sorted = chipOrder(picks);
  const shown = sorted.slice(0, MAX_CHIPS);
  return (
    <div className="chips">
      {shown.map((p) => (
        <span key={p.symbol_id} className={["chip", p.today === "BUY" && "sig", p.held && "own"].filter(Boolean).join(" ")}>
          {p.ticker}
        </span>
      ))}
      {sorted.length > shown.length && <span className="muted small">+{sorted.length - shown.length} more</span>}
    </div>
  );
}

/** The morning scan's state for an INVESTING account, at the top of Home's Signals column. */
export default function ScanStrip({ accountId, onSettings, onPick }: {
  accountId: number; onSettings: () => void; onPick?: (symbol: TicketSymbol) => void;
}) {
  const [all, setAll] = useState(false);
  const q = useQuery({
    queryKey: ["scan", accountId, "today"], queryFn: () => getScan(accountId),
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
  if (!s?.state) return null;
  const busy = retry.isPending || s.retrying;
  const worthRetry = s.failed.some((f) => f.open && f.retryable !== false);
  const tryAgain = s.state === "LATE" || worthRetry ? (
    <button type="button" className="btn" disabled={busy} onClick={() => retry.mutate()}>
      {busy ? "Scanning…" : "Try again"}
    </button>
  ) : null;
  const waiting = s.state === "LATE" || (s.late ?? []).length > 0 || worthRetry;
  const note = retry.data?.busy && !retry.isPending && waiting && <p className="muted small" role="status">{retry.data.message}</p>;
  const err = retry.isError && <p className="error small" role="alert">{retry.error.message}</p>;
  const body = strip(s, { tryAgain, onSettings, onAll: () => setAll(true) });
  return (
    <>
      <div className="strip" role="region" aria-label="Morning scan">
        <span className={`dot ${body.dot}`} aria-hidden="true" />
        <div className="sbody">{body.main}</div>
        {body.right && <span className="r">{body.right}</span>}
      </div>
      {note}
      {err}
      {all && <ScanPicks accountId={accountId} withResearch onClose={() => setAll(false)}
        onPick={onPick && ((sym) => { setAll(false); onPick(sym); })} />}
    </>
  );
}

function strip(s: AccountScan, a: { tryAgain: React.ReactNode; onSettings: () => void; onAll: () => void }) {
  const title = `Today's morning scan (${dayMonth(s.date)})`;
  const ghost = (label: string, f: () => void) => <button type="button" className="btn" onClick={f}>{label}</button>;
  switch (s.state) {
    case "OFF":
      return { dot: "idle", main: <><b>Morning scan is off</b> <span className="meta">This account buys only from its watchlists.</span></>,
        right: <button type="button" className="btn" aria-label="Scan settings" onClick={a.onSettings}>Settings</button> };
    case "IDLE":
      return { dot: "idle", main: <><b>Morning scan</b> <span className="meta">Morning scan is on, but no active strategy uses it</span></>,
        right: <button type="button" className="btn" aria-label="Scan settings" onClick={a.onSettings}>Settings</button> };
    case "CLOSED":
      return { dot: "idle", main: <><b>Morning scan</b> <span className="meta">No scan today · markets closed</span></> };
    case "WAITING":
      return { dot: "idle", main: <><b>{title}</b>{" "}
        <span className="meta">runs after the open, about 9:50 · {markets(s.markets)}, {s.top_n} picks each</span></> };
    case "LATE":
      return { dot: "warn", right: a.tryAgain, main: <>
        <b>{title} is running late</b>{" "}
        <span className="meta">The app was off this morning; it scans as soon as it catches up.</span></> };
    case "RAN": {
      const counts = s.markets.filter((m) => s.picks.some((p) => p.market === m))
        .map((m) => `${marketName(m)} ${s.picks.filter((p) => p.market === m).length}`);
      const src = s.sources.map(sourceName).join(", ");
      return { dot: s.failed.length || (s.late ?? []).length ? "warn" : "", right: ghost("See all picks", a.onAll), main: <>
        <b>{title}{s.scanned_at ? (scanIsLate(s.scanned_at) ? ` · ran late at ${scanTime(s.scanned_at)}` : ` · ${scanTime(s.scanned_at)}`) : ""}</b>{" "}
        <span className="meta">{s.picks.length} picks ({counts.join(", ")}){src && ` from ${src}`} · {s.picks.some((p) => p.today === "PENDING")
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
      return { dot: "warn", right: a.tryAgain, main: <>
        <b>{title} didn't run</b>{" "}
        <span className="meta">{[...new Set(s.failed.map((f) => sentence(f.reason)))].join(" ")} This account buys from its watchlists only today.</span>
        {[...new Set(s.failed.map((f) => f.hint).filter(Boolean))].map((h) => <div key={h} className="meta">{h}</div>)}</> };
  }
}
