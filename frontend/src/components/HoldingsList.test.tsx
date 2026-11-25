import { render } from "@testing-library/react";
import type { PositionView } from "../api";
import HoldingsList from "./HoldingsList";

const pos = (id: number, symbol_id: number, ticker: string): PositionView => ({
  id, source: "APP", strategy_id: null, strategy_name: null, symbol_id, ticker, currency: "CAD", exchange: "TSX",
  shares: "1", avg_cost: "10", stop_price: null, opened_on: "2026-11-20", last_price: "10",
  market_value: "10", unrealized_pnl: "0",
} as PositionView);

it("puts id holding-<symbol_id> only on the first row of a stock", () => {
  const { container } = render(
    <HoldingsList positions={[pos(1, 7, "SHOP"), pos(2, 8, "RY"), pos(3, 7, "SHOP")]} selectedId={null}
      onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);
  expect(container.querySelectorAll("#holding-7")).toHaveLength(1);
  expect(container.querySelectorAll("#holding-8")).toHaveLength(1);
  expect(container.querySelectorAll('[id^="holding-"]')).toHaveLength(2);
  expect(container.querySelectorAll(".hrow")[0]).toHaveAttribute("id", "holding-7");
});
