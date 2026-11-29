import { useMutation, useQueryClient } from "@tanstack/react-query";
import { cancelDayOrder, type DayLive, type OrderView } from "../../api";
import { price, priceIn, qty } from "../../format";
import TickerLink from "../TickerLink";
import { Button, Empty, Row, SectionHead } from "../ui";

/** Plain lines for the day limits that are used up or nearly so (80% and over for the daily loss). */
export function dayLimitNotes(d: DayLive): string[] {
  const out: string[] = [];
  const { daily_loss: loss, trades, open } = d.limits;
  const used = loss.used == null ? null : Number(loss.used);
  const limit = loss.limit == null ? null : Number(loss.limit);
  if (used != null && limit) {
    if (used >= limit) out.push(`Daily loss limit reached (${price(loss.used!)} of ${price(loss.limit!)}): no new buys today`);
    else if (used >= limit * 0.8) out.push(`Daily loss is at ${price(loss.used!)} of ${price(loss.limit!)}`);
  }
  if (trades.limit && trades.used >= trades.limit) out.push(`Trade limit reached (${trades.used} of ${trades.limit}): no new buys today`);
  if (open.limit && open.used >= open.limit) out.push(`Open positions at the limit (${open.used} of ${open.limit}): no new buys until one closes`);
  return out;
}

export const dayNextCount = (d: DayLive | undefined, orders: OrderView[]) => (d ? dayLimitNotes(d).length : 0) + orders.length;

/** Day account's Next up tab: pending orders (with Cancel) and the limits that stop new buys. */
export default function DayNextUp({ accountId, live, orders }: { accountId: number; live: DayLive; orders: OrderView[] }) {
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: (id: number) => cancelDayOrder(accountId, id),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: ["dashboard", accountId] }),
      qc.invalidateQueries({ queryKey: ["day-live", accountId] })]),
  });
  const notes = dayLimitNotes(live);
  if (notes.length === 0 && orders.length === 0) {
    return <div className="sec"><Empty title="Nothing waiting">Orders waiting to fill and limits that stop new buys show here.</Empty></div>;
  }
  return (
    <div className="stack">
      {notes.length > 0 && (
        <div className="sec" aria-label="Limits">
          <SectionHead title="Limits" count={notes.length} />
          {notes.map((n) => <Row key={n} title={<span className="wn">{n}</span>} />)}
        </div>
      )}
      {orders.length > 0 && (
        <div className="sec" aria-label="Open orders">
          <SectionHead title="Open orders" count={orders.length} />
          {cancel.isError && <p className="error small" role="alert">{cancel.error.message}</p>}
          {orders.map((o) => (
            <Row key={o.id}
              title={<>{o.ticker ? <TickerLink symbolId={o.symbol_id} ticker={o.ticker} currency={o.currency} /> : "?"} · {o.side === "BUY" ? "Buy" : "Sell"} {qty(o.shares)}</>}
              meta={[o.order_type === "LIMIT" && o.limit_price ? `Limit ${priceIn(o.limit_price, o.currency ?? "USD")}` : "Market",
                ...(o.note ? [o.note] : [])]}
              actions={<Button kind="quiet" size="sm" aria-label={`Cancel order ${o.ticker ?? ""}`} disabled={cancel.isPending}
                onClick={() => cancel.mutate(o.id)}>Cancel</Button>} />
          ))}
        </div>
      )}
    </div>
  );
}
