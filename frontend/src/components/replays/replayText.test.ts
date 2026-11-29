import { loadRunPrefs, markKind, saveRunPrefs, stocksText, tradeText } from "./replayText";
import type { ReplayRow } from "../../api";

const row = (o: object) => ({ watchlists_all: false, watchlist_ids: [5, 6], scan_on: true, scan_markets: ["US"], scan_top_n: 10, broader: false, stock_count: null, ...o }) as ReplayRow;

describe("stocksText", () => {
  it("names the lists and the scan", () => {
    expect(stocksText(row({}), new Map([[5, "Tech"], [6, "Banks"]]))).toBe("Tech, Banks + scan (US, 10/day)");
  });
  it("says Broader list", () => {
    expect(stocksText(row({ broader: true, stock_count: 580 }))).toBe("Broader list · 580");
  });
});

describe("run prefs trades", () => {
  beforeEach(() => localStorage.clear());
  it("is off unless stored as true", () => {
    expect(loadRunPrefs().trades).toBe(false);
    localStorage.setItem("invstr.replayRun", JSON.stringify({ trades: "yes" }));
    expect(loadRunPrefs().trades).toBe(false);
    saveRunPrefs({ ...loadRunPrefs(), trades: true });
    expect(loadRunPrefs().trades).toBe(true);
  });
});

describe("tradeText", () => {
  const t = { id: 1, time: null, reason: "SIGNAL", pnl: null, date: "2026-11-24", ticker: "AMD", shares: "35", price: "142.18",
    currency: "USD" as const, result_pct: "2.0" };
  it("names each side and gives a cover its result", () => {
    expect(tradeText({ ...t, side: "SHORT", result_pct: null })).toBe("Short AMD 35 sh at US$142.18");
    expect(tradeText({ ...t, side: "COVER" })).toBe("Cover AMD 35 sh at US$142.18 · +2.0%");
    expect(tradeText({ ...t, side: "SELL" })).toBe("Sell AMD 35 sh at US$142.18 · +2.0%");
  });
  it("marks a buy or cover up, a sell or short down", () => {
    expect(["BUY", "SELL", "SHORT", "COVER"].map((s) => markKind(s as "BUY"))).toEqual(["up", "down", "down", "up"]);
  });
});
