import { describeStrategy } from "./strategyText";
import type { StrategyDef } from "./api";

const SEED: StrategyDef = {
  buy_all: [{ left: { kind: "indicator", indicator: "rsi", params: { period: 14 } }, op: "below",
    right: { kind: "number", params: {}, value: 30 } }],
  sell_any: [{ left: { kind: "indicator", indicator: "rsi", params: { period: 14 } }, op: "above",
    right: { kind: "number", params: {}, value: 70 } }],
  stop_pct: 10,
};

describe("describeStrategy", () => {
  it("describes the seeded strategy", () => {
    expect(describeStrategy(SEED)).toBe("Buy when RSI 14 < 30 · Sell when RSI 14 > 70 · Stop 10%");
  });

  it("joins rows with and / or and spells out crosses", () => {
    const def: StrategyDef = {
      buy_all: [
        { left: { kind: "indicator", indicator: "close", params: {} }, op: "crosses_above",
          right: { kind: "indicator", indicator: "sma", params: { period: 50 } } },
        { left: { kind: "indicator", indicator: "volume", params: {} }, op: "above",
          right: { kind: "indicator", indicator: "avg_volume", params: { period: 20 } } },
      ],
      sell_any: [
        { left: { kind: "indicator", indicator: "close", params: {} }, op: "crosses_below",
          right: { kind: "indicator", indicator: "ema", params: { period: 20 } } },
        { left: { kind: "indicator", indicator: "rsi", params: { period: 2 } }, op: "above",
          right: { kind: "number", params: {}, value: 90 } },
      ],
      stop_pct: 7.5,
    };
    expect(describeStrategy(def)).toBe(
      "Buy when Close crosses above SMA 50 and Volume > Avg volume 20 · "
      + "Sell when Close crosses below EMA 20 or RSI 2 > 90 · Stop 7.5%");
  });

  it("describes the stabilization indicators", () => {
    const def: StrategyDef = {
      buy_all: [
        { left: { kind: "indicator", indicator: "days_since_low", params: { period: 120 } }, op: "above",
          right: { kind: "number", params: {}, value: 20 } },
        { left: { kind: "indicator", indicator: "volatility", params: { period: 20 } }, op: "below",
          right: { kind: "indicator", indicator: "volatility", params: { period: 60 } } },
      ],
      sell_any: [{ left: { kind: "indicator", indicator: "low", params: {} }, op: "below",
        right: { kind: "indicator", indicator: "lowest_low", params: { period: 20 } } }],
      stop_pct: 15,
    };
    expect(describeStrategy(def)).toBe(
      "Buy when Days since low 120 > 20 and Volatility % 20 < Volatility % 60 · "
      + "Sell when Low < Lowest low 20 · Stop 15%");
  });
});
