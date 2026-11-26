import { setupLine } from "./accountSetup";
import type { AccountSetup } from "./api";

const base: AccountSetup = { strategy_count: 2, watchlists_all: true, watchlist_count: 0, watchlist_ids: [], scan_on: false,
  scan_markets: [], scan_top_n: 10, auto_trade: false, day: null };

describe("setupLine", () => {
  it("all watchlists, scan off, auto trading off", () => {
    expect(setupLine(base, [])).toEqual(["2 strategies", "all watchlists", "scan off", "auto trading off"]);
  });
  it("named lists plus the scan, auto trading on", () => {
    expect(setupLine({ ...base, strategy_count: 4, watchlists_all: false, watchlist_count: 1, watchlist_ids: [1], scan_on: true,
      scan_markets: ["US", "CA"], scan_top_n: 20, auto_trade: true }, ["Main"]))
      .toEqual(["4 strategies", "Main + scan US, CA top 20", "auto trading on"]);
  });
  it("counts lists without names in the singular and plural", () => {
    const one = { ...base, watchlists_all: false, watchlist_count: 1 };
    expect(setupLine(one, [])[1]).toBe("1 watchlist");
    expect(setupLine({ ...one, watchlist_count: 3 }, [])[1]).toBe("3 watchlists");
  });
  it("a day account with only the scan", () => {
    expect(setupLine({ ...base, strategy_count: 1, watchlists_all: false, scan_on: true, scan_markets: ["US"], scan_top_n: 10,
      day: { max_open_positions: 5, max_trades_per_day: 10 } }, []))
      .toEqual(["1 strategy", "scan US top 10", "max 5 open, 10 trades a day"]);
  });
  it("no stocks at all", () => {
    expect(setupLine({ ...base, watchlists_all: false }, [])).toEqual(["2 strategies", "scan off", "auto trading off"]);
  });
});
