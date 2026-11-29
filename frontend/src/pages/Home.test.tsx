import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import App from "../App";
import Home from "./Home";
import type { Dashboard, PositionView, SignalRow } from "../api";

vi.mock("../components/ValueChart", () => ({ default: () => <div data-testid="chart" /> }));
vi.mock("../components/OrderTicket", () => ({
  default: (p: { symbol: { ticker: string }; side?: string; signalId?: number | null; positionId?: number | null; onClose: () => void; onDone: () => void }) => (
    <div data-testid="ticket">
      {`${p.symbol.ticker}|${p.side}|${p.signalId ?? ""}|${p.positionId ?? ""}`}
      <button type="button" aria-label="Close ticket" onClick={p.onClose}>x</button>
      <button type="button" onClick={p.onDone}>Placed</button>
    </div>
  ),
}));

const sig = (over: Partial<SignalRow> = {}): SignalRow => ({
  id: 11, run_date: "2026-11-20", strategy_id: 1, strategy_name: "RSI", symbol_id: 7, ticker: "AMD",
  currency: "USD", exchange: "NASDAQ", indicator_label: "RSI", side: "BUY", close: "142.10", indicator_value: 27.4, rank_score: 1, late: false,
  status: "NEW", position_id: null, fundable: true, cost_cad: "7000", sizing: null,
  suggested_shares: "40.0000", max_shares: "52.0000", stop_price: "127.89", run_days_ago: 0, unfundable_reason: null, ...over,
});
const pos = (over: Partial<PositionView> = {}): PositionView => ({
  id: 5, source: "APP", strategy_id: 1, strategy_name: "RSI", symbol_id: 9, ticker: "AAPL", currency: "USD", exchange: "NASDAQ",
  shares: "30", avg_cost: "190.00", stop_price: "171.00", opened_on: "2026-10-01", last_price: "194.00",
  market_value: "5820.00", unrealized_pnl: "120.00", direction: "LONG", collateral: "0.00", borrow_fees_paid: "0.00", ...over,
});
function dash(over: Partial<Dashboard> = {}): Dashboard {
  return {
    account: { total_cad: "104320.18", cad_cash: "61880.00", usd_cash: "5.00", buying_power: { CAD: "1", USD: "1" },
      fx_fees_cad: "412.90", change_pct: "4.32", today_change_cad: "312.40", since_start_cad: "4000.00", usd_cad: "1.37", stale_fx: false, auto_trade: false,
      long_cad: "42440.18", short_cad: "0.00", collateral_cad: "0.00" },
    gateway: null, ibkr_enabled: false,
    last_run: { id: 1, market_date: "2026-11-20", started_at: "", finished_at: "", status: "OK",
      sources: [{ symbol: "AMD", source: "ibkr" }], late: false, missing_symbols: [], message: "" },
    buy_signals: [sig()], sell_signals: [], positions: [pos()], pending_orders: [], recent_closed: [],
    plan_attention: [], plan_symbol_ids: [],
    ...over,
  };
}

const ledger = [
  { type: "trade", id: 4, date: "2026-11-20", currency: "USD", side: "SELL", shares: "10", price: "150.00", reason: "STOP", ticker: "MSFT",
    strategy_name: null, realized_pnl: "-86.40" },
  { type: "cash", id: 9, date: "2026-11-20", currency: "USD", kind: "SELL", amount: "1500.00" },
  { type: "trade", id: 3, date: "2026-11-19", currency: "USD", side: "BUY", shares: "40", price: "142.10", reason: "SIGNAL", ticker: "AMD",
    strategy_name: "RSI", realized_pnl: null },
  { type: "cash", id: 2, date: "2026-11-01", currency: "CAD", kind: "DEPOSIT", amount: "1000.00" },
];

function GoTo({ to }: { to: string }) {
  const nav = useNavigate();
  return <button type="button" onClick={() => nav(to)}>{`go ${to}`}</button>;
}

function setup(d: Dashboard, path = "/a/1") {
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
    if (url.startsWith("/api/symbols/search")) return ok([{ ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1 }]);
    if (url === "/api/symbols" && init?.method === "POST") return ok({ id: 7, ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1, name: "" });
    if (url.includes("/scan")) return ok({ date: "2026-11-25", state: "OFF", scanned_at: null, sources: [], markets: [], top_n: 10, failed: [], picks: [], buy_signals: 0 });
    if (url.endsWith("/dashboard")) return ok(d);
    if (url.endsWith("/api/accounts")) return ok([{ id: 1, name: "TFSA", platform: "", kind: "INVESTING" }]);
    if (url === "/api/accounts/1/settings") return ok({
      name: "TFSA", platform: "", risk_pct: "1", concentration_pct: "20", stop_pct: "10", commission_per_trade: "0",
      fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [], auto_trade: false, watchlists_all: true, watchlist_ids: [],
      scan_on: false, scan_markets: ["US"], scan_top_n: 10 });
    if (url === "/api/watchlists" || url.startsWith("/api/strategies")) return ok([]);
    if (url === "/api/accounts/1" && init?.method === "DELETE") return new Response(null, { status: 204 });
    if (url.includes("/history") || url.endsWith("/plans")) return ok([]);
    if (url.includes("/ledger")) return ok(ledger);
    return ok({ id: 1 });
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/a/:accountId" element={<Home />} /><Route path="/" element={<p>at root</p>} /><Route path="/stocks/:id" element={<p>at stock</p>} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

/** The home's tab row: Open (holdings), Next up (plans, signals, orders), Activity, Trades, Scan. */
const openTab = async (name: RegExp) => userEvent.click(await screen.findByRole("tab", { name }));

describe("Home", () => {
  beforeEach(() => localStorage.clear());

  it("opens on Next up when something waits, else on Open", async () => {
    setup(dash());
    expect(await screen.findByRole("tab", { name: /^Next up 1/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /^Open 1/ })).toHaveAttribute("aria-selected", "false");
  });

  it("opens on Open when nothing waits", async () => {
    setup(dash({ buy_signals: [] }));
    expect(await screen.findByRole("tab", { name: /^Open/ })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("button", { name: /^AAPL/ })).toBeInTheDocument();
  });

  it("remembers the last tab used on the account", async () => {
    localStorage.setItem("invstr.homeTab.1", "activity");
    setup(dash());
    expect(await screen.findByRole("tab", { name: /^Activity/ })).toHaveAttribute("aria-selected", "true");
    await openTab(/^Trades/);
    expect(localStorage.getItem("invstr.homeTab.1")).toBe("trades");
  });

  it("shows the last run and the last week's ledger in Activity, without the trades' own cash rows", async () => {
    setup(dash({ last_run: { ...dash().last_run!, status: "PARTIAL", message: "CRWD not bought: not enough USD cash" } }));
    await openTab(/^Activity/);
    const feed = await screen.findByRole("generic", { name: "Recent activity" });
    expect(await within(feed).findByText(/Sold 10 MSFT at US\$150\.00 \(stop hit\)/)).toBeInTheDocument();
    expect(within(feed).getByText("-$86.40")).toHaveClass("dn");
    expect(within(feed).getByText(/Bought 40 AMD at US\$142\.10 \(RSI, signal\)/)).toBeInTheDocument();
    expect(within(feed).getByText("Daily run ran in part: CRWD not bought: not enough USD cash")).toHaveClass("wn");
    expect(within(feed).queryByText(/Deposit/)).toBeNull(); // older than 7 days before the newest row
    expect(within(feed).queryByText(/^Sell/)).toBeNull();
    expect(within(feed).getByRole("link", { name: "Full activity" })).toHaveAttribute("href", "/a/1/activity");
  });

  it("routes an investing account to the investing layout", async () => {
    setup(dash());
    expect(await screen.findByRole("heading", { name: /^Signals/ })).toBeInTheDocument();
    expect(screen.queryByText("DAY")).not.toBeInTheDocument();
  });

  it("shows total and since-start change", async () => {
    setup(dash());
    expect(await screen.findByText("$104,320.18")).toBeInTheDocument();
    expect(document.querySelector(".hero-sub")).toHaveTextContent("▲ $4,000.00 (+4.32%) since start ▲ $312.40 today");
    // Last run lives in the sidebar status now; the strip is money only.
    expect(screen.queryByText("OK · IBKR")).not.toBeInTheDocument();
    for (const l of ["Buying power", "CAD cash", "USD cash", "Invested"]) expect(screen.getByText(l)).toBeInTheDocument();
  });

  it("Invested is total minus both cash balances in CAD, with FX fees in its sub line", async () => {
    setup(dash());
    await screen.findByText("$104,320.18");
    // 104320.18 - 61880.00 - 5.00 * 1.37 = 42433.33
    const stat = screen.getByText("Invested").closest(".stat") as HTMLElement;
    expect(stat).toHaveTextContent("$42,433.33");
    expect(stat).toHaveTextContent("1 holding · FX fees $412.90");
  });

  it("value strip shows shorts only when present", async () => {
    const base = dash();
    setup(dash({ account: { ...base.account, short_cad: "-8755.00", collateral_cad: "13600.00", long_cad: "29310.00" } }));
    await screen.findByText("$104,320.18");
    expect((screen.getByText("Shorts").closest(".stat") as HTMLElement)).toHaveTextContent("-$8,755.00");
    expect((screen.getByText("Collateral held").closest(".stat") as HTMLElement)).toHaveTextContent("$13,600.00");
    // with shorts, Invested is the longs' value (the collateral is not invested)
    expect((screen.getByText("Invested").closest(".stat") as HTMLElement)).toHaveTextContent("$29,310.00");
  });

  it("value strip leaves the short stats out without shorts", async () => {
    setup(dash());
    await screen.findByText("$104,320.18");
    expect(screen.queryByText("Shorts")).toBeNull();
    expect(screen.queryByText("Collateral held")).toBeNull();
  });

  it("a short holding's Cover opens the ticket on Cover", async () => {
    setup(dash({ positions: [pos({ id: 8, ticker: "PTON", direction: "SHORT", market_value: "-3111.00" })] }));
    await openTab(/^Open/);
    await userEvent.click(await screen.findByRole("button", { name: "Menu for PTON" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Cover" }));
    expect(screen.getByTestId("ticket")).toHaveTextContent("PTON|COVER||8");
  });

  it("a cover signal shows Cover and opens the ticket on its position", async () => {
    setup(dash({ buy_signals: [], sell_signals: [sig({ id: 22, ticker: "PTON", side: "COVER", position_id: 8, shares: "300" })] }));
    await userEvent.click(await screen.findByRole("button", { name: "Cover PTON" }));
    expect(screen.getByTestId("ticket")).toHaveTextContent("PTON|COVER|22|8");
  });

  it("shows an alert for an account that does not exist, without loading its dashboard", async () => {
    const calls = setup(dash(), "/a/999");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("No account 999");
    expect(screen.getByRole("link", { name: "Go to All accounts" })).toHaveAttribute("href", "/all");
    expect(calls.some((c) => c.url.endsWith("/dashboard"))).toBe(false);
  });

  it("a sell signal shows Sell and opens the ticket on its position", async () => {
    setup(dash({ buy_signals: [], sell_signals: [sig({ id: 21, ticker: "AAPL", side: "SELL", position_id: 5, shares: "30" })] }));
    await userEvent.click(await screen.findByRole("button", { name: "Sell AAPL" }));
    expect(screen.getByTestId("ticket")).toHaveTextContent("AAPL|SELL|21|5");
  });

  it("an all-cash account shows Invested as $0.00, never -$0.00", async () => {
    const base = dash();
    setup(dash({ account: { ...base.account, total_cad: "100.00", cad_cash: "100.004", usd_cash: "0" }, positions: [] }));
    await screen.findByText("$100.00", { selector: ".hero-value" });
    expect((screen.getByText("Invested").closest(".stat") as HTMLElement).querySelector(".stat-value")).toHaveTextContent(/^\$0\.00$/);
  });

  it("links tickers to the stock page without nesting a link in a button", async () => {
    setup(dash());
    await openTab(/^Open/);
    await screen.findByRole("button", { name: /^AAPL/ });
    expect(screen.getByRole("link", { name: "View AAPL" })).toHaveAttribute("href", "/stocks/AAPL");
    expect(document.querySelector("button a")).toBeNull();
  });

  it("links the ticker of an open order to the stock page", async () => {
    setup(dash({ pending_orders: [{ id: 3, account_id: 1, strategy_id: null, symbol_id: 9, ticker: "AAPL", currency: "USD", side: "BUY", shares: "5",
      order_type: "MARKET", limit_price: null, tif: "DAY", stop_mode: "PCT", stop_value: null, position_id: null, signal_id: null }] as never }));
    const row = (await screen.findByRole("button", { name: "Cancel order AAPL" })).closest(".row") as HTMLElement;
    expect(within(row).getByRole("link", { name: "AAPL" })).toHaveAttribute("href", "/stocks/AAPL");
  });

  it("does not flash No account while a stale accounts list is refetching", async () => {
    let n = 0;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
      if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
      if (url.endsWith("/dashboard")) return ok(dash());
      if (url.endsWith("/api/accounts")) {
        n += 1;
        await new Promise((r) => setTimeout(r, 30));
        return ok([{ id: 1, name: "TFSA", platform: "", kind: "INVESTING" }, ...(n > 0 ? [{ id: 2, name: "New", platform: "", kind: "INVESTING" }] : [])]);
      }
      if (url.includes("/history")) return ok([]);
      return ok({ id: 1 });
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["accounts"], [{ id: 1, name: "TFSA", platform: "", kind: "INVESTING" }]);
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/a/2"]}><Routes><Route path="/a/:accountId" element={<Home />} /></Routes></MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await screen.findByRole("heading", { name: /^Signals/ })).toBeInTheDocument();
    expect(screen.queryByText(/No account/)).toBeNull();
  });

  it("keeps Copy research request in the signal's menu, not on the row", async () => {
    setup(dash({ buy_signals: [sig({ ticker: "CNQ" })] }));
    await screen.findByRole("button", { name: "Buy CNQ" });
    expect(screen.queryByRole("button", { name: /Copy research request/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "More for CNQ" }));
    expect(screen.getByRole("menuitem", { name: "Skip today" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Copy research request" })).toBeInTheDocument();
  });

  it("an unfundable signal says No room and offers View instead of Buy", async () => {
    setup(dash({ buy_signals: [sig({ ticker: "NVDA", fundable: false, unfundable_reason: "no room under risk limits" })] }));
    expect(await screen.findByText("No room")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View NVDA" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buy NVDA" })).toBeNull();
    expect(screen.getByText("no room under risk limits")).toBeInTheDocument();
  });

  it("opens no ticket until one is chosen, and drops it on close and after an order", async () => {
    setup(dash());
    await screen.findByText("$104,320.18");
    await openTab(/^Open/);
    expect(screen.queryByTestId("ticket")).not.toBeInTheDocument();
    expect(document.querySelector(".shell")).toHaveClass("no-aside");
    await userEvent.click(screen.getByRole("button", { name: /^AAPL/ }));
    expect(screen.getByTestId("ticket")).toBeInTheDocument();
    expect(document.querySelector(".shell")).toHaveClass("no-aside");
    await userEvent.click(screen.getByRole("button", { name: "Close ticket" }));
    expect(screen.queryByTestId("ticket")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^AAPL/ }));
    await userEvent.click(screen.getByRole("button", { name: "Placed" }));
    expect(screen.queryByTestId("ticket")).not.toBeInTheDocument();
  });

  it("shows the morning scan strip, and its Settings button opens the same drawer", async () => {
    setup(dash());
    await openTab(/^Scan/);
    expect(await screen.findByText("Morning scan is off")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Turn on" }));
    expect(await screen.findByRole("dialog", { name: "TFSA settings" })).toBeInTheDocument();
  });

  it("opens the account settings in a drawer from the header, and deleting goes to /", async () => {
    const calls = setup(dash());
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    const dlg = await screen.findByRole("dialog", { name: "TFSA settings" });
    expect(await within(dlg).findByRole("form", { name: "Settings for TFSA" })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/accounts/1/settings")).toBe(true);
    await userEvent.click(within(dlg).getByRole("button", { name: "Delete account" }));
    await userEvent.click(within(dlg).getByRole("button", { name: "Delete TFSA" }));
    expect(await screen.findByText("at root")).toBeInTheDocument();
  });

  it("tells an auto-trading account that its signals are traded automatically", async () => {
    const base = dash();
    setup(dash({ account: { ...base.account, auto_trade: true } }));
    expect(await screen.findByText(
      "Trades its signals automatically. Signals left here weren't bought (not enough cash or room).")).toBeInTheDocument();
  });

  it("does not show the automatic line for a manual account", async () => {
    setup(dash());
    await screen.findByText("$104,320.18");
    expect(screen.queryByText(/Trades its signals automatically/)).toBeNull();
  });

  it("since-start dollars come from the API and take its sign", async () => {
    const base = dash();
    setup(dash({ account: { ...base.account, since_start_cad: "-250.50", change_pct: "4.32" } }));
    await screen.findByText("$104,320.18");
    expect(document.querySelector(".hero-sub")).toHaveTextContent("▼ $250.50 (+4.32%) since start");
    expect(document.querySelector(".hero-sub .dn")).not.toBeNull();
  });

  it("signal detail uses the strategy's indicator label", async () => {
    setup(dash({ buy_signals: [sig({ indicator_label: "SMA 50", indicator_value: 142.5 })] }));
    expect(await screen.findByText("SMA 50 142.5")).toBeInTheDocument();
    expect(screen.getByText("40 sh suggested")).toBeInTheDocument();
    expect(screen.getByText("RSI")).toBeInTheDocument();  // the strategy leads the meta line
  });

  it("clicking signal opens ticket prefilled", async () => {
    setup(dash());
    await userEvent.click(await screen.findByRole("button", { name: "Buy AMD" }));
    expect(screen.getByTestId("ticket")).toHaveTextContent("AMD|BUY|11|");
  });

  it("imported holding shows no stop tag", async () => {
    setup(dash({ positions: [pos({ source: "IMPORT", stop_price: null })] }));
    await openTab(/^Open/);
    expect(await screen.findByText(/no stop/)).toBeInTheDocument();
    expect(screen.getByText("Imported")).toBeInTheDocument();
  });

  it("tags a holding Claude opened, with its reason", async () => {
    setup(dash({ positions: [pos({ created_by: "claude", reason: "Dip" }), pos({ id: 6, ticker: "MSFT" })] }));
    await openTab(/^Open/);
    expect(await screen.findByText("by Claude")).toHaveAttribute("title", "Dip");
    expect(screen.getAllByText("by Claude")).toHaveLength(1);
  });

  it("edit stop calls setStop", async () => {
    const calls = setup(dash());
    await openTab(/^Open/);
    await userEvent.click(await screen.findByRole("button", { name: "Menu for AAPL" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Edit stop" }));
    const input = screen.getByLabelText("Stop price");
    await userEvent.clear(input);
    await userEvent.type(input, "175.5");
    await userEvent.click(screen.getByRole("button", { name: "Save stop" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.url.endsWith("/positions/5/stop"))).toBe(true));
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ stop_price: "175.5" });
  });

  it("holding opens a sell ticket", async () => {
    setup(dash());
    await openTab(/^Open/);
    await userEvent.click(await screen.findByRole("button", { name: /^AAPL/ }));
    expect(screen.getByTestId("ticket")).toHaveTextContent("AAPL|SELL||5");
  });

  it("has no Needs attention banner (problems live in the notifications flyout)", async () => {
    setup(dash());
    await screen.findByText("$104,320.18");
    expect(screen.queryByText("Needs attention")).not.toBeInTheDocument();
  });

  it("scrolls to and flashes the holding named in the hash", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    setup(dash(), "/a/1#holding-9");
    await screen.findByRole("button", { name: /^AAPL/ });
    const row = document.getElementById("holding-9")!;
    await waitFor(() => expect(row).toHaveClass("flash"));
    expect(scroll).toHaveBeenCalled();
    await waitFor(() => expect(row).not.toHaveClass("flash"), { timeout: 3000 });
  });

  it("skip hides signal", async () => {
    const calls = setup(dash());
    await screen.findByRole("button", { name: "Buy AMD" });
    await userEvent.click(screen.getByRole("button", { name: "More for AMD" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Skip today" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Buy AMD" })).not.toBeInTheDocument());
    expect(calls.some((c) => c.url.endsWith("/signals/11/skip") && c.method === "POST")).toBe(true);
  });

  it("switching accounts resets skipped signals and closes the ticket", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
      if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
      if (url.endsWith("/dashboard")) return ok(dash());
      if (url.endsWith("/api/accounts")) return ok([1, 2].map((id) => ({ id, name: `A${id}`, platform: "", kind: "INVESTING" })));
      if (url.includes("/history")) return ok([]);
      return ok({ id: 1 });
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/a/1"]}><App /><GoTo to="/a/2" /></MemoryRouter>
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "More for AMD" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Skip today" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Buy AMD" })).not.toBeInTheDocument());
    await openTab(/^Open/);
    await userEvent.click(screen.getByRole("button", { name: /^AAPL/ }));
    expect(screen.getByTestId("ticket")).toBeInTheDocument();
    await openTab(/^Next up/);

    await userEvent.click(screen.getByRole("button", { name: "go /a/2" }));
    expect(await screen.findByRole("button", { name: "Buy AMD" })).toBeInTheDocument();  // same signal id 11
    expect(screen.queryByTestId("ticket")).not.toBeInTheDocument();
  });

  it("tags holdings that have a plan and opens the plan editor from the row menu", async () => {
    setup(dash({ plan_symbol_ids: [9] }));
    await openTab(/^Open/);
    await screen.findByRole("button", { name: /^AAPL/ });
    expect(screen.getByText("Plan")).toHaveClass("tag");
    await userEvent.click(screen.getByRole("button", { name: "Menu for AAPL" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Plan" }));
    expect(await screen.findByRole("dialog", { name: "Plan: AAPL" })).toBeInTheDocument();
  });

  it("shows the Plans card only when something needs attention", async () => {
    setup(dash());
    await screen.findByRole("heading", { name: /^Signals/ });
    expect(screen.queryByRole("heading", { name: "Plans" })).not.toBeInTheDocument();
  });

  it("lists plan items above Holdings and opens a sell for Exit now", async () => {
    setup(dash({ plan_symbol_ids: [9], plan_attention: [
      { kind: "EXIT", plan_id: 3, symbol_id: 9, ticker: "AAPL", exit_id: 5, text: "CEO leaves", hit_on: "2026-11-20" }] }));
    expect(await screen.findByRole("heading", { name: "Plans" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Exit now AAPL" }));
    expect(await screen.findByTestId("ticket")).toHaveTextContent("AAPL|SELL||5");
  });

  it("says so when Exit now is pressed for a stock no longer held", async () => {
    setup(dash({ positions: [], plan_attention: [
      { kind: "EXIT", plan_id: 3, symbol_id: 9, ticker: "AAPL", exit_id: 5, text: "x", hit_on: "2026-11-20" }] }));
    await userEvent.click(await screen.findByRole("button", { name: "Exit now AAPL" }));
    expect(await screen.findByText(/no longer hold/)).toBeInTheDocument();
  });

  it("never opens a sell for a short from a plan exit (plans are long only)", async () => {
    setup(dash({ positions: [pos({ id: 6, direction: "SHORT", collateral: "8730.00" })], plan_attention: [
      { kind: "EXIT", plan_id: 3, symbol_id: 9, ticker: "AAPL", exit_id: 5, text: "x", hit_on: "2026-11-20" }] }));
    await userEvent.click(await screen.findByRole("button", { name: "Exit now AAPL" }));
    expect(await screen.findByText(/no longer hold/)).toBeInTheDocument();
    expect(screen.queryByTestId("ticket")).toBeNull();
  });
});
