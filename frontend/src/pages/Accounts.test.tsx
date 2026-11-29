import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation } from "react-router-dom";
import Accounts from "./Accounts";

function Where() {
  const l = useLocation();
  return <p data-testid="where">{l.pathname + l.hash}</p>;
}

const settings = {
  name: "TFSA", platform: "Wealthsimple", risk_pct: "1", concentration_pct: "20", stop_pct: "10",
  commission_per_trade: "0", fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [1, 3], auto_trade: false,
  watchlists_all: false, watchlist_ids: [1], scan_on: true, scan_markets: ["US"], scan_top_n: 10,
  short_enabled: false, short_margin_pct: "50", borrow_fee_pct: "3.0", short_stop_pct: "10", max_short_pct: "30",
};
const lists = [
  { id: 1, name: "Tech", items: [{ id: 10, ticker: "AAPL" }, { id: 11, ticker: "MSFT" }] },
  { id: 2, name: "Banks", items: [{ id: 11, ticker: "MSFT" }, { id: 12, ticker: "RY" }] },
];

function setup(withClaude = false, withDay = false) {
  let summary: Record<string, unknown>[] = [
    { account_id: 1, name: "TFSA", platform: "Wealthsimple", kind: "INVESTING", total_cad: "60000.40", change_pct: "0.02", setup: {
      strategy_count: 2, watchlists_all: false, watchlist_count: 1, watchlist_ids: [1], scan_on: true, scan_markets: ["US", "CA"],
      scan_top_n: 20, auto_trade: true, day: null } },
    ...(withDay ? [{ account_id: 5, name: "ORB live", platform: "Paper", kind: "DAY", total_cad: "2000", change_pct: "0", setup: {
      strategy_count: 1, watchlists_all: false, watchlist_count: 0, watchlist_ids: [], scan_on: true, scan_markets: ["US"],
      scan_top_n: 10, auto_trade: true, day: { max_open_positions: 5, max_trades_per_day: 10 } } }] : []),
    ...(withClaude ? [{ account_id: 7, name: "Trial", platform: "Paper test", total_cad: "1", change_pct: "0",
      created_by: "claude", reason: "Dips bounce" }] : []),
    { account_id: null, name: "Total", platform: "", total_cad: "60000", change_pct: "0.02" },
  ];
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/accounts/summary") return ok(summary);
    if (url === "/api/strategies?archived=false") return ok([{ id: 1, name: "RSI" }, { id: 2, name: "SMA" }]);
    if (url === "/api/strategies?archived=true") return ok([{ id: 3, name: "Old" }]);
    if (url === "/api/accounts/1" && init?.method === "DELETE") {
      summary = [summary[1]];
      return new Response(null, { status: 204 });
    }
    if (url === "/api/watchlists") return ok(lists);
    if (url === "/api/day/scans") return ok([
      { market: "US", rank: 1, ticker: "AMD" }, { market: "US", rank: 2, ticker: "PLTR" }, { market: "CA", rank: 1, ticker: "SHOP" }]);
    if (url === "/api/accounts/1" && init?.method === "PATCH") return ok(settings);
    if (url === "/api/accounts/1/settings") return ok(settings);
    if (url === "/api/accounts" && init?.method === "POST") {
      summary = [summary[0], { account_id: 2, name: "IBKR", platform: "IBKR", total_cad: "1000", change_pct: "0" }, summary[1]];
      return ok({ id: 2, name: "IBKR", platform: "IBKR", total_cad: "1000", change_pct: "0" }, 201);
    }
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><Accounts /><Where /></MemoryRouter></QueryClientProvider>);
  return calls;
}

describe("Accounts", () => {
  it("groups accounts by kind with counts and setup lines, no total row and no percentage", async () => {
    setup(false, true);
    expect(await screen.findByRole("heading", { name: "Investing" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Day trading" })).toBeInTheDocument();
    expect(screen.getAllByText("1")).toHaveLength(2);  // one account in each section
    expect(screen.getByText(/2 strategies/)).toHaveTextContent("2 strategies·Tech + scan US, CA top 20·auto trading on");
    expect(screen.getByText("auto trading on", { selector: ".up" })).toBeInTheDocument();
    expect(screen.getByText(/max 5 open/)).toHaveTextContent("1 strategy·scan US top 10·max 5 open, 10 trades a day");
    expect(screen.getByText("C$60,000")).toBeInTheDocument();
    expect(screen.queryByText("Total")).not.toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Settings/ })).toHaveLength(2);
  });

  it("new account appears in list", async () => {
    const calls = setup();
    await screen.findByText("Wealthsimple");
    await userEvent.click(screen.getByRole("button", { name: "New account" }));
    const panel = screen.getByRole("dialog", { name: "New account" });
    expect(within(panel).getByLabelText("Account name")).toHaveFocus();
    await userEvent.type(screen.getByLabelText("Account name"), "IBKR");
    await userEvent.type(screen.getByLabelText("Platform"), "IBKR");
    await userEvent.type(screen.getByLabelText("Starting cash"), "1000");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("C$1,000")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "IBKR", platform: "IBKR", starting_cash_cad: "1000" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();  // the panel closes once created
    await vi.waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/a/2/settings"));
  });

  it("rows open the account and link to its import", async () => {
    setup();
    expect(await screen.findByRole("button", { name: "Open TFSA" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More for TFSA" }));
    expect(screen.getByRole("menuitem", { name: "Import" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Delete…" })).toBeInTheDocument();
  });

  it("a day account's menu has no Import, and Delete… goes to the settings page's delete section", async () => {
    setup(false, true);
    await userEvent.click(await screen.findByRole("button", { name: "More for ORB live" }));
    expect(screen.queryByRole("menuitem", { name: "Import" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/a/5/settings#delete");
  });

  it("Settings opens the account's settings page", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: /Settings/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/a/1/settings");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("tags an account Claude started, with its reason", async () => {
    setup(true);
    expect(await screen.findByText("by Claude")).toHaveAttribute("title", "Dips bounce");
    expect(screen.getAllByText("by Claude")).toHaveLength(1);
    expect(document.querySelector("button [tabindex]")).toBeNull();
  });

  describe("day trading", () => {
    const dayLimits = { max_daily_loss_kind: "PCT", max_daily_loss_value: "2.00", also_sell_on_loss_limit: false, max_trades_per_day: 10,
      max_open_positions: 5, max_position_pct: "25.00", no_buys_after: "15:30", slippage_pct: "0.05", sell_at_close: true };

    function setupDay() {
      const calls: { url: string; method?: string; body?: any }[] = [];
      vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
        const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
        calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
        if (url === "/api/accounts/summary") return ok([
          { account_id: 1, name: "TFSA", platform: "", kind: "INVESTING", total_cad: "1", change_pct: "0" },
          { account_id: 5, name: "ORB live", platform: "", kind: "DAY", total_cad: "2", change_pct: "0" },
          { account_id: null, name: "Total", platform: "", kind: null, total_cad: "3", change_pct: "0" }]);
        if (url === "/api/watchlists") return ok([]);
        if (url === "/api/accounts/5" && init?.method === "PATCH") return ok(settings);
        if (url === "/api/accounts/5/settings") return ok({ ...settings, name: "ORB live", strategy_ids: [7] });
        if (url === "/api/accounts/1/settings") return ok(settings);
        if (url === "/api/accounts/5/day-settings" && init?.method === "PATCH") return ok(dayLimits);
        if (url === "/api/accounts/5/day-settings") return ok(dayLimits);
        if (url === "/api/strategies?archived=false") return ok([{ id: 1, name: "RSI" }]);
        if (url === "/api/strategies?archived=false&kind=DAY") return ok([{ id: 7, name: "ORB + VWAP", rules_text: "1-min bars, entries 09:35-11:30", definition: {} }]);
        if (url === "/api/accounts" && init?.method === "POST") return ok({ id: 9, name: "Scalp", platform: "", kind: "DAY" }, 201);
        return ok({}, 404);
      }));
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(<QueryClientProvider client={qc}><MemoryRouter><Accounts /><Where /></MemoryRouter></QueryClientProvider>);
      return calls;
    }

    it("creates a day-trading account with both currencies and the limits", async () => {
      const calls = setupDay();
      await userEvent.click(await screen.findByRole("button", { name: "New account" }));
      const dlg = screen.getByRole("dialog", { name: "New account" });
      await userEvent.click(within(dlg).getByRole("button", { name: "Day trading" }));
      expect(within(dlg).getByLabelText("Starting cash CAD")).toHaveValue(25000);
      expect(within(dlg).getByLabelText("Starting cash USD")).toHaveValue(25000);
      await userEvent.type(within(dlg).getByLabelText("Account name"), "Scalp");
      await userEvent.click(within(dlg).getByRole("button", { name: "Create account" }));
      await vi.waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
      expect(calls.find((c) => c.method === "POST")!.body).toEqual({
        name: "Scalp", kind: "DAY", starting_cash_cad: "25000", starting_cash_usd: "25000",
        day_settings: { max_daily_loss_kind: "PCT", max_daily_loss_value: "2", also_sell_on_loss_limit: false, max_trades_per_day: 10,
          max_open_positions: 5, max_position_pct: "25", no_buys_after: "15:30", slippage_pct: "0.05", sell_at_close: true },
      });
    });
  });
});
