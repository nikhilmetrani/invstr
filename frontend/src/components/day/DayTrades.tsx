import type { DayTrade } from "../../api";
import { price } from "../../format";
import { SectionHead, Tag } from "../ui";
import TickerLink from "../TickerLink";
import { signed, tone } from "./dayFormat";

const REASONS = new Set(["target", "stop", "rule", "close", "manual", "limit"]);
const reasonText = (r: string) => { const t = r.toLowerCase(); return REASONS.has(t) ? t : t || "other"; };

export default function DayTrades({ rows }: { rows: DayTrade[] }) {
  return (
    <section className="sec">
      <SectionHead title="Today's trades" count={rows.length} />
      {rows.length === 0 ? <div className="row-meta day-note">Closed trades show up here with their profit or loss.</div> : (
        <div className="scroll"><table>
          <thead><tr><th>Time</th><th>Stock</th><th>Buy</th><th>Sell</th><th>Why it closed</th><th>P&amp;L</th></tr></thead>
          <tbody>{rows.map((t) => (
            <tr key={t.id}>
              <td>{t.time ?? ""}</td><td><b><TickerLink symbolId={t.symbol_id} ticker={t.ticker} currency={t.currency} /></b></td>
              <td>{t.buy ? price(t.buy) : "n/a"}</td><td>{price(t.sell)}</td>
              <td><Tag>{reasonText(t.reason)}</Tag></td>
              <td className={tone(t.pnl)}>{signed(t.pnl)}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}

