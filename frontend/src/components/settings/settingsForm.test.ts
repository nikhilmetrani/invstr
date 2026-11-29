import { describe, expect, it } from "vitest";
import type { AccountSettings } from "../../api";
import { DEFAULT_LIMITS, type DayLimits } from "../DayLimitsFields";
import {
  changedSections, dayExample, fieldErrors, firstErrorSection, navValue, sectionsFor, shortExample, sizingExample,
  SECTION_TITLES, type Form,
} from "./settingsForm";

const base: Form = {
  name: "Main", platform: "Wealthsimple", risk_pct: "1.5", concentration_pct: "10", stop_pct: "8",
  commission_per_trade: "1", fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [1, 2], auto_trade: false,
  watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 20,
  short_enabled: false, short_margin_pct: "50", borrow_fee_pct: "3", short_stop_pct: "10", max_short_pct: null,
} satisfies AccountSettings;
const withF = (p: Partial<Form>): Form => ({ ...base, ...p });

describe("sections", () => {
  it("lists sections in spec order per kind", () => {
    expect(sectionsFor("INVESTING")).toEqual(["general", "stocks", "strategies", "sizing", "fees", "shorting", "cash", "delete"]);
    expect(sectionsFor("DAY")).toEqual(["general", "stocks", "strategies", "limits", "fees", "shorting", "cash", "delete"]);
    expect(SECTION_TITLES.limits).toBe("Day limits");
    expect(SECTION_TITLES.delete).toBe("Delete account");
  });
});

describe("examples", () => {
  it("sizing, per-stock cap", () => {
    expect(sizingExample(52418, base)).toBe(
      "With this account's C$52,418: at most C$786 lost per trade and C$5,242 in one stock. A C$100 stock with an 8% stop buys 52 shares, limited by the per-stock cap.");
  });
  it("sizing, risk limited", () => {
    expect(sizingExample(52418, withF({ risk_pct: "0.5", concentration_pct: "50" }))).toMatch(
      /^With this account's C\$52,418: at most C\$262 lost per trade and C\$26,209 in one stock\. A C\$100 stock with an 8% stop buys 32 shares, limited by risk\.$/);
  });
  it("short example", () => {
    const inv = shortExample(base, false);
    expect(inv).toBe("Shorting C$10,000 of a stock locks C$15,000 (C$5,000 of it your own cash) and costs about C$0.82 a night to borrow. If its loss reaches C$5,000, the daily run buys it back at the next open.");
    expect(shortExample(base, true)).toBe("Shorting C$10,000 of a stock locks C$15,000 (C$5,000 of it your own cash) and costs about C$0.82 a night to borrow. If its loss reaches C$5,000, it is bought back at the next minute's open.");
  });
  it("day example", () => {
    const l: DayLimits = { ...DEFAULT_LIMITS, lossKind: "CAD", lossValue: "500", trades: "10", open: "3", sizePct: "25" };
    expect(dayExample(24880, l)).toBe("With C$24,880: at most C$6,220 per position and 3 at once. The day stops opening trades after a C$500 loss or 10 trades.");
    expect(dayExample(24880, { ...l, lossKind: "PCT", lossValue: "2" })).toContain("after a 2% loss or 10 trades.");
  });
});

describe("fieldErrors", () => {
  it("is empty for valid input", () => {
    expect(fieldErrors(base)).toEqual({});
    expect(fieldErrors(withF({ short_enabled: true, max_short_pct: "20" }))).toEqual({});
  });
  it("name and percent fields", () => {
    const e = fieldErrors(withF({ name: " ", risk_pct: "0", concentration_pct: "101", stop_pct: "" }));
    expect(e.name).toBe("Name is required");
    expect(e.risk_pct).toBe("Risk % must be between 0 and 100");
    expect(e.concentration_pct).toBe("Concentration % must be between 0 and 100");
    expect(e.stop_pct).toBe("Stop % must be between 0 and 100");
  });
  it("fees", () => {
    expect(fieldErrors(withF({ commission_per_trade: "" })).commission_per_trade).toBe("Commission must be 0 or more");
    expect(fieldErrors(withF({ commission_per_trade: "-1" })).commission_per_trade).toBe("Commission must be 0 or more");
    expect(fieldErrors(withF({ fx_fee_value: "" })).fx_fee_value).toBe("FX fee must be 0 or more");
    expect(fieldErrors(withF({ fx_fee_value: "101" })).fx_fee_value).toBe("FX fee percent must be between 0 and 100");
    expect(fieldErrors(withF({ fx_fee_kind: "FIXED", fx_fee_value: "101" }))).toEqual({});
  });
  it("shorting only when enabled, all errors", () => {
    const bad = { short_margin_pct: "", borrow_fee_pct: "-1", short_stop_pct: "0", max_short_pct: "101" };
    expect(fieldErrors(withF(bad))).toEqual({});
    expect(fieldErrors(withF({ ...bad, short_enabled: true }))).toEqual({
      short_margin_pct: "Extra margin must be 0 or more", borrow_fee_pct: "Borrow fee must be 0 or more",
      short_stop_pct: "Short stop % must be between 0 and 100",
      max_short_pct: "Max in shorts must be between 0 and 100 (empty for no cap)",
    });
  });
  it("scan", () => {
    expect(fieldErrors(withF({ scan_on: true, scan_markets: [] })).scan_markets).toBe("Pick at least one market for the morning scan");
    expect(fieldErrors(withF({ scan_markets: [] })).scan_markets).toBeUndefined();
    expect(fieldErrors(withF({ scan_top_n: 0 })).scan_top_n).toBe("Scan picks a day must be from 1 to 50");
    expect(fieldErrors(withF({ scan_top_n: 51 })).scan_top_n).toBe("Scan picks a day must be from 1 to 50");
  });
  it("firstErrorSection follows section order", () => {
    expect(firstErrorSection({}, "INVESTING")).toBeNull();
    expect(firstErrorSection({ commission_per_trade: "x", risk_pct: "y" }, "INVESTING")).toBe("sizing");
    expect(firstErrorSection({ commission_per_trade: "x", name: "y" }, "DAY")).toBe("general");
    expect(firstErrorSection({ scan_top_n: "x" }, "DAY")).toBe("stocks");
  });
});

describe("changedSections", () => {
  it("is empty when equal, ignoring id order", () => {
    expect(changedSections(base, withF({ strategy_ids: [2, 1], watchlist_ids: [] }), null, null)).toEqual([]);
    expect(changedSections(withF({ watchlist_ids: [1, 2], scan_markets: ["US", "CA"] }), withF({ watchlist_ids: [2, 1], scan_markets: ["CA", "US"] }), null, null)).toEqual([]);
  });
  it("reports sections in order", () => {
    const f = withF({ name: "X", scan_top_n: 5, auto_trade: true, stop_pct: "9", fx_fee_value: "2", short_enabled: true });
    expect(changedSections(base, f, null, null)).toEqual(["general", "stocks", "strategies", "sizing", "fees", "shorting"]);
    expect(changedSections(base, withF({ strategy_ids: [1] }), null, null)).toEqual(["strategies"]);
  });
  it("limits only for day forms", () => {
    expect(changedSections(base, base, null, null)).toEqual([]);
    expect(changedSections(base, base, DEFAULT_LIMITS, DEFAULT_LIMITS)).toEqual([]);
    expect(changedSections(base, base, DEFAULT_LIMITS, { ...DEFAULT_LIMITS, trades: "11" })).toEqual(["limits"]);
  });
});

describe("navValue", () => {
  const ctx = { listedStrategies: 2, cadCash: "1234.56" };
  it("each section", () => {
    expect(navValue("general", base, ctx)).toBe("Wealthsimple");
    expect(navValue("general", withF({ platform: "" }), ctx)).toBe("");
    expect(navValue("stocks", base, ctx)).toBe("All lists · no scan");
    expect(navValue("stocks", withF({ watchlists_all: false, watchlist_ids: [1, 2, 3] }), ctx)).toBe("3 lists · no scan");
    expect(navValue("stocks", withF({ watchlists_all: false, scan_on: true, scan_markets: ["US", "CA"] }), ctx)).toBe("No lists · scan US, CA 20");
    expect(navValue("stocks", withF({ scan_on: true, scan_markets: ["CA"], scan_top_n: 10 }), ctx)).toBe("All lists · scan CA 10");
    expect(navValue("strategies", base, ctx)).toBe("2");
    expect(navValue("strategies", withF({ auto_trade: true }), ctx)).toBe("2 · auto");
    expect(navValue("sizing", base, ctx)).toBe("1.5% · 10% · 8%");
    expect(navValue("fees", base, ctx)).toBe("C$1 · 1.5%");
    expect(navValue("fees", withF({ fx_fee_kind: "FIXED", fx_fee_value: "5" }), ctx)).toBe("C$1 · C$5");
    expect(navValue("shorting", base, ctx)).toBe("Off");
    expect(navValue("shorting", withF({ short_enabled: true }), ctx)).toBe("On · 50%");
    expect(navValue("cash", base, ctx)).toBe("C$1,235");
    expect(navValue("cash", base, { listedStrategies: 0 })).toBe("");
    expect(navValue("delete", base, ctx)).toBe("");
  });
  it("limits", () => {
    expect(navValue("limits", base, { ...ctx, limits: DEFAULT_LIMITS })).toBe("−2% · 10");
    expect(navValue("limits", base, { ...ctx, limits: { ...DEFAULT_LIMITS, lossKind: "CAD", lossValue: "500" } })).toBe("−C$500 · 10");
    expect(navValue("limits", base, ctx)).toBe("");
  });
});
