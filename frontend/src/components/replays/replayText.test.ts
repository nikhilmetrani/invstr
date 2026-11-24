import { stocksText } from "./replayText";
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
