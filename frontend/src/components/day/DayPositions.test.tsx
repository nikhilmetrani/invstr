import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import DayPositions from "./DayPositions";
import type { DayPosition } from "../../api";

const short: DayPosition = {
  id: 21, symbol_id: 1, ticker: "AMD", currency: "USD", strategy_id: null, strategy: null, shares: "35",
  entry: "142.18", last: "141.34", stop: "143.60", target: "139.34", pnl: "29.40", opened_at: null, direction: "SHORT",
};
const long: DayPosition = {
  id: 22, symbol_id: 2, ticker: "TSLA", currency: "USD", strategy_id: null, strategy: null, shares: "12",
  entry: "251.02", last: "249.47", stop: "248.50", target: "256.06", pnl: "-18.60", opened_at: null, direction: "LONG",
};

function setup(rows: DayPosition[]) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => { calls.push(url); return new Response(JSON.stringify({ id: 1 }), { status: 201 }); }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><DayPositions rows={rows} accountId={7} /></MemoryRouter></QueryClientProvider>);
  return calls;
}
const leftOf = (el: HTMLElement) => parseFloat(el.style.left);

describe("DayPositions", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("short bar puts target left", () => {
    setup([short]);
    const target = screen.getByText("target $139.34");
    const stop = screen.getByText("stop $143.60");
    expect(leftOf(target)).toBeLessThan(leftOf(stop));
  });

  it("a long bar keeps the stop on the left", () => {
    setup([long]);
    expect(leftOf(screen.getByText("stop $248.50"))).toBeLessThan(leftOf(screen.getByText("target $256.06")));
  });

  it("the bar column reads Stop and target for either direction", () => {
    setup([short]);
    expect(screen.getByRole("columnheader", { name: "Stop and target" })).toBeInTheDocument();
  });

  it("a short has a Short tag and Cover now", async () => {
    const calls = setup([short, long]);
    expect(screen.getByText("Short")).toHaveClass("tag-down");
    expect(screen.getByText("Long")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sell now TSLA" })).toHaveTextContent("Sell now");
    await userEvent.click(screen.getByRole("button", { name: "Cover now AMD" }));
    await waitFor(() => expect(calls).toContain("/api/day/accounts/7/positions/21/sell"));
  });
});
