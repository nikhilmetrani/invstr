import type { ReplayRow } from "../../api";
import { day } from "../../format";
import { differences, MAX_COMPARE, sharedBuyAndHold, samePeriod, tick, toLines } from "./compare";

const pt = (date: string, r: string, v: string) => ({ date, return_pct: r, value_cad: v });
const mk = (id: number, over: Partial<ReplayRow> = {}): ReplayRow => ({
  id, kind: "INVESTING", stocks: "BROADER", months: 6, watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US", "CA"], scan_top_n: 10, broader: true, strategy_id: id, strategy: `S${id}`, account_id: 1, days_requested: 0,
  start: "2026-05-24", end: "2026-11-24", status: "DONE", progress: 100, message: "", source_note: "", created_by: null, reason: null,
  started_at: null, finished_at: null, step_done: null, step_total: null, step_started_at: null, stop_requested: false, phase: null, trade_count: 0,
  return_pct: "5", largest_drop_pct: null, win_rate: null, avg_win_pct: null, avg_loss_pct: null, closed_trades: 0,
  trades_per_day: null, days: [], spark: [], end_value_cad: null, start_value_cad: null, gain_cad: null, cash_cad: "25000", cash_usd: "25000", stock_count: 10,
  settings: null, strategy_kind: "INVESTING", rules_changed: false, rules: null,
  series: [pt("2026-05-24", "0", "50000"), pt("2026-05-25", "2", "51000")],
  buy_and_hold: { return_pct: "3", largest_drop_pct: null, series: [pt("2026-05-24", "0", "50000"), pt("2026-05-25", "1", "50500")] },
  ...over,
});

describe("tick", () => {
  const rows = [mk(1), mk(2), mk(3, { status: "RUNNING" }), mk(4, { kind: "DAY" }), ...[5, 6, 7, 8].map((i) => mk(i))];
  it("unticks a ticked row", () => expect(tick([1, 2], rows[0], rows)).toEqual({ ticked: [2], note: null }));
  it("refuses running", () => expect(tick([1], rows[2], rows)).toEqual({ ticked: [1], note: null }));
  it("replaces on other kind", () => expect(tick([1, 2], rows[3], rows)).toEqual({ ticked: [4], note: null }));
  it("caps at 6 with note", () => {
    expect(MAX_COMPARE).toBe(6);
    expect(tick([1, 2, 5, 6, 7, 8].slice(0, 6), mk(9), [...rows, mk(9)])).toEqual({
      ticked: [1, 2, 5, 6, 7, 8], note: "Up to 6 replays can be compared.",
    });
  });
  it("adds", () => expect(tick([1], rows[1], rows)).toEqual({ ticked: [1, 2], note: null }));
});

describe("differences", () => {
  it("lists in order", () => {
    expect(differences([mk(1), mk(2, { start: "2026-06-01", cash_cad: "10000" })])).toEqual(["Different periods", "Different starting cash"]);
  });
  it("none when alike", () => expect(differences([mk(1), mk(2)])).toEqual([]));
  it("stocks, settings and rules", () => {
    const s = { risk_pct: "1", concentration_pct: "20", stop_pct: "10", commission_per_trade: "1", fx_fee_kind: "PCT", fx_fee_value: "1" };
    expect(differences([mk(1, { settings: s }), mk(2, { stock_count: 20, settings: { ...s, stop_pct: "5" }, rules: { a: 1 } })]))
      .toEqual(["Different stocks", "Different settings", "Different rules"]);
  });
});

describe("samePeriod and sharedBuyAndHold", () => {
  it("compare start and end", () => {
    expect(samePeriod([mk(1), mk(2)])).toBe(true);
    expect(samePeriod([mk(1), mk(2, { end: "2026-11-20" })])).toBe(false);
  });
  it("needs the same stocks too", () => {
    expect(sharedBuyAndHold([mk(1), mk(2)])).toBe(true);
    expect(sharedBuyAndHold([mk(1), mk(2, { stock_count: 11 })])).toBe(false);
  });
});

describe("toLines", () => {
  it("from start uses index and notes", () => {
    const lines = toLines([mk(1)], "start", "pct");
    expect(lines[0].points[0]).toEqual({ x: 0, y: 0, note: day("2026-05-24") });
    expect(lines[0].points[1].x).toBe(1);
    expect(lines[0].color).toBe("var(--series-1)");
  });
  it("by date uses epoch ms and the C$ value", () => {
    const lines = toLines([mk(1)], "date", "cad");
    expect(lines[0].points[1]).toEqual({ x: Date.parse("2026-05-25T00:00:00Z"), y: 51000 });
  });
  it("one buy-and-hold when shared, one per run otherwise", () => {
    const shared = toLines([mk(1), mk(2)], "date", "pct");
    expect(shared.map((l) => l.id)).toEqual(["run-1", "run-2", "bh"]);
    expect(shared[2]).toMatchObject({ dashed: true, color: "var(--ink-2)", label: "Buy-and-hold" });
    const split = toLines([mk(1), mk(2, { stock_count: 11 })], "date", "pct");
    expect(split.map((l) => l.label)).toEqual(["S1", "S2", "Buy-and-hold (S1)", "Buy-and-hold (S2)"]);
  });
  it("day runs have no buy-and-hold", () => {
    expect(toLines([mk(1, { kind: "DAY", buy_and_hold: null }), mk(2, { kind: "DAY", buy_and_hold: null })], "date", "pct")).toHaveLength(2);
  });
});
