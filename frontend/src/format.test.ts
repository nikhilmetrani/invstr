import { money, pct, pctPoints } from "./format";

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
