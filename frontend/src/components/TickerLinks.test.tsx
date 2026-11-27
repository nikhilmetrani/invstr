import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import type { DayPosition, PositionView, SignalRow } from "../api";
import DayPositions from "./day/DayPositions";
import HoldingsList from "./HoldingsList";
import SignalList from "./SignalList";

const view = (ui: React.ReactElement) => render(
  <QueryClientProvider client={new QueryClient()}><MemoryRouter>{ui}</MemoryRouter></QueryClientProvider>);

it("signals link their ticker to the stock page", () => {
  const s = { id: 1, symbol_id: 7, ticker: "NVDA", side: "BUY", fundable: true, close: "100", currency: "USD" } as unknown as SignalRow;
  view(<SignalList signals={[s]} selectedId={null} busy={false} onOpen={() => {}} onSkip={() => {}} />);
  expect(screen.getByRole("link", { name: "NVDA" })).toHaveAttribute("href", "/stocks/NVDA");
  expect(document.querySelector("button a")).toBeNull();
});

it("holdings link the ticker beside the open button, never inside it", () => {
  const p = { id: 1, source: "APP", strategy_id: null, strategy_name: null, symbol_id: 7, ticker: "NVDA", currency: "USD", exchange: "NASDAQ",
    shares: "1", avg_cost: "10", stop_price: null, opened_on: "2026-11-20", last_price: "10", market_value: "10", unrealized_pnl: "0" } as unknown as PositionView;
  view(<HoldingsList positions={[p]} selectedId={null} onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);
  expect(screen.getByRole("link", { name: "View NVDA" })).toHaveAttribute("href", "/stocks/NVDA");
  expect(screen.getByRole("button", { name: /^NVDA/ })).toBeInTheDocument();
  expect(document.querySelector("button a")).toBeNull();
});

it("day positions and trades link their tickers", () => {
  const pos = { id: 1, symbol_id: 7, ticker: "NVDA", currency: "USD", strategy_id: null, strategy: null, shares: "1", entry: "10", last: "11",
    stop: null, target: null, pnl: "1", opened_at: null } as DayPosition;
  view(<DayPositions rows={[pos]} accountId={1} />);
  expect(screen.getByRole("link", { name: "NVDA" })).toHaveAttribute("href", "/stocks/NVDA");
});
