import { money, pct, pctPoints, day, dateTime, ago, qty, isQty } from "./format";

test("money formats CAD", () => {
  expect(money("10110.4", "CAD")).toBe("$10,110 CAD");
});
test("money formats USD and negatives", () => {
  expect(money("-980.00", "USD")).toBe("-$980 USD");
});
test("pct signs", () => {
  expect(pct("0.043")).toBe("+4.3%");
  expect(pct("-0.1")).toBe("-10.0%");
});
test("pctPoints takes percent units", () => {
  expect(pctPoints("4.30")).toBe("+4.3%");
});

describe("dates", () => {
  const now = new Date(2026, 10, 22, 12, 30);
  it("day names the weekday and drops this year", () => {
    expect(day("2026-11-20", now)).toBe("Fri 20 Nov");
    expect(day("2025-12-31", now)).toBe("Wed 31 Dec 2025");
  });
  it("dateTime shows local time", () => {
    const t = new Date(2026, 10, 22, 12, 14).toISOString();
    expect(dateTime(t, now)).toBe("Sun 22 Nov, 12:14");
    expect(dateTime("nonsense", now)).toBe("nonsense");
  });
  it("ago counts minutes then hours", () => {
    expect(ago(new Date(2026, 10, 22, 12, 28).toISOString(), now)).toBe("2 min ago");
    expect(ago(new Date(2026, 10, 22, 9, 30).toISOString(), now)).toBe("3 h ago");
  });
});

describe("share counts", () => {
  it("qty trims trailing zeros", () => {
    expect([qty("10.5000"), qty("12.0000"), qty("3"), qty("0.0001"), qty(7)]).toEqual(["10.5", "12", "3", "0.0001", "7"]);
  });
  it("isQty allows up to 4 decimal places above 0", () => {
    expect(["2.5", "0.0001", "10", ".5", "3."].every(isQty)).toBe(true);
    expect(["0", "1.23456", "-1", "abc", ""].some(isQty)).toBe(false);
  });
});
