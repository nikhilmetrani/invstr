import type { ReplayPosition } from "../../../api";
import { applyFilter, bestWorst, byStock, counts, groups, summary } from "./tradeStats";

let n = 0;
const pos = (o: Partial<ReplayPosition>): ReplayPosition => ({
  position_id: ++n, symbol_id: 1, ticker: "AAA", currency: "USD", open: false,
  bought_at: "2026-05-04T14:00:00Z", bought_date: "2026-05-04", sold_at: "2026-05-10T14:00:00Z", sold_date: "2026-05-10",
  group: "2026-05", held_days: 6, held_minutes: null, shares: "10", buy_price: "10.0000", sell_price: "11.0000",
  cost_cad: "100", result_cad: "10", result_pct: "10", exit: "SIGNAL", ...o,
});
const rows = [
  pos({ symbol_id: 1, ticker: "AAA", result_cad: "50", held_days: 4 }),
  pos({ symbol_id: 2, ticker: "BBB", result_cad: "-20", exit: "STOP", held_days: 8, group: "2026-06", bought_at: "2026-06-02T14:00:00Z" }),
  pos({ symbol_id: 2, ticker: "BBB", result_cad: "0", group: "2026-06", bought_at: "2026-06-03T14:00:00Z" }),
  pos({ symbol_id: 3, ticker: "CCC", open: true, sold_at: null, sold_date: null, sell_price: null, result_cad: "30", result_pct: "3", exit: "OPEN", group: "2026-06", bought_at: "2026-06-04T14:00:00Z" }),
  pos({ symbol_id: 4, ticker: "DDD", open: true, sold_at: null, sold_date: null, sell_price: null, result_cad: null, result_pct: null, exit: "OPEN" }),
];

describe("tradeStats", () => {
  it("filters by segment and stock", () => {
    expect(applyFilter(rows, { seg: "WIN", symbolIds: [] }).map((p) => p.ticker)).toEqual(["AAA"]);
    expect(applyFilter(rows, { seg: "LOSS", symbolIds: [] }).map((p) => p.ticker)).toEqual(["BBB", "BBB"]);
    expect(applyFilter(rows, { seg: "OPEN", symbolIds: [] })).toHaveLength(2);
    expect(applyFilter(rows, { seg: "ALL", symbolIds: [2] })).toHaveLength(2);
    expect(applyFilter(rows, { seg: "WIN", symbolIds: [2] })).toHaveLength(0);
  });
  it("counts add up", () => {
    const c = counts(rows);
    expect(c).toEqual({ all: 5, win: 1, loss: 2, open: 2 });
    expect(c.win + c.loss).toBe(summary(rows).closed);
  });
  it("summary averages hold and counts stops", () => {
    const s = summary(rows);
    expect(s).toMatchObject({ closed: 3, winners: 1, losers: 2, stopped: 1, open: 2 });
    expect(s.avgHoldDays).toBeCloseTo((4 + 8 + 6) / 3);
    expect(s.avgHoldMinutes).toBeNull();
    expect(summary([]).avgHoldDays).toBeNull();
  });
  it("groups sum to their rows", () => {
    const g = groups(rows);
    expect(g.map((x) => x.key)).toEqual(["2026-05", "2026-06"]);
    expect(g[0].resultCad).toBe(50);
    expect(g[1].resultCad).toBe(-20 + 0 + 30);
  });
  it("byStock sorted with open results included", () => {
    expect(byStock(rows).map((s) => [s.ticker, s.resultCad])).toEqual([["AAA", 50], ["CCC", 30], ["DDD", 0], ["BBB", -20]]);
  });
  it("bestWorst skips open", () => {
    const { best, worst } = bestWorst(rows);
    expect(best.map((p) => p.ticker)).toEqual(["AAA", "BBB", "BBB"]);
    expect(worst).toEqual([]); // three closed trades are all in best
    expect(best.concat(worst).some((p) => p.open)).toBe(false);
  });
  it("bestWorst never lists a trade twice", () => {
    const one = [pos({ result_cad: "50" })];
    expect(bestWorst(one)).toEqual({ best: one, worst: [] });
    const four = [10, 20, 30, 40].map((r) => pos({ result_cad: String(r) }));
    const { best, worst } = bestWorst(four);
    expect(best.map((p) => p.result_cad)).toEqual(["40", "30", "20"]);
    expect(worst.map((p) => p.result_cad)).toEqual(["10"]);
  });
  it("sums are rounded to cents", () => {
    const f = [pos({ result_cad: "0.1" }), pos({ result_cad: "0.2" })];
    expect(groups(f)[0].resultCad).toBe(0.3);
    expect(byStock(f)[0].resultCad).toBe(0.3);
  });
});
