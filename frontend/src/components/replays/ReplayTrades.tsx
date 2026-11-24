import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getReplayDay, getReplayMonth, type ReplayRow } from "../../api";
import { day, gain, price, qty } from "../../format";
import Icon from "../Icon";

function Trades({ replayId, when, label }: { replayId: number; when: string; label: "day" | "month" }) {
  const q = useQuery({
    queryKey: ["replay-trades", label, replayId, when],
    queryFn: () => (label === "day" ? getReplayDay(replayId, when) : getReplayMonth(replayId, when)),
  });
  if (q.isPending) return <p className="muted small">Loading…</p>;
  if (q.isError) return <p className="error" role="alert">{q.error.message}</p>;
  if (q.data.length === 0) return <p className="muted small">No trades this {label}.</p>;
  return (
    <ul className="plain small" aria-label={label === "month" ? `Trades in ${when}` : `Trades on ${when}`}>
      {q.data.map((t) => (
        <li key={t.id}>
          {label === "month" && t.date ? `${day(t.date)} ` : ""}{t.time ?? (label === "month" ? "" : "—")} {t.side === "BUY" ? "Bought" : "Sold"} {t.ticker} {qty(t.shares)} at {price(t.price, t.currency)}
          {t.pnl != null && ` · ${gain(t.pnl, t.currency)}`}{t.reason && ` · ${t.reason}`}
        </li>
      ))}
    </ul>
  );
}

/** The result by month (investment replays) or by day (day replays); each row opens its trades. */
export default function ReplayTrades({ r }: { r: ReplayRow }) {
  const [open, setOpen] = useState<string | null>(null);
  const invest = r.kind === "INVESTING";
  const items = invest
    ? (r.months_rows ?? []).map((m) => ({ key: m.month, text: m.month, trades: m.trades, pnl: m.pnl_cad }))
    : r.days.map((d) => ({ key: d.date, text: day(d.date), trades: d.trades, pnl: d.pnl_cad }));
  const label = invest ? "month" : "day";
  return (
    <div className="cmp-table-wrap">
      <table className="cmp-table" aria-label={invest ? "Replay months" : "Replay days"}>
        <thead><tr>
          <th scope="col">{invest ? "Month" : "Day"}</th><th scope="col">{invest ? "Buys" : "Trades"}</th>
          <th scope="col">Result (CAD)</th><th scope="col"><span className="sr-only">Open</span></th>
        </tr></thead>
        <tbody>
          {items.flatMap((m) => [
            <tr key={m.key}>
              <td>{m.text}</td><td>{m.trades}</td><td>{gain(m.pnl)}</td>
              <td>
                <button type="button" className="link" aria-expanded={open === m.key}
                  aria-label={invest ? `Trades in ${m.key}` : `Trades on ${m.key}`}
                  onClick={() => setOpen(open === m.key ? null : m.key)}><Icon name="chevron" />{open === m.key ? "Hide" : "Trades"}</button>
              </td>
            </tr>,
            open === m.key && <tr key={`${m.key}-t`}><td colSpan={4}><Trades replayId={r.id} when={m.key} label={label} /></td></tr>,
          ])}
        </tbody>
      </table>
    </div>
  );
}
