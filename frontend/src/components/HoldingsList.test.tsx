import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

describe("shorts", () => {
  const short = { ...pos(2, 8, "SHOP.TO"), direction: "SHORT", shares: "40", avg_cost: "152.30", stop_price: "167.53",
    last_price: "141.10", market_value: "-5644.00", unrealized_pnl: "448.00", collateral: "9138.00" } as PositionView;
  const long = { ...pos(1, 7, "NVDA"), direction: "LONG", stop_price: "9.00" } as PositionView;

  it("short holding shows tag, owed value and Cover action", async () => {
    const onCover = vi.fn();
    const onSell = vi.fn();
    const { container } = renderR(
      <HoldingsList positions={[long, short]} selectedId={null}
        onSell={onSell} onCover={onCover} onPlan={() => {}} onSaveStop={async () => {}} />);
    const [longRow, shortRow] = Array.from(container.querySelectorAll(".row")) as HTMLElement[];
    expect(within(shortRow).getByText("Short")).toHaveClass("tag");
    expect(within(longRow).getByText("Long")).toHaveClass("tag");
    expect(shortRow).toHaveTextContent("stop $167.53 ↑");
    expect(longRow).toHaveTextContent("stop $9.00 ↓");
    expect(shortRow.querySelector(".row-num")).toHaveTextContent("-$5,644.00to buy back+$448.00 · +7.4%");
    await userEvent.click(within(shortRow).getByRole("button", { name: "Menu for SHOP.TO" }));
    expect(screen.queryByRole("menuitem", { name: "Sell" })).toBeNull();
    expect(screen.getByRole("menuitem", { name: "Edit stop" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("menuitem", { name: "Cover" }));
    expect(onCover).toHaveBeenCalledWith(short);
    expect(onSell).not.toHaveBeenCalled();
  });

  it("shows no Long tag when nothing is short", () => {
    renderR(<HoldingsList positions={[long]} selectedId={null}
      onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);
    expect(screen.queryByText("Long")).toBeNull();
  });

  it("names the cover rules Covers when", () => {
    const { container } = renderR(<HoldingsList selectedId={null} onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}}
      positions={[{ ...short, sell_check: [{ kind: "rule", strategy: "Breakdown",
        conditions: [{ text: "Close is above SMA 20", value: "139.2", triggered: false }] }] }]} />);
    expect(container).toHaveTextContent("Covers when Close is above SMA 20 · now 139.2");
  });
});
