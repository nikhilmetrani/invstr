import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReplayRow } from "../../api";
import RunSidePanel from "./RunSidePanel";

const ind = { kind: "indicator", indicator: "rsi", params: { period: 14 } };
const num = (value: number) => ({ kind: "number", value, params: {} });
const rules = { buy_all: [{ left: ind, op: "below", right: num(30) }], sell_any: [{ left: ind, op: "above", right: num(70) }], stop_pct: 10 };
const replay = {
  id: 1, kind: "INVESTING", stocks: "BROADER", watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, broader: true, stock_count: 521, cash_cad: "25000", cash_usd: "25000", return_pct: "12.4",
  largest_drop_pct: "-4.0", win_rate: "60", avg_win_pct: "5", avg_loss_pct: "-2", closed_trades: 5, end_value_cad: "56200",
  trades_per_month: "2.5", started_at: "2026-11-24T10:00:00", finished_at: "2026-11-24T10:04:00", rules,
  settings: { risk_pct: "1", concentration_pct: "20", stop_pct: "10", commission_per_trade: "1", fx_fee_kind: "PCT", fx_fee_value: "1.5" },
} as unknown as ReplayRow;

const show = (open: boolean, onToggle = vi.fn(), hasResult = true) => {
  render(<QueryClientProvider client={new QueryClient()}><RunSidePanel replay={replay} hasResult={hasResult} open={open} onToggle={onToggle} /></QueryClientProvider>);
  return onToggle;
};

describe("RunSidePanel", () => {
  it("open panel lists measures, settings and rules", async () => {
    const onToggle = show(true);
    for (const h of ["Measures", "Settings", "Rules"]) expect(screen.getByRole("heading", { name: h })).toBeInTheDocument();
    for (const t of ["Largest drop", "Win rate", "Average win", "Average loss", "Closed trades", "Trades a month", "End value",
      "Starting cash", "Risk per trade", "Stop", "Commission", "FX fee", "Took"]) expect(screen.getByText(t, { selector: "dt" })).toBeInTheDocument();
    expect(screen.queryByText("Return", { selector: "dt" })).not.toBeInTheDocument();
    expect(screen.getByText("$25,000 CAD")).toBeInTheDocument();
    expect(screen.getByText("$25,000 USD")).toBeInTheDocument();
    expect(screen.getByText(/^Buy when/)).toBeInTheDocument();
    expect(screen.getByText(/^Sell when/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide measures and settings" }));
    expect(onToggle).toHaveBeenCalled();
  });

  it("no measures until the replay has a result; settings still show", () => {
    show(true, vi.fn(), false);
    expect(screen.queryByRole("heading", { name: "Measures" })).not.toBeInTheDocument();
    expect(screen.queryByText("Win rate", { selector: "dt" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
    expect(screen.getByText("Risk per trade", { selector: "dt" })).toBeInTheDocument();
  });

  it("fold shows the rail and the button to reopen", async () => {
    const onToggle = show(false);
    expect(screen.getByText("Measures and settings")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Measures" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show measures and settings" }));
    expect(onToggle).toHaveBeenCalled();
  });
});
