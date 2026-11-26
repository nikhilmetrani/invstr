import { money, pct, pctPoints, day, dateTime, ago, qty, isQty, noticeWhen, signedPrice, cadCompact, usdCompact } from "./format";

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

describe("noticeWhen", () => {
  const now = new Date(2026, 10, 25, 12, 0);
  const at = (d: number, h: number, m: number) => new Date(2026, 10, d, h, m).toISOString();
  it("labels a time as Today, Yesterday or the date", () => {
    expect(noticeWhen({ at: at(25, 10, 30) }, now)).toBe("Today 10:30");
    expect(noticeWhen({ at: at(24, 17, 5) }, now)).toBe("Yesterday 17:05");
    expect(noticeWhen({ at: at(23, 17, 5) }, now)).toBe("Mon 23 Nov 17:05");
  });
  it("labels a day alone", () => {
    expect(noticeWhen({ day: "2026-11-25" }, now)).toBe("Today");
    expect(noticeWhen({ day: "2026-11-23" }, now)).toBe("Mon 23 Nov");
  });
  it("is null with neither", () => {
    expect(noticeWhen({ at: null, day: null }, now)).toBeNull();
    expect(noticeWhen({}, now)).toBeNull();
  });
});

test("signedPrice signs gains and losses and leaves zero neutral", () => {
  expect(signedPrice("12")).toBe("+$12.00");
  expect(signedPrice("-3.5")).toBe("-$3.50");
  expect(signedPrice("0.00")).toBe("$0.00");
  expect(signedPrice("-0")).toBe("$0.00");
});

describe("compact labels on a narrow axis", () => {
  it("stay distinct when the ticks are 200 apart", () => {
    const labels = [60200, 60400, 60600, 60800].map((v) => cadCompact(v, 200));
    expect(labels).toEqual(["C$60.2k", "C$60.4k", "C$60.6k", "C$60.8k"]);
    expect(new Set(labels).size).toBe(4);
    expect(usdCompact(60400, 200)).toBe("US$60.4k");
    expect(cadCompact(60000, 5000)).toBe("C$60k");
  });
});

describe("cadCompact", () => {
  it("shortens chart labels", () => {
    expect(cadCompact(66534)).toBe("C$67k");
    expect(cadCompact(1_234_000)).toBe("C$1.2M");
    expect(cadCompact(-3000)).toBe("-C$3k");
    expect(cadCompact(950)).toBe("C$950");
    expect(cadCompact(3500)).toBe("C$3.5k");
  });
});

describe("usdCompact", () => {
  it("compacts like cadCompact with a US$ prefix", () => {
    expect(usdCompact(12400)).toBe("US$12k");
    expect(usdCompact(-950)).toBe("-US$950");
    expect(usdCompact(1234000)).toBe("US$1.2M");
  });
});
