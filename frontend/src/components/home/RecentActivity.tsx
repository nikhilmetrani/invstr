import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { getLedger, type LastRun, type LedgerRow } from "../../api";
import { groupBorrowFees } from "../../pages/activityTimeline";
import { priceIn, qty, signedPrice } from "../../format";
import { Empty } from "../ui";
import { dayMonth } from "../ScanPicks";

const DAYS = 7;
const MAX_LINES = 15;
const CASH: Record<string, string> = {
  DEPOSIT: "Deposit", WITHDRAWAL: "Withdrawal", FX_CONVERT: "Currency conversion", FX_CHARGE: "FX fee",
  COMMISSION: "Commission", DIVIDEND: "Dividend",
};
const VERB: Record<string, string> = { BUY: "Bought", SELL: "Sold", SHORT: "Shorted", COVER: "Covered" };
const FLOW: Record<string, string> = { IMPORT: "Imported holdings", REIMPORT: "Re-imported holdings" };
const WHY: Record<string, string> = { SIGNAL: "signal", MANUAL: "manual order", STOP: "stop hit", MARGIN_CALL: "" }; // a margin call leads the line instead

const amountTone = (v: string) => (Number(v) < 0 ? "dn" : Number(v) > 0 ? "up" : undefined);

/** A ledger row as one plain sentence, or null for rows the feed leaves out (a trade's own cash). */
export function ledgerLine(r: LedgerRow): ReactNode | null {
  if (r.type === "trade") {
    const ccy = r.currency ?? "CAD";
    const why = [r.strategy_name, WHY[r.reason ?? ""] ?? r.reason].filter(Boolean).join(", ");
    const closing = r.side === "SELL" || r.side === "COVER";
    const pnl = closing && r.realized_pnl != null ? r.realized_pnl : null;
    return <>{r.reason === "MARGIN_CALL" && "Margin call: "}{VERB[r.side ?? "BUY"]} {qty(r.shares ?? "0")} {r.ticker} at {priceIn(r.price ?? "0", ccy)}
      {why && ` (${why})`}{pnl != null && <> <span className={amountTone(pnl)}>{signedPrice(pnl)}</span></>}</>;
  }
  if (r.type === "flow") return <>{FLOW[r.kind ?? ""] ?? r.kind} · {priceIn(r.amount_cad ?? "0", "CAD")}</>;
  if (r.kind === "BUY" || r.kind === "SELL" || r.kind === "SHORT" || r.kind === "COVER") return null;
  const amt = r.amount ?? "0";
  if (r.kind === "BORROW_FEE") {
    return <>Borrow fee {r.ticker} · {r.note} <span className={amountTone(amt)}>{priceIn(amt, r.currency ?? "CAD")}</span></>;
  }
  return <>{CASH[r.kind ?? ""] ?? r.kind} <span className={amountTone(amt)}>{priceIn(amt, r.currency ?? "CAD")}</span></>;
}

function runLine(run: LastRun): { text: string; warn: boolean } {
  const status = run.status === "OK" ? "ran" : run.status === "PARTIAL" ? "ran in part" : run.status === "FAILED" ? "failed" : run.status.toLowerCase();
  const msg = run.message.trim();
  return { text: `Daily run ${status}${run.late ? " (late)" : ""}${msg ? `: ${msg}` : ""}`, warn: run.status !== "OK" };
}

/** Investing Activity tab: the last daily run, then the ledger's last few days as plain lines, newest first. */
export default function RecentActivity({ accountId, lastRun }: { accountId: number; lastRun: LastRun | null }) {
  const q = useQuery({ queryKey: ["ledger", accountId, "recent"], queryFn: () => getLedger(accountId, 50) });
  const rows = q.data ?? [];
  const newest = rows.reduce<string | null>((m, r) => (m == null || r.date > m ? r.date : m), null);
  const cut = newest == null ? null : (() => {
    const d = new Date(`${newest.slice(0, 10)}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() - (DAYS - 1));
    return d.toISOString().slice(0, 10);
  })();
  const lines = groupBorrowFees(rows)
    .filter((r) => cut == null || r.date.slice(0, 10) >= cut)
    .sort((a, b) => (a.date === b.date ? b.id - a.id : a.date < b.date ? 1 : -1))
    .map((r) => ({ key: `${r.type}-${r.id}`, date: r.date.slice(0, 10), text: ledgerLine(r) }))
    .filter((l) => l.text != null)
    .slice(0, MAX_LINES);
  const run = lastRun ? runLine(lastRun) : null;
  return (
    <div className="sec home-activity" aria-label="Recent activity">
      {q.isError && <p className="error small" role="alert">Could not load the activity: {q.error.message}</p>}
      {!run && q.isSuccess && lines.length === 0
        ? <Empty title="Nothing yet">Trades, deposits and imports show here after they happen.</Empty>
        : (
          <div className="feed">
            {run && lastRun && (
              <div><time>{dayMonth(lastRun.market_date)}</time><span className={run.warn ? "wn" : undefined}>{run.text}</span></div>
            )}
            {lines.map((l) => <div key={l.key}><time>{dayMonth(l.date)}</time><span>{l.text}</span></div>)}
          </div>
        )}
      <div><Link className="small" to={`/a/${accountId}/activity`}>Full activity</Link></div>
    </div>
  );
}
