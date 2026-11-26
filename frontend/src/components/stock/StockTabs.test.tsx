import { render, screen } from "@testing-library/react";
import StockTabs from "./StockTabs";

const hints = { signal: null, held: false, stance: null, earnings_in_days: null, news_24h: null };

describe("StockTabs Market hint", () => {
  it("adds the analyst consensus when known", () => {
    render(<StockTabs hints={hints} value="market" onChange={() => {}} consensus="Strong buy" />);
    expect(screen.getByRole("tab", { name: /Market · strong buy/ })).toBeInTheDocument();
  });
  it("shows nothing extra without it", () => {
    render(<StockTabs hints={hints} value="market" onChange={() => {}} />);
    expect(screen.getByRole("tab", { name: "Market" })).toBeInTheDocument();
  });
});
