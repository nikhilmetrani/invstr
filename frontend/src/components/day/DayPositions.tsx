import { useMutation, useQueryClient } from "@tanstack/react-query";
import { sellNow, type DayPosition } from "../../api";
import { Button, Empty, SectionHead, Tag } from "../ui";
import TickerLink from "../TickerLink";
import { price, qty } from "../../format";
import { signed, tone } from "./dayFormat";

const isShort = (p: DayPosition) => p.direction === "SHORT";

/** A thin bar from the cheaper end to the dearer one with a marker where the price is: a long runs stop → target,
 *  a short target → stop (its stop sits above the entry). */
function StopTarget({ p }: { p: DayPosition }) {
  const short = isShort(p);
  const stop = p.stop == null ? null : Number(p.stop);
  const target = p.target == null ? null : Number(p.target);
  const last = p.last == null ? null : Number(p.last);
  if (stop == null) return <span className="muted">no stop</span>;
  if (target == null || last == null || (short ? target >= stop : target <= stop)) {
    return <span className="muted">stop {price(p.stop!)}{target == null ? "" : ` → ${price(p.target!)}`}</span>;
  }
  const lo = Math.min(stop, target), hi = Math.max(stop, target);
  const at = Math.min(1, Math.max(0, (last - lo) / (hi - lo)));
  const fromStop = short ? 1 - at : at;
  const ends = [{ key: "stop", text: `stop ${price(p.stop!)}`, left: short ? 100 : 0 },
    { key: "target", text: `target ${price(p.target!)}`, left: short ? 0 : 100 }];
  return (
    <div className="stbar">
      <div className={short ? "rng rng-short" : "rng"} role="img" aria-label={`Price ${Math.round(fromStop * 100)}% of the way from stop to target`}>
        <i style={{ left: `${Math.round(at * 100)}%` }} /></div>
      <div className="stbar-ends muted small">
        {ends.map((e) => <span key={e.key} className={e.left === 0 ? "lo" : "hi"} style={{ left: `${e.left}%` }}>{e.text}</span>)}
      </div>
    </div>
  );
}

/** Closes the position on the next bar: "Sell now" for a long, "Cover now" for a short. */
export const closeNowLabel = (p: Pick<DayPosition, "direction">) => (p.direction === "SHORT" ? "Cover now" : "Sell now");

export default function DayPositions({ rows, accountId, bare = false }: { rows: DayPosition[]; accountId: number; bare?: boolean }) {
  const qc = useQueryClient();
  const sell = useMutation({
    mutationFn: (id: number) => sellNow(accountId, id),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ["day-live", accountId] }),
      qc.invalidateQueries({ queryKey: ["dashboard", accountId] })]),
  });
  const anyShort = rows.some(isShort);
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
          <thead><tr><th>Stock</th><th>Strategy</th><th>Shares</th><th>Entry</th><th>Now</th><th>Stop and target</th><th>P&amp;L</th><th><span className="sr-only">Close</span></th></tr></thead>
          <tbody>{rows.map((p) => (
            <tr key={p.id}>
              <td><b><TickerLink symbolId={p.symbol_id} ticker={p.ticker} currency={p.currency} /></b>
                {isShort(p) ? <> <Tag tone="down">Short</Tag></> : anyShort && <> <Tag>Long</Tag></>}</td><td>{p.strategy ?? "Manual"}</td><td>{qty(p.shares)}</td>
              <td>{price(p.entry)}</td><td>{p.last ? price(p.last) : "n/a"}</td>
              <td><StopTarget p={p} /></td>
              <td className={tone(p.pnl)}>{signed(p.pnl)}</td>
              <td><Button kind="quiet" size="sm" icon={isShort(p) ? "buy" : "sell"} aria-label={`${closeNowLabel(p)} ${p.ticker}`}
                disabled={sell.isPending} onClick={() => sell.mutate(p.id)}>{closeNowLabel(p)}</Button></td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}
