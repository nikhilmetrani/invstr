import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import StockPage from "../../pages/StockPage";
import { getLastAccount } from "../../account";
import { readStockTab } from "./StockTabs";

const nulls = { open: null, prev_close: null, day_low: null, day_high: null, low_52w: null, high_52w: null, pos_52w: null,
  volume: null, avg_volume_20: null, volume_ratio: null, sma50: null, sma200: null, rsi14: null, volatility20: null,
  above_sma50: null, above_sma200: null };
const quote = { price: "149.30", price_kind: "close", price_at: null, prev_close: "155.36", change_pct: -3.9, currency: "USD",
  market_open: false, extended: null, market_state: "CLOSED", close_at: "2026-11-26" };
const strat = (over: Record<string, unknown> = {}) => ({
  strategy_id: 1, strategy: "RSI 30/70", assigned: true, signal: null,
  check: { strategy_id: 1, strategy: "RSI 30/70", kind: "rule", all_met: false,
    conditions: [{ text: "RSI 14 < 30", value: "37.4", met: false }, { text: "Close > SMA 200", value: "149.3", met: true }] }, ...over });
const summary = (over: Record<string, unknown> = {}) => ({
  symbol: { id: 7, ticker: "NVDA", name: "NVIDIA", exchange: "NASDAQ", currency: "USD", yahoo: "NVDA" },
  quote, key_numbers: nulls, watchlists: [], scan_markets: [], account: { id: 1, kind: "INVESTING" },
  positions: [], held_elsewhere: [], plan: null, strategies: [strat()],
  hints: { signal: null, held: false, stance: null, earnings_in_days: null, news_24h: null }, ...over });
const pos = { id: 3, source: "APP", strategy_id: null, strategy_name: null, symbol_id: 7, ticker: "NVDA", currency: "USD",
  exchange: "NASDAQ", shares: "10", avg_cost: "100", stop_price: null, opened_on: "2026-11-01", last_price: "149.30",
  market_value: "1493", unrealized_pnl: "493", sell_check: [] };

function mock(sum: (url: string) => unknown, kind = "INVESTING", extra: Record<string, unknown> = {}) {
  const fn = vi.fn(async (url: string) => {
    const ok = (b: unknown, st = 200) => new Response(JSON.stringify(b), { status: st });
    const hit = Object.keys(extra).find((k) => url.startsWith(k));
    if (hit) return ok(extra[hit]);
    if (url === "/api/accounts") return ok([
      { id: 1, name: "Main", platform: "x", total_cad: "1000", change_pct: null, kind },
      { id: 2, name: "RRSP", platform: "x", total_cad: "1000", change_pct: null, kind: "INVESTING" }]);
    if (url.startsWith("/api/stocks/7/history")) return ok({ rows: [
      { at: "2026-10-01", account_id: 1, account_name: "Main", kind: "BUY", shares: "10", price: "100", amount: "1000", currency: "USD" }],
      replays: [{ replay_id: 4, name: "RSI 30/70", months: 6, trades: 3, return_pct: "4.2" }] });
    if (url.startsWith("/api/stocks/7?")) {
      const r = sum(url);
      return r instanceof Promise ? (r as Promise<Response>) : ok(r);
    }
    if (url === "/api/accounts/1/plans") return ok([]);
    if (url === "/api/day/accounts/1/live") return ok({ as_of: null, as_of_local: null, delayed: false, source: null, pnl_cad: null,
      limits: {}, cash: {}, sell_at_close: false, scan: [], events: [],
      positions: [{ id: 9, symbol_id: 7, ticker: "NVDA", currency: "USD", strategy_id: null, strategy: null, shares: "5", entry: "140",
        last: "149", stop: "135", target: null, pnl: "45", opened_at: null }],
      trades: [{ id: 1, time: "10:05", symbol_id: 7, ticker: "NVDA", currency: "USD", shares: "5", buy: "140", sell: "142", reason: "target", pnl: "10" }] });
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}
function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/stocks/7"]}>
        <Routes><Route path="/stocks/:slug" element={<StockPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>);
}

describe("For you", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("shows the exact condition text, met ones marked", async () => {
    mock(() => summary());
    renderPage();
    expect(await screen.findByText("needs RSI 14 < 30, now 37.4")).toBeInTheDocument();
    expect(screen.getByText("✓ Close > SMA 200 (now 149.3)")).toBeInTheDocument();
  });

  it("Show all strategies refetches with all_strategies=1", async () => {
    const fn = mock((url) => summary({ strategies: url.includes("all_strategies=1")
      ? [strat(), strat({ strategy_id: 2, strategy: "Breakout", assigned: false })] : [strat()] }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Show all strategies" }));
    expect(await screen.findByText("Breakout")).toBeInTheDocument();
    expect(fn.mock.calls.some(([u]) => String(u).includes("all_strategies=1"))).toBe(true);
  });

  it("offers to switch when the stock is held in another account", async () => {
    const fn = mock(() => summary({ held_elsewhere: [{ account_id: 2, account_name: "RRSP", shares: "57.9" }] }));
    renderPage();
    expect(await screen.findByText("Held in RRSP (57.9 shares)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch to that account" }));
    expect(getLastAccount()).toBe(2);
    await waitFor(() => expect(fn.mock.calls.some(([u]) => String(u).includes("account_id=2"))).toBe(true));
  });

  it("All accounts adds a compact row per other account", async () => {
    mock(() => summary({ positions: [pos], held_elsewhere: [{ account_id: 2, account_name: "RRSP", shares: "5" }] }));
    renderPage();
    await userEvent.click(await screen.findByLabelText("All accounts"));
    expect(screen.getByRole("link", { name: "Open RRSP holding" })).toHaveAttribute("href", "/a/2#holding-7");
  });

  it("opens the plan editor from the plan row", async () => {
    mock(() => summary({ positions: [pos], plan: { id: 1, max_value_cad: "5000", room_cad: "3000", exit_price: "120", next_step: null } }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Open plan" }));
    expect(await screen.findByText("Plan: NVDA")).toBeInTheDocument();
  });

  it("lists history rows and replay links", async () => {
    mock(() => summary());
    renderPage();
    expect(await screen.findByText("Bought 10 sh")).toBeInTheDocument();
    const link = await screen.findByRole("link", { name: /RSI 30\/70 traded it 3 times in its 6-month replay/ });
    expect(link).toHaveAttribute("href", "/replays/4");
  });

  it("a DAY account shows its day position, today's trades and rules only", async () => {
    mock(() => summary({ account: { id: 1, kind: "DAY" }, strategies: [strat({
      check: { strategy_id: 1, strategy: "RSI 30/70", kind: "rules_only", text: "Buys on an opening range break" } })] }), "DAY");
    renderPage();
    expect(await screen.findByRole("button", { name: "Sell now NVDA" })).toBeInTheDocument();
    expect(screen.getByText("Today's trades")).toBeInTheDocument();
    expect(screen.getByText("Buys on an opening range break")).toBeInTheDocument();
    expect(screen.queryByText(/needs /)).not.toBeInTheDocument();
  });
});

describe("For you with shorts", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("a short holding reads Short and closes with Cover; short signals and history are named", async () => {
    mock(() => summary({ positions: [{ ...pos, direction: "SHORT" }],
      strategies: [strat({ signal: { side: "SHORT", indicator_value: null, fundable: null, unfundable_reason: null } })] }), "INVESTING", {
      "/api/stocks/7/history": { rows: [
        { at: "2026-10-02", account_id: 1, account_name: "Main", kind: "COVER", shares: "10", price: "90", amount: "900", currency: "USD" },
        { at: "2026-10-01", account_id: 1, account_name: "Main", kind: "SHORT", shares: "10", price: "100", amount: "1000", currency: "USD" }],
        replays: [] },
    });
    renderPage();
    expect(await screen.findByText("Shorted 10 sh")).toBeInTheDocument();
    expect(screen.getByText("Covered 10 sh")).toBeInTheDocument();
    expect(screen.getByText("Short signal")).toHaveClass("tag-down");
    await userEvent.click(screen.getByRole("button", { name: "Menu for NVDA" }));
    expect(screen.getByRole("menuitem", { name: "Cover" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Sell" })).toBeNull();
  });

  it("a DAY short offers Cover now and its cover reads shorted → covered", async () => {
    mock(() => summary({ account: { id: 1, kind: "DAY" } }), "DAY", {
      "/api/day/accounts/1/live": { as_of: null, as_of_local: null, delayed: false, source: null, pnl_cad: null,
        limits: {}, cash: {}, sell_at_close: false, scan: [], events: [],
        positions: [{ id: 9, symbol_id: 7, ticker: "NVDA", currency: "USD", strategy_id: null, strategy: null, shares: "5", entry: "150",
          last: "149", stop: "152", target: null, pnl: "5", opened_at: null, direction: "SHORT" }],
        trades: [{ id: 1, time: "10:05", symbol_id: 7, ticker: "NVDA", currency: "USD", shares: "5", buy: "150", sell: "147", reason: "target",
          pnl: "15", side: "COVER" }] },
    });
    renderPage();
    expect(await screen.findByRole("button", { name: "Cover now NVDA" })).toBeInTheDocument();
    expect(screen.getByText(/shorted US\$150\.00 → covered US\$147\.00/)).toBeInTheDocument();
  });
});

describe("Tab wiring and account switch", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("ties tabs and panel together", async () => {
    mock(() => summary());
    renderPage();
    const tab = await screen.findByRole("tab", { name: /For you/ });
    const panel = screen.getByRole("tabpanel");
    expect(tab.id).toBe("stock-tab-for-you");
    expect(tab).toHaveAttribute("aria-controls", panel.id);
    expect(panel).toHaveAttribute("aria-labelledby", tab.id);
  });

  it("never shows the old account's summary after switching", async () => {
    const fn = mock((url) => (url.includes("account_id=2")
      ? new Promise(() => undefined) : summary({ held_elsewhere: [{ account_id: 2, account_name: "RRSP", shares: "5" }] })));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Switch to that account" }));
    await waitFor(() => expect(fn.mock.calls.some(([u]) => String(u).includes("account_id=2"))).toBe(true));
    expect(screen.queryByText(/Held in RRSP/)).not.toBeInTheDocument();
  });
});

describe("Tabs", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.unstubAllGlobals());

  it("labels carry hints", async () => {
    mock(() => summary({ hints: { signal: "BUY", held: true, stance: "BULLISH", earnings_in_days: 5, news_24h: 3 } }));
    renderPage();
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["For you Buy signal", "Market · 3 news", "Research · bullish", "Company · earnings in 5 days"]);
  });

  it("hides far earnings and shows none yet, plain Market, Held", async () => {
    mock(() => summary({ hints: { signal: null, held: true, stance: null, earnings_in_days: 30, news_24h: null } }));
    renderPage();
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["For you Held", "Market", "Research · none yet", "Company"]);
  });

  it("remembers the chosen tab", async () => {
    mock(() => summary());
    const { unmount } = renderPage();
    await userEvent.click(await screen.findByRole("tab", { name: /Market/ }));
    expect(readStockTab()).toBe("market");
    unmount();
    renderPage();
    expect(await screen.findByRole("tab", { name: /Market/ })).toHaveAttribute("aria-selected", "true");
  });
});
