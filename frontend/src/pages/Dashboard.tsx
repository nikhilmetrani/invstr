import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { cancelOrder, getDashboard } from "../api";
import { gain, price } from "../format";
import PositionsTable from "../components/PositionsTable";
import SignalTable from "../components/SignalTable";
import StatusBar from "../components/StatusBar";

const dayName = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { weekday: "short" });

export default function Dashboard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["dashboard"], queryFn: getDashboard, refetchInterval: 60_000 });
  const cancel = useMutation({
    mutationFn: cancelOrder,
    onSettled: () => qc.invalidateQueries({ queryKey: ["dashboard"] }),
  });

  if (q.isPending) return <p className="muted">Loading…</p>;
  if (q.isError) return <p className="error" role="alert">Could not load dashboard: {q.error.message}</p>;
  const d = q.data;
  const runDate = d.last_run?.market_date;

  return (
    <div>
      <h2>Dashboard{runDate && <span className="muted"> · Latest run: {runDate}</span>}</h2>
      <StatusBar data={d} />

      <h3>Buy signals ({d.buy_signals.length})</h3>
      <SignalTable kind="buy" signals={d.buy_signals} latest={runDate} />
      <p className="muted small">Orders fill at the next market open. Shares are re-sized at the fill price.</p>

      <h3>Sell signals on stocks you hold ({d.sell_signals.length})</h3>
      <SignalTable kind="sell" signals={d.sell_signals} latest={runDate} />

      <h3>Pending orders ({d.pending_orders.length})</h3>
      {d.pending_orders.length === 0 ? (
        <p className="muted">None.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead><tr><th>Stock</th><th>Side</th><th>Fills on</th><th></th></tr></thead>
            <tbody>
              {d.pending_orders.map((o) => (
                <tr key={o.id}>
                  <td>{o.ticker}</td>
                  <td>{o.side}</td>
                  <td>{o.fill_on}</td>
                  <td className="actions">
                    <button className="link" disabled={cancel.isPending} onClick={() => cancel.mutate(o.id)}>Cancel</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {cancel.isError && <p className="error">{cancel.error.message}</p>}
        </div>
      )}

      <h3>Recently closed automatically</h3>
      {d.auto_closed.length === 0 ? (
        <p className="muted">None.</p>
      ) : (
        <ul className="plain">
          {d.auto_closed.map((t) => (
            <li key={t.id}>
              {t.ticker} stopped out {dayName(t.fill_date)} {t.fill_date} at {price(t.price, t.currency)}
              {t.realized_pnl && `, ${gain(t.realized_pnl, t.currency)}`}
            </li>
          ))}
        </ul>
      )}

      <h3>Open positions</h3>
      <PositionsTable positions={d.positions} />
    </div>
  );
}
