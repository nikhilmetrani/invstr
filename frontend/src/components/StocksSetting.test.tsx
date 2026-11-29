/// <reference types="vite/client" />
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import StocksSetting, { pickedToday, type StocksValue } from "./StocksSetting";
import type { ScanRow, Watchlist } from "../api";
import css from "../styles.css?raw";

const sym = (id: number, ticker: string) => ({ id, ticker, currency: "USD" as const, exchange: "SMART", con_id: null, name: ticker });
const lists: Watchlist[] = [
  { id: 1, name: "Tech", items: [sym(10, "AAPL"), sym(11, "MSFT")] },
  { id: 2, name: "Banks", items: [sym(11, "MSFT"), sym(12, "RY")] },
];
const base: StocksValue = { watchlists_all: false, watchlist_ids: [1, 2], scan_on: true, scan_markets: ["US", "CA"], scan_top_n: 10 };

function Harness({ start }: { start: StocksValue }) {
  const [v, setV] = useState(start);
  return <StocksSetting kind="account" lists={lists} value={v} onChange={setV} />;
}

describe("StocksSetting", () => {
  it("the cards fit their container (auto-fit), not the viewport, so they stack on the account settings page", () => {
    const rule = css.match(/\.stocks-cards \{[^}]*\}/)?.[0] ?? "";
    expect(rule).toContain("repeat(auto-fit, minmax(220px, 1fr))");
    expect(css).not.toMatch(/@media[^{]*\{[^}]*\.stocks-cards/);
  });

  it("a replay counts scan picks only in the markets its strategy trades", () => {
    const { rerender } = render(<StocksSetting kind="replay" lists={lists} value={base} onChange={() => {}} traded={["US"]} />);
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent("+ up to 10 scan picks a day");
    rerender(<StocksSetting kind="replay" lists={lists} value={{ ...base, watchlist_ids: [], scan_markets: ["CA"] }}
      onChange={() => {}} traded={["US"]} />);
    expect(screen.getByText("The replay has no stocks to buy.")).toBeInTheDocument();
  });

  it("summarises with stocks counted once across lists", () => {
    render(<Harness start={base} />);
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent(
      "This account can buy from 3 watchlist stocks + up to 20 scan picks a day");
    expect(screen.getByText("Its strategies look for buys only in these stocks. Holdings are always sold by the rules, whatever is ticked here."))
      .toBeInTheDocument();
  });

  it("turning the scan off hides the markets and picks fields and the scan part of the summary", async () => {
    render(<Harness start={base} />);
    expect(screen.getByLabelText("Picks a day per market")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Scan markets" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Use the morning scan" }));
    expect(screen.queryByLabelText("Picks a day per market")).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Scan markets" })).not.toBeInTheDocument();
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent(/^This account can buy from 3 watchlist stocks$/);
  });

  it("the replay wording and the broader card", () => {
    render(<StocksSetting kind="replay" showBroader lists={lists} value={{ ...base, broader: true }} onChange={() => {}} />);
    expect(screen.getByText("Stocks to replay")).toBeInTheDocument();
    expect(screen.getByText("Broader list")).toBeInTheDocument();
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent("The replay can buy from");
  });

  it("warns when there is nothing to buy", () => {
    render(<StocksSetting kind="account" lists={lists} onChange={() => {}}
      value={{ ...base, watchlist_ids: [99], scan_on: false }} />);
    expect(screen.getByRole("status")).toHaveTextContent("This account has no stocks to buy");
    expect(screen.queryByTestId("stocks-summary")).not.toBeInTheDocument();
  });

  it("picks today's scan picks by rank per market within the top N", () => {
    const rows = [
      { market: "US", rank: 2, ticker: "B" }, { market: "US", rank: 1, ticker: "A" }, { market: "CA", rank: 1, ticker: "C" },
      { market: "CA", rank: 2, ticker: "D" },
    ] as ScanRow[];
    expect(pickedToday({ ...base, scan_markets: ["US", "CA"], scan_top_n: 1 }, rows)).toEqual(["A", "C"]);
    expect(pickedToday({ ...base, scan_markets: ["CA"], scan_top_n: 5 }, rows)).toEqual(["C", "D"]);
    expect(pickedToday({ ...base, scan_on: false }, rows)).toEqual([]);
  });
});
