import type { PositionView } from "../api";
import { gain, price } from "../format";

function daysHeld(opened: string): number {
  return Math.max(0, Math.floor((Date.now() - new Date(opened).getTime()) / 86_400_000));
}

export default function PositionsTable({ positions }: { positions: PositionView[] }) {
  if (positions.length === 0) return <p className="muted">No open positions.</p>;
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr><th>Stock</th><th>Shares</th><th>Cost</th><th>Last</th><th>Stop</th><th>Gain/loss</th><th>Days held</th></tr>
        </thead>
        <tbody>
          {positions.map((p) => (
            <tr key={p.id}>
              <td>{p.ticker}</td>
              <td>{p.shares}</td>
              <td>{price(p.avg_cost, p.currency)}</td>
              <td>{p.last_price ? price(p.last_price, p.currency) : "–"}</td>
              <td>{price(p.stop_price, p.currency)}</td>
              <td>{p.unrealized_pnl ? gain(p.unrealized_pnl, p.currency) : "–"}</td>
              <td>{daysHeld(p.opened_on)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
