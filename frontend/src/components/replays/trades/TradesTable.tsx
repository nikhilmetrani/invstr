import { useState } from "react";
import type { ReplayPosition } from "../../../api";
import type { Ccy } from "../../../format";
import { day, gain, pctPoints, priceIn, qty } from "../../../format";
import { applyFilter, counts, groups, type Filter, type Seg } from "./tradeStats";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const groupLabel = (key: string) => (key.length === 7 ? `${MONTHS[Number(key.slice(5)) - 1]} ${key.slice(0, 4)}` : day(key));
const sentence = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();

type Col = "stock" | "bought" | "sold" | "held" | "shares" | "buy" | "sell" | "result";
const COLS: [Col, string][] = [["stock", "Stock"], ["bought", "Bought"], ["sold", "Sold"], ["held", "Held"], ["shares", "Shares"], ["buy", "Buy"], ["sell", "Sell"], ["result", "Result"]];
const VALUE: Record<Col, (p: ReplayPosition) => string | number> = {
  stock: (p) => p.ticker, bought: (p) => p.bought_at, sold: (p) => p.sold_at ?? "￿",
  held: (p) => p.held_minutes ?? p.held_days, shares: (p) => Number(p.shares), buy: (p) => Number(p.buy_price),
  sell: (p) => (p.sell_price == null ? Infinity : Number(p.sell_price)), result: (p) => (p.result_cad == null ? -Infinity : Number(p.result_cad)),
};

function Row({ p, max }: { p: ReplayPosition; max: number }) {
  const r = p.result_cad == null ? null : Number(p.result_cad);
  return (
    <tr>
      <td>{p.ticker}{p.currency === "USD" && <span className="tr-tag">USD</span>}</td>
      <td>{day(p.bought_date)}</td>
      <td>{p.sold_date ? day(p.sold_date) : <span className="muted">still open</span>}</td>
      <td>{p.held_minutes != null ? `${p.held_minutes} min` : `${p.held_days} d`}</td>
      <td>{qty(p.shares)}</td>
      <td>{priceIn(p.buy_price, p.currency as Ccy)}</td>
      <td>{p.sell_price == null ? "—" : priceIn(p.sell_price, p.currency as Ccy)}</td>
      <td className={r == null ? undefined : r > 0 ? "up" : r < 0 ? "dn" : undefined}>
        {r == null ? "—" : <>{gain(p.result_cad as string, "CAD")}{p.result_pct != null && <span className="muted"> {pctPoints(p.result_pct)}</span>}</>}
      </td>
      <td className="tr-barcell" aria-hidden="true">
        <span className="tr-axis">
          <span className="tr-zero" />
          {r != null && <span className={`tr-bar ${r < 0 ? "neg" : "pos"}${p.open ? " faint" : ""}`} style={{ width: `${(Math.abs(r) / max) * 50}%` }} />}
        </span>
      </td>
      <td><span className={`tr-pill${p.exit === "STOP" ? " dn" : ""}`}>{sentence(p.exit)}</span></td>
    </tr>
  );
}

interface Props { rows: ReplayPosition[]; filter: Filter; onFilter(f: Filter): void }

export default function TradesTable({ rows, filter, onFilter }: Props) {
  const [sort, setSort] = useState<{ col: Col; asc: boolean } | null>(null);
  const c = counts(rows);
  const shown = applyFilter(rows, filter);
  const max = Math.max(1, ...rows.map((p) => Math.abs(Number(p.result_cad ?? 0))));
  const stocks = [...new Map(rows.map((p) => [p.symbol_id, p.ticker])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const segs: [Seg, string][] = [["ALL", `All ${c.all}`], ["WIN", `Winners ${c.win}`], ["LOSS", `Losers ${c.loss}`], ["OPEN", `Still open ${c.open}`]];

  const clickHead = (col: Col) => setSort(sort?.col === col ? { col, asc: !sort.asc } : { col, asc: true });
  const sorted = sort && [...shown].sort((a, b) => {
    const x = VALUE[sort.col](a), y = VALUE[sort.col](b);
    return (x < y ? -1 : x > y ? 1 : 0) * (sort.asc ? 1 : -1);
  });

  return (
    <div>
      <div className="tr-filters">
        <div className="seg" role="group" aria-label="Show">
          {segs.map(([k, label]) => (
            <button key={k} type="button" aria-pressed={filter.seg === k} className={filter.seg === k ? "on" : undefined}
              onClick={() => onFilter({ ...filter, seg: k })}>{label}</button>
          ))}
        </div>
        <select aria-label="Stock" value={filter.symbolId ?? ""} onChange={(e) => onFilter({ ...filter, symbolId: e.target.value === "" ? null : Number(e.target.value) })}>
          <option value="">Stock: any</option>
          {stocks.map(([id, t]) => <option key={id} value={id}>{t}</option>)}
        </select>
      </div>
      {shown.length === 0 ? <p className="small muted">No trades match.</p> : (
        <div className="cmp-table-wrap">
          <table className="cmp-table tr-table" aria-label="Trades">
            <thead><tr>
              {COLS.map(([col, label]) => (
                <th key={col} scope="col" aria-sort={sort?.col === col ? (sort.asc ? "ascending" : "descending") : undefined}>
                  <button type="button" className="link" onClick={() => clickHead(col)}>{label}{sort?.col === col && (sort.asc ? " ▲" : " ▼")}</button>
                </th>
              ))}
              <th scope="col"><span className="sr-only">Result bar</span></th>
              <th scope="col">Exit</th>
            </tr></thead>
            <tbody>
              {sorted
                ? sorted.map((p) => <Row key={p.position_id} p={p} max={max} />)
                : groups(shown).flatMap((g) => [
                  <tr key={`g-${g.key}`} className="tr-group">
                    <th scope="colgroup" colSpan={7}>{groupLabel(g.key)} <span className="muted">· {g.rows.length} {g.rows.length === 1 ? "position" : "positions"}</span></th>
                    <td colSpan={3} className={g.resultCad > 0 ? "up" : g.resultCad < 0 ? "dn" : undefined}>{gain(String(g.resultCad), "CAD")}</td>
                  </tr>,
                  ...g.rows.map((p) => <Row key={p.position_id} p={p} max={max} />),
                ])}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
