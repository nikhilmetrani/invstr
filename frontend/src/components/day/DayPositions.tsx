import { useMutation, useQueryClient } from "@tanstack/react-query";
import { sellNow, type DayPosition } from "../../api";
import { Button, Empty, SectionHead } from "../ui";
import TickerLink from "../TickerLink";
import { price, qty } from "../../format";
import { signed, tone } from "./dayFormat";

/** A thin bar from the stop (left) to the target (right) with a marker where the price is. */
function StopTarget({ p }: { p: DayPosition }) {
  const stop = p.stop == null ? null : Number(p.stop);
  const target = p.target == null ? null : Number(p.target);
  const last = p.last == null ? null : Number(p.last);
  if (stop == null) return <span className="muted">no stop</span>;
  if (target == null || last == null || target <= stop) {
    return <span className="muted">stop {price(p.stop!)}{target == null ? "" : ` → ${price(p.target!)}`}</span>;
  }
  const at = Math.min(1, Math.max(0, (last - stop) / (target - stop)));
  return (
    <div className="stbar">
      <div className="rng" role="img" aria-label={`Price ${Math.round(at * 100)}% of the way from stop to target`}>
        <i style={{ left: `${Math.round(at * 100)}%` }} /></div>
      <span className="muted small">{price(p.stop!)} → {price(p.target!)}</span>
    </div>
  );
}

export default function DayPositions({ rows, accountId, bare = false }: { rows: DayPosition[]; accountId: number; bare?: boolean }) {
  const qc = useQueryClient();
  const sell = useMutation({
    mutationFn: (id: number) => sellNow(accountId, id),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ["day-live", accountId] }),
      qc.invalidateQueries({ queryKey: ["dashboard", accountId] })]),
  });
  return (
    <section className="sec">
      {!bare && <SectionHead title="Open positions" count={rows.length} />}
      {sell.isError && <p className="error small" role="alert">{sell.error.message}</p>}
      {rows.length === 0 ? (
        <div className="day-empty">
          <Empty title="No open positions">
            Auto trading buys from today's picks after 9:50. To buy by hand, search for a stock at the top.
          </Empty>
        </div>
      ) : (
        <div className="scroll"><table>
          <thead><tr><th>Stock</th><th>Strategy</th><th>Shares</th><th>Entry</th><th>Now</th><th>Stop → Target</th><th>P&amp;L</th><th><span className="sr-only">Sell</span></th></tr></thead>
          <tbody>{rows.map((p) => (
            <tr key={p.id}>
              <td><b><TickerLink symbolId={p.symbol_id} ticker={p.ticker} currency={p.currency} /></b></td><td>{p.strategy ?? "Manual"}</td><td>{qty(p.shares)}</td>
              <td>{price(p.entry)}</td><td>{p.last ? price(p.last) : "n/a"}</td>
              <td><StopTarget p={p} /></td>
              <td className={tone(p.pnl)}>{signed(p.pnl)}</td>
              <td><Button kind="quiet" size="sm" icon="sell" aria-label={`Sell now ${p.ticker}`}
                disabled={sell.isPending} onClick={() => sell.mutate(p.id)}>Sell now</Button></td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}
