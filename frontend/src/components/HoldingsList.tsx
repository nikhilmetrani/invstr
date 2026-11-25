import { useState } from "react";
import ByClaude from "./ByClaude";
import Icon from "./Icon";
import type { Currency, PositionView, SellCheck } from "../api";
import { price, qty } from "../format";
import ResearchBadge, { CopyRequestLink } from "./ResearchBadge";
import type { ResearchApi } from "./useResearch";

const money = (v: string, c: Currency) => {
  const p = price(v.replace("-", ""));
  return `${v.startsWith("-") ? "-" : ""}${c === "USD" ? "US" : ""}${p}`;
};
const signed = (v: string, c: Currency) => `${Number(v) < 0 ? "" : "+"}${money(v, c)}`;

/** The lines under a holding saying what the daily run checks for its sell. */
export function sellCheckLines(p: PositionView): string[] {
  const checks: SellCheck[] = p.sell_check ?? [];
  const rules = checks.filter((c): c is Extract<SellCheck, { kind: "rule" }> => c.kind === "rule");
  const lines = rules.map((c) => {
    const when = c.conditions.map((k) => `${k.text} · now ${k.value}`).join(" or ");
    return `${rules.length > 1 ? `${c.strategy}: sells` : "Sells"} when ${when}`;
  });
  for (const c of checks) {
    if (c.kind === "no_data") lines.push(`Can't check ${p.ticker} yet: not enough price history`);
    else if (c.kind === "none") lines.push("No strategy sells it");
    else if (c.kind === "pending") lines.push("Sell order pending");
  }
  return lines;
}

export default function HoldingsList({ positions, selectedId, planSymbolIds = [], research, onSell, onPlan, onSaveStop }: {
  positions: PositionView[]; selectedId: number | null;
  /** Stocks that have a holding plan. */
  planSymbolIds?: number[];
  /** Research notes by stock; omitted = no research UI. */
  research?: ResearchApi;
  onPlan: (p: PositionView) => void;
  onSell: (p: PositionView) => void;
  onSaveStop: (p: PositionView, stop: string | null) => Promise<unknown>;
}) {
  const [menu, setMenu] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [stop, setStop] = useState("");
  const [error, setError] = useState<string | null>(null);

  if (positions.length === 0) return <p className="muted small">No holdings yet. Search a stock to buy one, or import your holdings from Accounts.</p>;

  const save = async (p: PositionView, value: string | null) => {
    setError(null);
    try { await onSaveStop(p, value); setEditing(null); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not save the stop"); }
  };

  return (
    <div>
      {positions.map((p, i) => {
        const first = positions.findIndex((q) => q.symbol_id === p.symbol_id) === i;
        const pnl = p.unrealized_pnl;
        return (
          <div key={p.id} id={first ? `holding-${p.symbol_id}` : undefined} className={p.id === selectedId ? "hrow sel" : "hrow"}>
            <button type="button" className="hrow-main" onClick={() => onSell(p)}>
              <span>
                <span className="t">{p.ticker}</span>
                {p.source !== "APP" && <span className="tag">Imported</span>}
                {p.created_by === "claude" && <ByClaude reason={p.reason} />}
                {planSymbolIds.includes(p.symbol_id) && <span className="tag">Plan</span>}
                <span className="s">
                  {qty(p.shares)} sh · avg {money(p.avg_cost, p.currency)} ·{" "}
                  {p.stop_price ? `stop ${money(p.stop_price, p.currency)}` : "no stop"}
                </span>
                {sellCheckLines(p).map((l) => <span key={l} className="s sellcheck">{l}</span>)}
              </span>
              <span className="right">
                {p.market_value ? money(p.market_value, p.currency) : "n/a"}
                {pnl != null && <span className={`s ${Number(pnl) < 0 ? "dn" : "up"}`}>{signed(pnl, p.currency)}</span>}
              </span>
            </button>
            {research && (research.latest[p.symbol_id]
              ? <ResearchBadge note={research.latest[p.symbol_id]} onOpen={() => research.open(p.symbol_id, p.ticker)} />
              : <CopyRequestLink ticker={p.ticker} onCopy={() => research.copy(p.symbol_id)} />)}
            <button type="button" className="kebab" aria-label={`Menu for ${p.ticker}`} aria-haspopup="menu"
              aria-expanded={menu === p.id} onClick={() => setMenu(menu === p.id ? null : p.id)}>⋯</button>
            {menu === p.id && (
              <div className="hmenu" role="menu">
                <button type="button" role="menuitem" onClick={() => { setMenu(null); onSell(p); }}><Icon name="sell" />Sell</button>
                <button type="button" role="menuitem" onClick={() => {
                  setMenu(null); setEditing(p.id); setStop(p.stop_price ?? ""); setError(null);
                }}><Icon name="edit" />Edit stop</button>
                <button type="button" role="menuitem" onClick={() => { setMenu(null); onPlan(p); }}><Icon name="list" />Plan</button>
              </div>
            )}
            {editing === p.id && (
              <form className="stopform" onSubmit={(e) => { e.preventDefault(); void save(p, stop.trim() || null); }}>
                <label>Stop price <input type="number" step="0.01" min="0" value={stop}
                  onChange={(e) => setStop(e.target.value)} /></label>
                <button type="submit" className="primary"><Icon name="save" />Save stop</button>
                {p.stop_price && <button type="button" className="link" onClick={() => void save(p, null)}><Icon name="x" />Remove stop</button>}
                <button type="button" className="link" onClick={() => setEditing(null)}><Icon name="x" />Cancel</button>
                {error && <span className="error small" role="alert">{error}</span>}
              </form>
            )}
          </div>
        );
      })}
    </div>
  );
}
