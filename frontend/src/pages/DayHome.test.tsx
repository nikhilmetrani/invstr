import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import Home from "./Home";
import { marketOpen } from "../market";
import type { DayLive } from "../api";
import css from "../ledger.css?raw";

vi.mock("../components/ValueChart", () => ({ default: () => <div data-testid="chart" /> }));

const accounts = [
  { id: 1, name: "TFSA", platform: "", total_cad: "1", change_pct: null, kind: "INVESTING" },
  { id: 7, name: "Day Test", platform: "", total_cad: "1", change_pct: null, kind: "DAY" },
];

function live(over: Partial<DayLive> = {}): DayLive {
  return {
    as_of: "2026-11-23T19:59:00", as_of_local: "14:59", delayed: true, source: "yahoo", pnl_cad: "212.40",
    limits: { daily_loss: { used: "0.00", limit: "500.00" }, trades: { used: 4, limit: 10 }, open: { used: 2, limit: 5 } },
    cash: { CAD: "38120.00", USD: "1000.00" }, sell_at_close: true,
    positions: [
      { id: 11, symbol_id: 1, ticker: "AMD", currency: "USD", strategy_id: 2, strategy: "ORB + VWAP", shares: "60",
        entry: "152.10", last: "153.40", stop: "150.80", target: "154.70", pnl: "78.00", opened_at: null },
      { id: 12, symbol_id: 2, ticker: "SHOP", currency: "CAD", strategy_id: null, strategy: null, shares: "45",
        entry: "98.20", last: "97.90", stop: "97.40", target: null, pnl: "-13.50", opened_at: null },
    ],
    trades: [
      { id: 1, time: "09:41", symbol_id: 3, ticker: "PLTR", currency: "USD", shares: "24", buy: "24.10", sell: "24.85", reason: "TARGET", pnl: "187.50" },
      { id: 2, time: "09:52", symbol_id: 4, ticker: "RIVN", currency: "USD", shares: "10", buy: "13.05", sell: "12.80", reason: "STOP", pnl: "-62.50" },
    ],
    scan: [],
    events: [
      { id: 2, at: "", time: "09:52", kind: "SELL", text: "RIVN stop hit, sold at 12.80", symbol_id: 4, strategy_id: null },
    ],
    ...over,
  };
}

const dashboard = {
  account: { total_cad: "51234.50", cad_cash: "1", usd_cash: "1", buying_power: { CAD: "1", USD: "1" }, fx_fees_cad: "0",
    change_pct: "2.47", today_change_cad: "0", since_start_cad: "1234.50", usd_cad: "1.37", stale_fx: false, auto_trade: false },
  gateway: null, ibkr_enabled: false, last_run: null, buy_signals: [], sell_signals: [], positions: [],
  pending_orders: [], recent_closed: [], plan_attention: [], plan_symbol_ids: [],
};

const chart = {
  day: "2026-11-23", open: "2026-11-23T14:30:00Z", close: "2026-11-23T21:00:00Z", now: "2026-11-23T14:33:00Z",
  points: ["25000.00", "25010.00", "24990.00", "25040.00"].map((v, i) => ({ t: `2026-11-23T14:3${i}:00Z`, value_cad: v })),
  marks: [{ t: "2026-11-23T14:31:00Z", side: "BUY", ticker: "AMD", shares: "60", price: "152.10", currency: "USD", result_pct: null, date: "2026-11-23" }],
};

const positions = {
  kind: "DAY", start: "2026-11-23", end: "2026-11-23",
  positions: [{
    position_id: 5, symbol_id: 4, ticker: "RIVN", currency: "USD", open: false, bought_at: "2026-11-23T09:45:00", bought_date: "2026-11-23",
    sold_at: "2026-11-23T09:52:00", sold_date: "2026-11-23", group: "2026-11-23", held_days: 0, held_minutes: 7, shares: "10",
    buy_price: "13.05", sell_price: "12.80", cost_cad: "180.00", result_cad: "-3.45", result_pct: "-1.92", exit: "STOP",
  }],
};

const statOf = (label: string) => screen.getAllByText(label).map((e) => e.closest(".stat")).find(Boolean) as HTMLElement;

function setup(payload: DayLive = live(), dash: typeof dashboard = dashboard) {
  const calls: { url: string; method?: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method });
    if (url === "/api/accounts") return ok(accounts);
    if (url === "/api/accounts/7/dashboard") return ok(dash);
    if (url === "/api/day/accounts/7/orders/3" && init?.method === "DELETE") return new Response(null, { status: 204 });
    if (url.startsWith("/api/accounts/7/history")) return ok([]);
    if (url === "/api/day/accounts/7/live") return ok(payload);
    if (url === "/api/day/accounts/7/chart") return ok(chart);
    if (url.startsWith("/api/accounts/7/positions")) return ok(positions);
    if (url.startsWith("/api/accounts/7/scan")) return ok({ date: "2026-11-23", state: "OFF", scanned_at: null, sources: [], markets: [], top_n: 10, failed: [], picks: [], buy_signals: 0 });
    if (url === "/api/day/accounts/7/positions/11/sell") return ok({ id: 9 }, 201);
    if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/a/7"]}>
        <Routes><Route path="/a/:accountId" element={<Home />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

// Pin the clock to a closed-market instant (Sun) so the price line never depends on the real time.
beforeEach(() => {
  localStorage.clear();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-22T15:00:00Z"));
});
afterEach(() => { vi.useRealTimers(); });

describe("DayHome", () => {
  it("renders a day account on /a/:id with its value, today's P&L, strip, and the Open, Trades and Activity tabs", async () => {
    setup();
    expect(await screen.findByRole("heading", { name: /Day Test/ })).toBeInTheDocument();
    expect(await screen.findByText("$51,234.50")).toBeInTheDocument();
    expect(await screen.findByText(/\+\$212.40 today/)).toBeInTheDocument();
    expect(screen.getByText("Daily loss limit")).toBeInTheDocument();
    expect(statOf("Daily loss limit")).toHaveTextContent("$0.00 / $500.00");
    expect(statOf("Trades")).toHaveTextContent("4 / 10");
    expect(screen.queryByText("Flatten at close")).toBeInTheDocument();
    // Nothing waits (no orders, no limit reached), so it opens on Open.
    expect(await screen.findByRole("tab", { name: /^Open 2/ })).toHaveAttribute("aria-selected", "true");
    const amd = await screen.findByRole("row", { name: /AMD ORB \+ VWAP/ });
    expect(within(amd).getByRole("img", { name: /67% of the way/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /^Trades/ }));
    const trades = await screen.findByRole("region", { name: "Trades" });
    expect(within(trades).getByRole("button", { name: "Today" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(trades).getByRole("tab", { name: "All trades" }));
    const rivn = within(trades).getByRole("row", { name: /RIVN/ });
    expect(within(rivn).getByText("Stop")).toHaveClass("tag");
    expect(rivn).toHaveTextContent("09:45");
    await userEvent.click(screen.getByRole("tab", { name: /^Activity/ }));
    const log = screen.getByRole("complementary", { name: "What happened" });
    expect(within(log).getByText("RIVN stop hit, sold at 12.80")).toBeInTheDocument();
  });

  it("opens on Next up with the limits that stop new buys and the pending orders, which can be cancelled", async () => {
    const order = { id: 3, account_id: 7, strategy_id: 2, symbol_id: 4, ticker: "RIVN", currency: "USD", side: "BUY", shares: "200",
      order_type: "MARKET", limit_price: null, tif: "DAY", stop_mode: "PCT", stop_value: null, position_id: null, signal_id: null,
      fill_on: "", status: "PENDING", note: "", created_at: "" };
    const calls = setup(live({ limits: { daily_loss: { used: "420.00", limit: "500.00" }, trades: { used: 4, limit: 10 }, open: { used: 5, limit: 5 } } }),
      { ...dashboard, pending_orders: [order] } as never);
    expect(await screen.findByRole("tab", { name: /^Next up 3/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Daily loss is at $420.00 of $500.00")).toBeInTheDocument();
    expect(screen.getByText("Open positions at the limit (5 of 5): no new buys until one closes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel order RIVN" }));
    await waitFor(() => expect(calls).toContainEqual({ url: "/api/day/accounts/7/orders/3", method: "DELETE" }));
  });

  it("labels pending short and cover orders by their side", async () => {
    const order = (id: number, ticker: string, side: string) => ({ id, account_id: 7, strategy_id: 2, symbol_id: id, ticker, currency: "USD", side,
      shares: "35", order_type: "MARKET", limit_price: null, tif: "DAY", stop_mode: "PCT", stop_value: null, position_id: null, signal_id: null,
      fill_on: "", status: "PENDING", note: "", created_at: "" });
    setup(live(), { ...dashboard, pending_orders: [order(3, "AMD", "SHORT"), order(4, "TSLA", "COVER")] } as never);
    const orders = await screen.findByLabelText("Open orders");
    expect(within(orders).getByText(/· Short 35/)).toBeInTheDocument();
    expect(within(orders).getByText(/· Cover 35/)).toBeInTheDocument();
    expect(within(orders).queryByText(/Sell/)).toBeNull();
  });

  it("tags short and cover lines in the log", async () => {
    setup(live({ events: [
      { id: 5, at: "", time: "10:02", kind: "COVER", text: "Covered AMD 35 @ 139.34", symbol_id: 1, strategy_id: null },
      { id: 4, at: "", time: "09:41", kind: "SHORT", text: "Shorted AMD 35 @ 142.18, stop 143.60", symbol_id: 1, strategy_id: null },
    ] }));
    await userEvent.click(await screen.findByRole("tab", { name: /^Activity/ }));
    const feed = await screen.findByRole("complementary", { name: "What happened" });
    expect(within(feed).getByText(/Covered AMD 35/)).toBeInTheDocument();
    expect(within(feed).getByText(/Shorted AMD 35/)).toBeInTheDocument();
    expect(within(feed).getAllByText("Short")).toHaveLength(2);
  });

  it("shows the price line as the subtitle", async () => {
    setup();
    expect(await screen.findByText("Prices as of 14:59 (15 min delayed) from Yahoo (stand-in)")).toBeInTheDocument();
  });

  it("charts today (1D) by default with the replay's trade markers; 1W shows the daily history", async () => {
    const calls = setup();
    await screen.findByRole("heading", { name: /Day Test/ });
    expect(screen.getByRole("button", { name: "1D" })).toHaveAttribute("aria-pressed", "true");
    const svg = await screen.findByRole("img", { name: /Account value today/ });
    expect(svg.querySelector("[data-mark=\"up\"] title")).toHaveTextContent("Buy AMD 60 sh at US$152.10");
    expect(svg.querySelector(".lc-base")).not.toBeNull();
    expect(calls.map((c) => c.url)).not.toContain("/api/accounts/7/history?range=1W");
    await userEvent.click(screen.getByRole("button", { name: "1W" }));
    await waitFor(() => expect(calls.map((c) => c.url)).toContain("/api/accounts/7/history?range=1W"));
  });

  it("shows cash per currency, CAD first", async () => {
    setup();
    await screen.findByText("Cash");
    expect(statOf("Cash")).toHaveTextContent("$38,120.00");
    expect(statOf("Cash")).toHaveTextContent("US$1,000.00");
  });

  it("shows the log in the Activity tab, with a link to the full activity", async () => {
    setup();
    await userEvent.click(await screen.findByRole("tab", { name: /^Activity/ }));
    expect(screen.getByRole("link", { name: "Full activity" })).toHaveAttribute("href", "/a/7/activity");
    const log = await screen.findByRole("complementary", { name: "What happened" });
    expect(within(log).getByText("09:52")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide log" })).not.toBeInTheDocument();
  });

  it("tags the title Market closed outside market hours", async () => {
    setup();
    expect(await screen.findByRole("heading", { name: /Day Test/ })).toHaveTextContent("Market closed");
  });

  it("tags the title Market open during market hours", async () => {
    vi.setSystemTime(new Date("2026-11-23T16:00:00Z")); // Mon 11:00 Toronto
    setup();
    expect(await screen.findByRole("heading", { name: /Day Test/ })).toHaveTextContent("Market open");
  });

  it("draws a meter under the Trades limit", async () => {
    setup();
    await screen.findAllByText("Trades");
    expect(statOf("Trades").querySelector(".meter")).not.toBeNull();
    expect(statOf("Cash").querySelector(".meter")).toBeNull();
  });

  it("says what comes next with no positions and points to the header search to buy", async () => {
    setup(live({ positions: [] }));
    expect(await screen.findByText("No open positions")).toBeInTheDocument();
    const empty = screen.getByText("No open positions").closest(".empty") as HTMLElement;
    expect(within(empty).getByText(/search for a stock at the top/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buy" })).not.toBeInTheDocument();
  });

  it("shows data warnings in the log as warnings", async () => {
    setup(live({ events: [
      { id: 3, at: "", time: "09:53", kind: "DATA", text: "IBKR did not answer in time. Using Yahoo.", symbol_id: null, strategy_id: null },
      { id: 2, at: "", time: "09:52", kind: "SELL", text: "RIVN stop hit, sold at 12.80 -US$62.50", symbol_id: 4, strategy_id: null },
    ] }));
    await userEvent.click(await screen.findByRole("tab", { name: /^Activity/ }));
    expect(await screen.findByText("IBKR did not answer in time. Using Yahoo.")).toHaveClass("wn");
    expect(screen.getByText("-US$62.50")).toHaveClass("dn");
  });

  it("Sell now calls the endpoint", async () => {
    const calls = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Sell now AMD" }));
    await waitFor(() => expect(calls).toContainEqual({ url: "/api/day/accounts/7/positions/11/sell", method: "POST" }));
  });

  it("starts refetching once the market opens, even if the page was opened before", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(new Date("2026-11-23T14:29:30Z")); // Mon 09:29:30 Toronto
    const calls = setup();
    const lives = () => calls.filter((c) => c.url.endsWith("/live")).length;
    expect(await screen.findByText(/Prices as of 14:59/)).toBeInTheDocument();
    expect(lives()).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(lives()).toBeGreaterThan(1);
  });
});

describe("day log styles", () => {
  it("colours amounts and warnings inside the feed", () => {
    expect(css).toMatch(/\.feed \.up \{ color: var\(--up\)/);
    expect(css).toMatch(/\.feed \.dn \{ color: var\(--down\)/);
    expect(css).toMatch(/\.feed \.wn[^{]*\{ color: var\(--warn\)/);
  });
});

describe("marketOpen", () => {
  it("is Toronto weekdays 09:30 to 16:30", () => {
    expect(marketOpen(new Date("2026-11-23T15:00:00Z"))).toBe(true);
    expect(marketOpen(new Date("2026-11-23T14:00:00Z"))).toBe(false);
    expect(marketOpen(new Date("2026-11-23T22:00:00Z"))).toBe(false);
    expect(marketOpen(new Date("2026-11-22T15:00:00Z"))).toBe(false);
  });
});
