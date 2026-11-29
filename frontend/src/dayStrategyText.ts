import type { DayCondition, DayIndicator, DayOp, DayOperand, DayStrategyDef } from "./api";

// Mirrors backend day/text.py (describe_day_strategy); keep the wording identical.
export const DAY_LABELS: Record<DayIndicator, string> = {
  close: "Close", open: "Open", high: "High", low: "Low", volume: "Volume",
  vwap: "VWAP", or_high: "Opening range high", or_low: "Opening range low",
  rel_volume: "Relative volume", gap_pct: "Gap %", day_high: "Day high",
  day_low: "Day low", minutes_since_open: "Minutes since open", rsi: "RSI",
  sma: "SMA", ema: "EMA", avg_volume: "Avg volume", lowest_low: "Lowest low",
  highest_high: "Highest high",
};
export const DAY_OP_LABELS: Record<DayOp, string> = {
  above: ">", below: "<", crosses_above: "crosses above", crosses_below: "crosses below",
  rising: "rising", falling: "falling",
};
/** The one parameter an indicator takes: its name and allowed range. */
export const DAY_PARAMS: Partial<Record<DayIndicator, { name: string; min: number; max: number; def: number; unit?: string }>> = {
  rsi: { name: "period", min: 2, max: 200, def: 14 }, sma: { name: "period", min: 2, max: 200, def: 20 },
  ema: { name: "period", min: 2, max: 200, def: 20 }, avg_volume: { name: "period", min: 2, max: 200, def: 10 },
  lowest_low: { name: "period", min: 2, max: 200, def: 10 }, highest_high: { name: "period", min: 2, max: 200, def: 10 },
  or_high: { name: "minutes", min: 1, max: 60, def: 5, unit: "min" },
  or_low: { name: "minutes", min: 1, max: 60, def: 5, unit: "min" },
  rel_volume: { name: "days", min: 2, max: 30, def: 14, unit: "days" },
};
export const LEVELS: Record<string, string> = {
  or_low: "the opening range low", or_high: "the opening range high", vwap: "VWAP",
  day_low: "the day's low", day_high: "the day's high",
};

/** Number text like Python's `f"{v:g}"` for the values the builder allows. */
const n = (v: number) => (Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6))));

function operand(o: DayOperand): string {
  let text: string;
  if (o.kind === "number") text = n(o.value ?? 0);
  else {
    text = DAY_LABELS[o.indicator!];
    const vals = Object.values(o.params ?? {});
    if (vals.length) text += ` ${vals[0]}${DAY_PARAMS[o.indicator!]?.unit ? ` ${DAY_PARAMS[o.indicator!]!.unit}` : ""}`;
  }
  if (o.bars_ago) text += ` ${o.bars_ago} bars ago`;
  if (o.scale != null && o.scale !== 1) text = `${n(o.scale)} x ${text}`;
  return text;
}

function condition(c: DayCondition): string {
  if (c.op === "rising" || c.op === "falling") return `${operand(c.left)} ${c.op} over ${c.bars ?? 3} bars`;
  return `${operand(c.left)} ${DAY_OP_LABELS[c.op]} ${operand(c.right!)}`;
}

export function describeStop(s: DayStrategyDef["stop"], short = false): string {
  if (s.kind === "PCT") return `Stop ${n(s.pct)}% ${short ? "above" : "below"} entry`;
  if (s.kind === "PRICE") return `Stop at ${n(s.price)}`;
  return `Stop at ${LEVELS[s.level]}${s.buffer_pct ? ` ${short ? "plus" : "minus"} ${n(s.buffer_pct)}%` : ""}`;
}

export function describeTarget(t: DayStrategyDef["target"], short = false): string {
  switch (t.kind) {
    case "NONE": return "No target";
    case "PCT": return `Target ${n(t.pct)}% ${short ? "below" : "above"} entry`;
    case "R": return `Target ${n(t.r)}x the risk`;
    case "PRICE": return `Target at ${n(t.price)}`;
    default: return `Target ${LEVELS[t.level]}`;
  }
}

/** "1-min bars, entries 09:35-11:30 · Buy when ... · Stop at the opening range low · Target 2x the risk" */
export function describeDayStrategy(d: DayStrategyDef): string {
  const short = d.direction === "SHORT";
  const [enter, leave] = short ? ["Short", "Cover"] : ["Buy", "Sell"];
  const parts = [`${d.bar_minutes}-min bars, entries ${d.entry_from}-${d.entry_until}`,
    `${enter} when ${d.buy_all.map(condition).join(" and ")}`];
  if (d.sell_any.length) parts.push(`${leave} when ${d.sell_any.map(condition).join(" or ")}`);
  parts.push(describeStop(d.stop, short), describeTarget(d.target, short));
  return parts.join(" · ");
}

/** "US and TSX" for a card's Markets line. */
export function describeUniverse(d: DayStrategyDef): string {
  return d.markets.map((m) => (m === "CA" ? "TSX" : "US")).join(" and ");
}
