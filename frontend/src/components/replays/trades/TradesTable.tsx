import { useState } from "react";
import { Button, FilterBar, Tag } from "../../ui";
import TickerLink from "../../TickerLink";
import type { ReplayPosition } from "../../../api";
import type { Ccy } from "../../../format";
import { day, gain, pctPoints, priceIn, qty } from "../../../format";
import { applyFilter, counts, groups, isShort, when, type Filter, type Seg as SegKey } from "./tradeStats";
import MultiPick from "../../MultiPick";
import SinglePick from "../../SinglePick";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const groupLabel = (key: string) => (key.length === 7 ? `${MONTHS[Number(key.slice(5)) - 1]} ${key.slice(0, 4)}` : day(key));
const sentence = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();

type Col = "stock" | "bought" | "sold" | "held" | "shares" | "buy" | "sell" | "result";
// Entry and exit, not bought and sold: a short opens with a sale and closes with a buy.
const COLS: [Col, string][] = [["stock", "Stock"], ["bought", "Entry"], ["sold", "Exit"], ["held", "Held"], ["shares", "Shares"], ["buy", "Entry price"], ["sell", "Exit price"], ["result", "Result"]];
const VALUE: Record<Col, (p: ReplayPosition) => string | number> = {
  stock: (p) => p.ticker, bought: (p) => p.bought_at, sold: (p) => p.sold_at ?? "￿",
  held: (p) => p.held_minutes ?? p.held_days, shares: (p) => Number(p.shares), buy: (p) => Number(p.buy_price),
  sell: (p) => (p.sell_price == null ? Infinity : Number(p.sell_price)), result: (p) => (p.result_cad == null ? -Infinity : Number(p.result_cad)),
};

function Row({ p, max }: { p: ReplayPosition; max: number }) {
  const r = p.result_cad == null ? null : Number(p.result_cad);
  return (
    <tr>
      <td><TickerLink symbolId={p.symbol_id} ticker={p.ticker} currency={p.currency} />{p.currency === "USD" && <> <Tag>USD</Tag></>}{isShort(p) && <> <Tag tone="down">Short</Tag></>}</td>
      <td>{when(p, "bought")}</td>
      <td>{p.sold_date ? when(p, "sold") : <span className="muted">still open</span>}</td>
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
      <td>{p.imported && <><Tag>Imported</Tag> </>}<Tag tone={p.exit === "STOP" ? "down" : "neutral"}>{sentence(p.exit)}</Tag></td>
    </tr>
  );
}

interface Props { rows: ReplayPosition[]; filter: Filter; onFilter(f: Filter): void }

export default function TradesTable({ rows, filter, onFilter }: Props) {
  const [sort, setSort] = useState<{ col: Col; asc: boolean } | null>(null);
  const c = counts(rows);
  const shown = applyFilter(rows, filter);
  const max = Math.max(1, ...rows.map((p) => Math.abs(Number(p.result_cad ?? 0))));
  const tradesOf = new Map<number, number>();
  rows.forEach((p) => tradesOf.set(p.symbol_id, (tradesOf.get(p.symbol_id) ?? 0) + 1));
  const stocks = [...new Map(rows.map((p) => [p.symbol_id, p.ticker])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const segs: [SegKey, string, number][] = [["ALL", "All", c.all], ["WIN", "Winners", c.win], ["LOSS", "Losers", c.loss], ["OPEN", "Open", c.open]];

  const clickHead = (col: Col) => setSort(sort?.col === col ? { col, asc: !sort.asc } : { col, asc: true });
  const sorted = sort && [...shown].sort((a, b) => {
    const x = VALUE[sort.col](a), y = VALUE[sort.col](b);
    return (x < y ? -1 : x > y ? 1 : 0) * (sort.asc ? 1 : -1);
  });

  return (
    <div>
      <FilterBar result={`${shown.length} of ${rows.length} ${rows.length === 1 ? "trade" : "trades"}`}>
        <SinglePick size="filter" label="Result" value={filter.seg} reset="ALL" onChange={(k) => onFilter({ ...filter, seg: k })}
          options={segs.map(([value, label, n]) => ({ value, label, meta: String(n) }))} />
        <MultiPick trigger="filter" label="Stocks" noun="stocks" sheetTitle="Show stocks"
          items={stocks.map(([id, t]) => ({ id, label: t, count: tradesOf.get(id) }))} selected={filter.symbolIds}
          onToggle={(id, on) => onFilter({ ...filter, symbolIds: on ? [...filter.symbolIds, id] : filter.symbolIds.filter((x) => x !== id) })}
          onClear={() => onFilter({ ...filter, symbolIds: [] })} />
      </FilterBar>
      {shown.length === 0 ? <p className="small muted">No trades match.</p> : (
        <div className="cmp-table-wrap">
          <table className="cmp-table tr-table" aria-label="Trades">
            <thead><tr>
              {COLS.map(([col, label]) => (
                <th key={col} scope="col" aria-sort={sort?.col === col ? (sort.asc ? "ascending" : "descending") : undefined}>
                  <Button kind="quiet" size="sm" onClick={() => clickHead(col)}>{label}{sort?.col === col && (sort.asc ? " ▲" : " ▼")}</Button>
                </th>
              ))}
              <th scope="col"><span className="sr-only">Result bar</span></th>
              <th scope="col">Reason</th>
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
