import { describeDayStrategy } from "./dayStrategyText";
import type { DayStrategyDef } from "./api";

const ind = (indicator: string, params: Record<string, number> = {}, extra = {}) =>
  ({ kind: "indicator", indicator, params, ...extra }) as DayStrategyDef["buy_all"][number]["left"];

// The same definition as backend DAY_LIBRARY "ORB + VWAP"; the text must equal describe_day_strategy's.
const ORB: DayStrategyDef = {
  markets: ["US", "CA"], use_scan: true, top_n: 20, bar_minutes: 1, entry_from: "09:35", entry_until: "11:30",
  buy_all: [
    { left: ind("close"), op: "crosses_above", right: ind("or_high", { minutes: 5 }) },
    { left: ind("close"), op: "above", right: ind("vwap") },
  ],
  sell_any: [], stop: { kind: "LEVEL", level: "or_low" }, target: { kind: "R", r: 2 },
};

describe("describeDayStrategy", () => {
  it("matches the backend wording for ORB + VWAP", () => {
    expect(describeDayStrategy(ORB)).toBe(
      "1-min bars, entries 09:35-11:30 · Buy when Close crosses above Opening range high 5 min and Close > VWAP"
      + " · Stop at the opening range low · Target 2x the risk");
  });

  it("words scale, bars ago, rising, sell rules, buffer and price exits", () => {
    const d: DayStrategyDef = {
      ...ORB, bar_minutes: 5,
      buy_all: [
        { left: ind("low"), op: "below", right: ind("vwap", {}, { scale: 1.002 }) },
        { left: ind("ema", { period: 20 }), op: "rising", bars: 3 },
        { left: ind("volume"), op: "above", right: ind("avg_volume", { period: 10 }, { bars_ago: 2 }) },
      ],
      sell_any: [{ left: ind("close"), op: "crosses_below", right: ind("vwap") }],
      stop: { kind: "LEVEL", level: "vwap", buffer_pct: 0.3 }, target: { kind: "PRICE", price: 12.5 },
    };
    expect(describeDayStrategy(d)).toBe(
      "5-min bars, entries 09:35-11:30 · Buy when Low < 1.002 x VWAP and EMA 20 rising over 3 bars and Volume > Avg volume 10 2 bars ago"
      + " · Sell when Close crosses below VWAP · Stop at VWAP minus 0.3% · Target at 12.5");
    expect(describeDayStrategy({ ...d, stop: { kind: "PCT", pct: 1 }, target: { kind: "NONE" } })).toMatch(/Stop 1% below entry · No target$/);
  });
});
