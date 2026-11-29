import { Fragment, useState } from "react";
import ByClaude from "./ByClaude";
import type { Currency, PositionView, SellCheck } from "../api";
import { price, qty } from "../format";
import ResearchBadge from "./ResearchBadge";
import type { ResearchApi } from "./useResearch";
import { Button, Empty, OverflowMenu, Row, SectionHead, Tag } from "./ui";
import TickerLink from "./TickerLink";

const money = (v: string, c: Currency) => {
  const p = price(v.replace("-", ""));
  return `${v.startsWith("-") ? "-" : ""}${c === "USD" ? "US" : ""}${p}`;
};
const signed = (v: string, c: Currency) => `${Number(v) < 0 ? "" : "+"}${money(v, c)}`;

/** The lines under a holding saying what the daily run checks for its sell (a short's cover). */
export function sellCheckLines(p: PositionView): string[] {
  const checks: SellCheck[] = p.sell_check ?? [];
  const short = p.direction === "SHORT";
  const rules = checks.filter((c): c is Extract<SellCheck, { kind: "rule" }> => c.kind === "rule");
  const lines = rules.map((c) => {
    const when = c.conditions.map((k) => `${k.text} · now ${k.value}`).join(" or ");
    const verb = short ? "covers" : "sells";
    return `${rules.length > 1 ? `${c.strategy}: ${verb}` : short ? "Covers" : "Sells"} when ${when}`;
  });
  for (const c of checks) {
    if (c.kind === "no_data") lines.push(`Can't check ${p.ticker} yet: not enough price history`);
    else if (c.kind === "none") lines.push(short ? "No strategy covers it" : "No strategy sells it");
    else if (c.kind === "pending") lines.push(short ? "Cover order pending" : "Sell order pending");
  }
  return lines;
}

/** The dot beside a sell check: hollow while the rule waits, warn once it has hit or an order is pending. */
function checkDot(p: PositionView): "idle" | "warn" | null {
  const checks: SellCheck[] = p.sell_check ?? [];
  if (checks.some((c) => c.kind === "pending" || (c.kind === "rule" && c.conditions.some((k) => k.triggered)))) return "warn";
  return checks.some((c) => c.kind === "rule") ? "idle" : null;
}

export default function HoldingsList({ positions, selectedId, planSymbolIds = [], research, onSell, onCover = onSell, onPlan, onSaveStop, bare = false }: {
  positions: PositionView[]; selectedId: number | null;
  /** No heading (the home's Open tab names it). */
  bare?: boolean;
  /** Stocks that have a holding plan. */
  planSymbolIds?: number[];
  /** Research notes by stock; omitted = no research UI. */
  research?: ResearchApi;
  onPlan: (p: PositionView) => void;
  onSell: (p: PositionView) => void;
  /** Opens the ticket on Cover for a short (defaults to onSell). */
  onCover?: (p: PositionView) => void;
  onSaveStop: (p: PositionView, stop: string | null) => Promise<unknown>;
}) {
  const [editing, setEditing] = useState<number | null>(null);
  const [stop, setStop] = useState("");
  const [error, setError] = useState<string | null>(null);

  const save = async (p: PositionView, value: string | null) => {
    setError(null);
    try { await onSaveStop(p, value); setEditing(null); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not save the stop"); }
  };

  // Long is tagged only beside shorts, where it tells the two apart.
  const anyShort = positions.some((p) => p.direction === "SHORT");

  return (
    <div className="sec">
      {!bare && <SectionHead title="Holdings" count={positions.length} />}
      {positions.length === 0 && (
        <Empty title="No holdings yet">Press Buy to add a stock, or import your holdings from Accounts.</Empty>
      )}
      {positions.map((p, i) => {
        const first = positions.findIndex((q) => q.symbol_id === p.symbol_id) === i;
        const pnl = p.unrealized_pnl;
        const note = research?.latest[p.symbol_id];
        const dot = checkDot(p);
        const checks = sellCheckLines(p);
        const cost = Number(p.avg_cost) * Number(p.shares);
        const pct = pnl != null && cost > 0 ? (Number(pnl) / cost) * 100 : null;
        const short = p.direction === "SHORT";
        const close = short ? onCover : onSell;
        return (
          <Fragment key={p.id}>
            <Row id={first ? `holding-${p.symbol_id}` : undefined} selected={p.id === selectedId} onOpen={() => close(p)}
              titleAction={<TickerLink symbolId={p.symbol_id} ticker={p.ticker} currency={p.currency} icon />}
              title={<>
                {p.ticker}
                {short ? <Tag tone="down">Short</Tag> : anyShort && <Tag>Long</Tag>}
                {p.source !== "APP" && <Tag>Imported</Tag>}
                {p.created_by === "claude" && <ByClaude nested reason={p.reason} />}
                {planSymbolIds.includes(p.symbol_id) && <Tag>Plan</Tag>}
              </>}
              meta={[`${qty(p.shares)} sh`, `avg ${money(p.avg_cost, p.currency)}`,
                p.stop_price ? `stop ${money(p.stop_price, p.currency)} ${short ? "↑" : "↓"}` : "no stop"]}
              lines={checks.map((l, k) => (
                <span key={k} className={dot === null ? "faint" : undefined}>
                  {k === 0 && dot && <span className={`dot ${dot}`} aria-hidden="true" />}{l}
                </span>
              ))}
              num={p.market_value
                ? short ? <>{money(p.market_value, p.currency)}<small className="mute">to buy back</small></> : money(p.market_value, p.currency)
                : "n/a"}
              sub={pnl != null
                ? <span className={Number(pnl) < 0 ? "dn" : "up"}>
                    {signed(pnl, p.currency)}{pct != null && ` · ${pct < 0 ? "-" : "+"}${Math.abs(pct).toFixed(1)}%`}</span>
                : undefined}
              actions={<>
                {note && <ResearchBadge note={note} onOpen={() => research.open(p.symbol_id, p.ticker)} />}
                <OverflowMenu label={`Menu for ${p.ticker}`} items={[
                  short
                    ? { label: "Cover", icon: "buy", onSelect: () => onCover(p) }
                    : { label: "Sell", icon: "sell", onSelect: () => onSell(p) },
                  { label: "Edit stop", icon: "edit", onSelect: () => { setEditing(p.id); setStop(p.stop_price ?? ""); setError(null); } },
                  { label: "Plan", icon: "list", onSelect: () => onPlan(p) },
                  ...(research ? [{ label: "Copy research request", icon: "copy" as const, onSelect: () => research.copy(p.symbol_id) }] : []),
                ]} />
              </>} />
            {editing === p.id && (
              <form className="stopform" onSubmit={(e) => { e.preventDefault(); void save(p, stop.trim() || null); }}>
                <label>Stop price <input type="number" step="0.01" min="0" value={stop}
                  onChange={(e) => setStop(e.target.value)} /></label>
                <Button type="submit" kind="primary" size="sm" icon="save">Save stop</Button>
                {p.stop_price && <Button kind="quiet" size="sm" icon="x" onClick={() => void save(p, null)}>Remove stop</Button>}
                <Button kind="quiet" size="sm" icon="x" onClick={() => setEditing(null)}>Cancel</Button>
                {error && <span className="error small" role="alert">{error}</span>}
              </form>
            )}
          </Fragment>
        );
      })}
    </div>
  );
}
