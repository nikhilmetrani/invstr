import { stockPath, stockSlug } from "./stockPath";

it("builds Yahoo-style slugs", () => {
  expect(stockPath({ ticker: "NVDA", currency: "USD" })).toBe("/stocks/NVDA");
  expect(stockPath({ ticker: "BRK B", currency: "USD" })).toBe("/stocks/BRK-B");
  expect(stockPath({ ticker: "SHOP", currency: "CAD", exchange: "TSE" })).toBe("/stocks/SHOP.TO");
  expect(stockPath({ ticker: "CTC.A", currency: "CAD" })).toBe("/stocks/CTC-A.TO");
  expect(stockSlug({ ticker: "ABC", currency: "CAD", exchange: "VENTURE" })).toBe("ABC.V");
  expect(stockPath("SHOP.TO")).toBe("/stocks/SHOP.TO");
  expect(stockSlug({ ticker: "x", currency: "USD", slug: "Y-Z" })).toBe("Y-Z");
});
