import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { getAccounts, getClaudeActions, getLedger, getScans, type LedgerRow, type ScanHistoryRow } from "../api";
import { dateTime, day, price, qty } from "../format";
import ByClaude from "../components/ByClaude";
import PageHeader from "../components/PageHeader";
import ScanPicks, { dayMonth, sourceName } from "../components/ScanPicks";

type Filter = "all" | "trades" | "cash";
const FILTERS: [Filter, string][] = [["all", "All"], ["trades", "Trades"], ["cash", "Cash"]];

const FLOW_LABEL: Record<string, string> = { IMPORT: "Imported holdings", REIMPORT: "Re-imported holdings" };
const CASH_LABEL: Record<string, string> = {
  DEPOSIT: "Deposit", WITHDRAWAL: "Withdrawal", FX_CONVERT: "Currency conversion", FX_CHARGE: "FX fee",
  COMMISSION: "Commission", BUY: "Buy", SELL: "Sell",
};

function Row({ r }: { r: LedgerRow }) {
  if (r.type === "flow") {
    return (
      <li className="hrow" data-kind="flow">
        <div className="hrow-main static">
          <div>
            <span className="t">{FLOW_LABEL[r.kind ?? ""] ?? r.kind}</span>
            <span className="s">{day(r.date)}</span>
          </div>
          <div className="right"><span className="t">{price(r.amount_cad ?? "0", "CAD")}</span></div>
        </div>
      </li>
    );
  }
  if (r.type === "trade") {
    const pnl = r.realized_pnl;
    return (
      <li className="hrow" data-kind="trade">
        <div className="hrow-main static">
          <div>
            <span className="t">{r.side === "SELL" ? "Sold" : "Bought"} {r.ticker}</span>
            {r.created_by === "claude" && <ByClaude reason={r.created_reason} />}
            <span className="s">{day(r.date)} · {qty(r.shares ?? "0")} sh @ {price(r.price ?? "0", r.currency)}{r.reason ? ` · ${r.reason}` : ""}</span>
          </div>
          <div className="right">
            {pnl != null && <span className={`s ${Number(pnl) < 0 ? "dn" : "up"}`}>P&amp;L {price(pnl, r.currency)}</span>}
          </div>
        </div>
      </li>
    );
  }
  return (
    <li className="hrow" data-kind="cash">
      <div className="hrow-main static">
        <div>
          <span className="t">{CASH_LABEL[r.kind ?? ""] ?? r.kind}</span>
          <span className="s">{day(r.date)}{r.note ? ` · ${r.note}` : ""}</span>
        </div>
        <div className="right"><span className="t">{price(r.amount ?? "0")} {r.currency}</span></div>
      </div>
    </li>
  );
}

/** What Claude changed through the connection (edits, pauses, cancels, watchlist changes); hidden when none. */
function ClaudeActions({ accountId }: { accountId: number }) {
  const q = useQuery({ queryKey: ["claude-actions", accountId], queryFn: () => getClaudeActions(20, accountId) });
  const actions = q.data?.actions ?? [];
  if (actions.length === 0) return null;
  return (
    <section aria-label="Actions by Claude">
      <h3>Actions by Claude</h3>
      <ul className="plain">
        {actions.map((a) => (
          <li key={a.id} className="hrow">
            <div className="hrow-main static">
              <div>
                <span className="t">{a.summary}</span>
                <span className="s">{dateTime(a.created_at)} · {a.reason}</span>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function scanLine(r: ScanHistoryRow): { text: string; warn: boolean } {
  if (r.state === "WAITING") return { text: "Waiting for the open", warn: false };
  if (r.state === "LATE") return { text: "Running late", warn: true };
  if (r.state === "FAILED" || r.state === "NOT_RUN") {
    const reason = r.failed[0]?.reason ?? "It hadn't run by 10:30 (the app may have been off)";
    return { text: `Didn't run · ${reason}`, warn: true };
  }
  const src = r.sources.map(sourceName).join(", ");
  const k = r.buy_signals;
  const signals = r.checked ? `${k} ${k === 1 ? "buy signal" : "buy signals"}` : "buy signals checked at the close";
  return { text: [`${r.count} ${r.count === 1 ? "pick" : "picks"}`, src, signals]
    .filter(Boolean).join(" · "), warn: false };
}

/** The account's morning scans, newest first; hidden when the scan is off or nothing is stored. */
function MorningScans({ accountId, investing }: { accountId: number; investing: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["scans", accountId], queryFn: () => getScans(accountId) });
  const rows = (q.data ?? []).filter((r) => ["RAN", "FAILED", "NOT_RUN", "WAITING", "LATE"].includes(r.state));
  if (rows.length === 0) return null;
  return (
    <section aria-label="Morning scans">
      <h3>Morning scans</h3>
      <ul className="plain">
        {rows.map((r) => {
          const l = scanLine(r);
          return (
            <li key={r.date} className="hrow">
              <div className="hrow-main static">
                <div>
                  <span className="t">{dayMonth(r.date)}</span>
                  <span className={`s${l.warn ? " warn" : ""}`}>{l.text}</span>
                </div>
                {r.state === "RAN" && (
                  <div className="right"><button className="link" onClick={() => setOpen(r.date)}>See picks</button></div>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {open && <ScanPicks accountId={accountId} date={open} withResearch={investing} onClose={() => setOpen(null)} />}
    </section>
  );
}

export default function Activity() {
  const accountId = Number(useParams().accountId);
  const [filter, setFilter] = useState<Filter>("all");
  const q = useQuery({ queryKey: ["ledger", accountId], queryFn: () => getLedger(accountId), enabled: accountId > 0 });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const investing = accounts.data?.find((x) => x.id === accountId)?.kind === "INVESTING";
  const rows = (q.data ?? []).filter((r) =>
    // import markers sit with the trade history (spec 4.4)
    filter === "all" || (filter === "trades" ? r.type !== "cash" : r.type === "cash"));
  return (
    <div>
      <PageHeader title="Activity">
        <div className="seg inline" role="group" aria-label="Filter" style={{ margin: 0 }}>
        {FILTERS.map(([k, label]) => (
          <button key={k} className={filter === k ? "on" : ""} aria-pressed={filter === k}
            onClick={() => setFilter(k)}>{label}</button>
        ))}
        </div>
      </PageHeader>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load activity: {q.error.message}</p>
        : rows.length === 0 ? <p className="muted">Nothing here yet.</p>
        : <ul className="plain">{rows.map((r) => <Row key={`${r.type}-${r.id}`} r={r} />)}</ul>}
      <MorningScans accountId={accountId} investing={investing} />
      <ClaudeActions accountId={accountId} />
    </div>
  );
}
