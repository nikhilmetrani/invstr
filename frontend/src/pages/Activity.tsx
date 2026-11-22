import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { getLedger, type LedgerRow } from "../api";
import { price } from "../format";

type Filter = "all" | "trades" | "cash";
const FILTERS: [Filter, string][] = [["all", "All"], ["trades", "Trades"], ["cash", "Cash"]];

function Row({ r }: { r: LedgerRow }) {
  if (r.type === "trade") {
    const pnl = r.realized_pnl;
    return (
      <li className="hrow" data-kind="trade">
        <div className="hrow-main static">
          <div>
            <span className="t">{r.side} {r.ticker}</span>
            <span className="s">{r.date} · {r.shares} sh @ {price(r.price ?? "0", r.currency)}{r.reason ? ` · ${r.reason}` : ""}</span>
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
          <span className="t">{r.kind}</span>
          <span className="s">{r.date}{r.note ? ` · ${r.note}` : ""}</span>
        </div>
        <div className="right"><span className="t">{price(r.amount ?? "0")} {r.currency}</span></div>
      </div>
    </li>
  );
}

export default function Activity() {
  const accountId = Number(useParams().accountId);
  const [filter, setFilter] = useState<Filter>("all");
  const q = useQuery({ queryKey: ["ledger", accountId], queryFn: () => getLedger(accountId), enabled: accountId > 0 });
  const rows = (q.data ?? []).filter((r) =>
    filter === "all" || (filter === "trades" ? r.type === "trade" : r.type === "cash"));
  return (
    <div>
      <h2>Activity</h2>
      <div className="seg" role="group" aria-label="Filter">
        {FILTERS.map(([k, label]) => (
          <button key={k} className={filter === k ? "on" : ""} aria-pressed={filter === k}
            onClick={() => setFilter(k)}>{label}</button>
        ))}
      </div>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load activity: {q.error.message}</p>
        : rows.length === 0 ? <p className="muted">Nothing here yet.</p>
        : <ul className="plain">{rows.map((r) => <Row key={`${r.type}-${r.id}`} r={r} />)}</ul>}
    </div>
  );
}
