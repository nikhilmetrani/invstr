import type { DayTrade } from "../../api";
import { price } from "../../format";
import { signed, tone } from "./dayFormat";

const REASONS = new Set(["target", "stop", "rule", "close", "manual", "limit"]);
const reasonText = (r: string) => { const t = r.toLowerCase(); return REASONS.has(t) ? t : t || "other"; };

export default function DayTrades({ rows }: { rows: DayTrade[] }) {
  return (
    <section>
      <h4>Today's trades</h4>
      {rows.length === 0 ? <p className="muted">No closed trades yet.</p> : (
        <div className="scroll"><table>
          <thead><tr><th>Time</th><th>Stock</th><th>Buy</th><th>Sell</th><th>Why it closed</th><th>P&amp;L</th></tr></thead>
          <tbody>{rows.map((t) => (
            <tr key={t.id}>
              <td>{t.time ?? ""}</td><td><b>{t.ticker}</b></td>
              <td>{t.buy ? price(t.buy) : "n/a"}</td><td>{price(t.sell)}</td>
              <td><span className="tag">{reasonText(t.reason)}</span></td>
              <td className={tone(t.pnl)}>{signed(t.pnl)}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}

