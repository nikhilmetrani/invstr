import type { CondOp, Condition, Indicator, Operand, StrategyDef } from "./api";

export const INDICATOR_LABELS: Record<Indicator, string> = {
  rsi: "RSI", sma: "SMA", ema: "EMA", close: "Close", open: "Open", high: "High", low: "Low",
  volume: "Volume", avg_volume: "Avg volume",
  lowest_low: "Lowest low", highest_high: "Highest high", days_since_low: "Days since low",
  volatility: "Volatility %",
};
export const OP_LABELS: Record<CondOp, string> = {
  above: ">", below: "<", crosses_above: "crosses above", crosses_below: "crosses below",
};
/** Indicators that take a period (2-200); the rest take none. */
export const NEEDS_PERIOD: ReadonlySet<Indicator> = new Set<Indicator>([
  "rsi", "sma", "ema", "avg_volume", "lowest_low", "highest_high", "days_since_low", "volatility",
]);

function operand(o: Operand): string {
  if (o.kind === "number") return String(o.value);
  const ind = o.indicator!;
  return o.params.period != null && NEEDS_PERIOD.has(ind)
    ? `${INDICATOR_LABELS[ind]} ${o.params.period}` : INDICATOR_LABELS[ind];
}

const condition = (c: Condition) => `${operand(c.left)} ${OP_LABELS[c.op]} ${operand(c.right)}`;

/** The labelled rules of a card: [["Buy", "RSI 14 < 30"], ["Sell", "RSI 14 > 70"], ["Stop", "10%"]]. */
export function strategyRules(def: StrategyDef): [string, string][] {
  const short = def.direction === "SHORT";
  return [
    [short ? "Short" : "Buy", def.buy_all.map(condition).join(" and ")],
    [short ? "Cover" : "Sell", def.sell_any.map(condition).join(" or ")],
    ["Stop", short ? `${def.stop_pct}% above entry` : `${def.stop_pct}%`],
  ];
}

/** "Buy when RSI 14 < 30 · Sell when RSI 14 > 70 · Stop 10%" */
export function describeStrategy(def: StrategyDef): string {
  const [buy, sell, stop] = strategyRules(def);
  return [`${buy[0]} when ${buy[1]}`, `${sell[0]} when ${sell[1]}`, `Stop ${stop[1]}`].join(" · ");
}
