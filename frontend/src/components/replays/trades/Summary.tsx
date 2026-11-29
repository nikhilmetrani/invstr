import { useState } from "react";
import { Button, Tag } from "../../ui";
import type { ReplayPosition } from "../../../api";
import { cadWhole, gain, pctPoints } from "../../../format";
import { bestWorst, byStock, isShort, summary, when } from "./tradeStats";

const signed = (n: number) => `${n > 0 ? "+" : ""}${cadWhole(n)}`;
const tone = (n: number) => (n > 0 ? "up" : n < 0 ? "dn" : "");

function holdText(s: ReturnType<typeof summary>): string {
  if (s.avgHoldMinutes != null) return `${Math.round(s.avgHoldMinutes)} min`;
  return s.avgHoldDays == null ? "—" : `${Math.round(s.avgHoldDays)} d`;
}

function Best({ title, rows }: { title: string; rows: ReplayPosition[] }) {
  return (
    <div>
      <h4>{title}</h4>
      {rows.length === 0 ? <p className="small muted">None.</p> : (
        <ul className="plain small tr-best" aria-label={title}>
          {rows.map((p) => (
            <li key={p.position_id}>
              <b>{p.ticker}</b> {isShort(p) && <><Tag tone="down">Short</Tag> </>}<span className="muted">{when(p, "bought", null)} → {p.sold_date ? when(p, "sold") : "open"}</span>
              {p.exit === "STOP" && <Tag tone="down">Stop</Tag>}
              <span className={`tr-best-val ${tone(Number(p.result_cad))}`}>{gain(p.result_cad ?? "0", "CAD")}{p.result_pct != null && ` (${pctPoints(p.result_pct)})`}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function Summary({ rows, onPickStock }: { rows: ReplayPosition[]; onPickStock(symbolId: number): void }) {
  const [all, setAll] = useState(false);
  const s = summary(rows);
  const stocks = byStock(rows);
  const shown = !all && stocks.length > 10 ? [...stocks.slice(0, 5), ...stocks.slice(-5)] : stocks;
  const max = Math.max(1, ...stocks.map((x) => Math.abs(x.resultCad)));
  const { best, worst } = bestWorst(rows);
  const figures: [string, string][] = [
    ["Closed trades", String(s.closed)], ["Winners", String(s.winners)], ["Losers", String(s.losers)],
    ["Average hold", holdText(s)], ["Ended by stop", String(s.stopped)], ["Open", String(s.open)],
  ];
  return (
    <div>
      <div className="tr-figures">
        {figures.map(([k, v]) => <div key={k}><div className="big">{v}</div><div className="small muted">{k}</div></div>)}
      </div>
      <h4>Result by stock</h4>
      <ul className="plain tr-stocks" aria-label="Result by stock">
        {shown.map((x) => (
          <li key={x.symbolId}>
            <Button kind="quiet" size="sm" className="tr-tick" onClick={() => onPickStock(x.symbolId)}>{x.ticker}</Button>
            <span className="tr-axis" aria-hidden="true">
              <span className="tr-zero" />
              <span className={`tr-bar ${x.resultCad < 0 ? "neg" : "pos"}`} style={{ width: `${(Math.abs(x.resultCad) / max) * 50}%` }} />
            </span>
            <span className={`small ${tone(x.resultCad)}`}>{signed(x.resultCad)}</span>
          </li>
        ))}
      </ul>
      {stocks.length > 10 && (
        <Button kind="quiet" size="sm" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${stocks.length}`}</Button>
      )}
      <div className="tr-best-grid">
        <Best title="Best trades" rows={best} />
        <Best title="Worst trades" rows={worst} />
      </div>
    </div>
  );
}
