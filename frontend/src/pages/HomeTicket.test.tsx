import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import Home from "./Home";
import type { Dashboard, PositionView, SignalRow } from "../api";

vi.mock("../components/ValueChart", () => ({ default: () => <div data-testid="chart" /> }));

const sig: SignalRow = {
  id: 11, run_date: "2026-11-20", strategy_id: 1, strategy_name: "RSI", symbol_id: 7, ticker: "NVDA",
  currency: "USD", exchange: "NASDAQ", indicator_label: "RSI", side: "BUY", close: "142.10", indicator_value: 27.4, rank_score: 1, late: false,
  status: "NEW", position_id: null, fundable: true, cost_cad: "7000", sizing: null,
  suggested_shares: "40.0000", max_shares: "52.0000", stop_price: "127.89", run_days_ago: 0, unfundable_reason: null,
};
const pos: PositionView = {
  id: 5, source: "APP", strategy_id: 1, strategy_name: "RSI", symbol_id: 9, ticker: "SHOP", currency: "CAD", exchange: "TSX",
  shares: "30", avg_cost: "190.00", stop_price: "171.00", opened_on: "2026-10-01", last_price: "194.00",
  market_value: "5820.00", unrealized_pnl: "120.00", direction: "LONG", collateral: "0.00", borrow_fees_paid: "0.00",
};
const dash = {
  account: { total_cad: "104320.18", cad_cash: "61880.00", usd_cash: "5.00", buying_power: { CAD: "1", USD: "1" },
    fx_fees_cad: "412.90", change_pct: "4.32", today_change_cad: "312.40", since_start_cad: "4000.00", usd_cad: "1.37", stale_fx: false, auto_trade: false },
  gateway: null, ibkr_enabled: false, last_run: null,
  buy_signals: [sig], sell_signals: [], positions: [pos], pending_orders: [], recent_closed: [],
  plan_attention: [], plan_symbol_ids: [],
} as unknown as Dashboard;
const preview = {
  price_basis: "142.1000", suggested_shares: "40.0000", max_shares: "52.0000", stop_price: "127.89", default_stop_pct: "10.00",
  est_cost: "5684.00", currency: "USD", convert_cad: "7831.30", fx_fee_cad: "115.73",
  total_cad: "7947.03", buying_power_after_cad: "2000.00", warnings: [], holdings: [],
};

function setup() {
  const calls: { url: string; method?: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method });
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
    if (url.includes("/scan")) return ok({ date: "2026-11-25", state: "OFF", scanned_at: null, sources: [], markets: [], top_n: 10, failed: [], picks: [], buy_signals: 0 });
    if (url.endsWith("/dashboard")) return ok(dash);
    if (url.endsWith("/api/accounts")) return ok([{ id: 1, name: "TFSA", platform: "", kind: "INVESTING" }]);
    if (url.endsWith("/settings")) return ok({ stop_pct: "10.00" });
    if (url.endsWith("/orders/preview")) return ok(preview);
    if (url.includes("/history") || url.endsWith("/plans")) return ok([]);
    return ok({ id: 1 });
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/a/1"]}>
        <Routes><Route path="/a/:accountId" element={<Home />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

describe("Home order ticket drawer", () => {
  beforeEach(() => localStorage.clear());

  it("opens a dialog titled Buy NVDA, outside the page columns", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Buy NVDA" }));
    const dlg = await screen.findByRole("dialog", { name: "Buy NVDA" });
    expect(dlg).toHaveClass("drawer");
    expect(document.querySelector(".ticket-col")).toBeNull();
    expect(document.querySelector(".shell")).toHaveClass("no-aside");
  });

  it("a holding opens Sell SHOP", async () => {
    setup();
    await userEvent.click(await screen.findByRole("tab", { name: /^Open/ }));
    await userEvent.click(await screen.findByRole("button", { name: /^SHOP/ }));
    expect(await screen.findByRole("dialog", { name: "Sell SHOP" })).toBeInTheDocument();
  });

  it("Escape closes it", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Buy NVDA" }));
    await screen.findByRole("dialog", { name: "Buy NVDA" });
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Buy NVDA" })).not.toBeInTheDocument();
  });

  it("the x closes it", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Buy NVDA" }));
    const dlg = await screen.findByRole("dialog", { name: "Buy NVDA" });
    await userEvent.click(within(dlg).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Buy NVDA" })).not.toBeInTheDocument();
  });

  it("placing the order closes it and refreshes the dashboard", async () => {
    const calls = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Buy NVDA" }));
    const dlg = await screen.findByRole("dialog", { name: "Buy NVDA" });
    const review = within(dlg).getByRole("button", { name: "Review buy" });
    await waitFor(() => expect(review).toBeEnabled());
    await userEvent.click(review);
    const before = calls.filter((c) => c.url.endsWith("/dashboard")).length;
    await userEvent.click(within(dlg).getByRole("button", { name: "Place buy order" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Buy NVDA" })).not.toBeInTheDocument());
    expect(calls.some((c) => c.url.endsWith("/orders") && c.method === "POST")).toBe(true);
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/dashboard")).length).toBeGreaterThan(before));
  });
});
