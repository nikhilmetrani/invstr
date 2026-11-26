import { render } from "@testing-library/react";
import type { PositionView } from "../api";
import HoldingsList from "./HoldingsList";
import { MemoryRouter } from "react-router-dom";

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

const pos = (id: number, symbol_id: number, ticker: string): PositionView => ({
  id, source: "APP", strategy_id: null, strategy_name: null, symbol_id, ticker, currency: "CAD", exchange: "TSX",
  shares: "1", avg_cost: "10", stop_price: null, opened_on: "2026-11-20", last_price: "10",
  market_value: "10", unrealized_pnl: "0",
} as PositionView);

it("puts id holding-<symbol_id> only on the first row of a stock", () => {
  const { container } = renderR(
    <HoldingsList positions={[pos(1, 7, "SHOP"), pos(2, 8, "RY"), pos(3, 7, "SHOP")]} selectedId={null}
      onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);
  expect(container.querySelectorAll("#holding-7")).toHaveLength(1);
  expect(container.querySelectorAll("#holding-8")).toHaveLength(1);
  expect(container.querySelectorAll('[id^="holding-"]')).toHaveLength(2);
  expect(container.querySelectorAll(".row")[0]).toHaveAttribute("id", "holding-7");
});

it("nests no focusable element inside the open button, and keeps Claude's reason as text", () => {
  const { container } = renderR(
    <HoldingsList positions={[{ ...pos(1, 7, "SHOP"), created_by: "claude", reason: "Dip" } as PositionView]} selectedId={null}
      onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);
  expect(container.querySelector("button [tabindex]")).toBeNull();
  expect(container.querySelector(".row-main")).toHaveTextContent("by Claude (Dip)");
});

describe("sell check", () => {
  const withCheck = (sell_check: PositionView["sell_check"]) => ({ ...pos(1, 7, "NVDA"), sell_check });
  const show = (sell_check: PositionView["sell_check"]) => renderR(
    <HoldingsList positions={[withCheck(sell_check)]} selectedId={null}
      onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);

  it("shows the rule and the value now", () => {
    const { container } = show([{ kind: "rule", strategy: "RSI 30/70",
      conditions: [{ text: "RSI 14 is above 70", value: "39.5", triggered: false }] }]);
    expect(container).toHaveTextContent("Sells when RSI 14 is above 70 · now 39.5");
  });
  it("prefixes the strategy name when several check it, and joins conditions with or", () => {
    const { container } = show([
      { kind: "rule", strategy: "RSI 30/70", conditions: [
        { text: "RSI 14 is above 70", value: "39.5", triggered: false },
        { text: "Close crosses below SMA 50", value: "101.2", triggered: false }] },
      { kind: "rule", strategy: "Breakout", conditions: [{ text: "Close is below Lowest low 20", value: "9", triggered: false }] }]);
    expect(container).toHaveTextContent("RSI 30/70: sells when RSI 14 is above 70 · now 39.5 or Close crosses below SMA 50 · now 101.2");
    expect(container).toHaveTextContent("Breakout: sells when Close is below Lowest low 20 · now 9");
  });
  it("says why it cannot check", () => {
    const { container } = show([{ kind: "no_data" }]);
    expect(container).toHaveTextContent("Can't check NVDA yet: not enough price history");
  });
  it("says no strategy sells it", () => {
    const { container } = show([{ kind: "none" }]);
    expect(container).toHaveTextContent("No strategy sells it");
  });
  it("says a sell order is pending", () => {
    const { container } = show([{ kind: "pending" }]);
    expect(container).toHaveTextContent("Sell order pending");
  });
});
