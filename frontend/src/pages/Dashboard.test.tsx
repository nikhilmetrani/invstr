import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Dashboard from "./Dashboard";
import type { Dashboard as DashboardData, SignalRow } from "../api";

const sig = (over: Partial<SignalRow> = {}): SignalRow => ({
  id: 1, run_date: "2026-11-20", strategy_id: 1, strategy_name: "RSI 30/70",
  symbol_id: 1, ticker: "AMD", currency: "USD", side: "BUY", close: "118.4000",
  indicator_value: 27.1, rank_score: 0.8, late: false, status: "NEW", position_id: null,
  fundable: true, cost_cad: "10110.00", run_days_ago: 0, unfundable_reason: null,
  sizing: { shares: 61, stop_price: "106.5600", max_loss_cad: "1000.00", cap_cad: "10000.00",
    by_risk: 61, by_cap: 61, limited_by: "risk", cost_cad: "10110.0000" },
  ...over,
});

const base = (over: Partial<DashboardData> = {}): DashboardData => ({
  account: { total_cad: "104320.00", cad_cash: "61880.00", usd_cash: "5.00", change_pct: "4.30",
    open_count: 4, usd_cad: "1.4000", stale_fx: false },
  gateway: { connected: true, checked_at: "2026-11-21T10:00:00Z", last_connected_at: null,
    relogin_due_at: "2026-11-24T10:00:00Z", relogin_warning: false },
  ibkr_enabled: true,
  last_run: { id: 1, market_date: "2026-11-20", started_at: "2026-11-21T01:00:00Z",
    finished_at: "2026-11-21T01:05:00Z", status: "OK",
    sources: [{ symbol: "AMD", source: "yahoo" }], late: false, missing_symbols: [], message: "" },
  problems: [],
  buy_signals: [sig()],
  sell_signals: [],
  auto_closed: [],
  positions: [],
  pending_orders: [],
  ...over,
});

function mockFetch(data: DashboardData, actStatus = 200) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/dashboard") return new Response(JSON.stringify(data), { status: 200 });
    if (init?.method === "POST")
      return new Response(JSON.stringify(actStatus === 200 ? { id: 9 } : { detail: "signal is already ORDERED" }),
        { status: actStatus });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderDash() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><Dashboard /></MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

test("renders buy signal row and posts act on click", async () => {
  const fetchFn = mockFetch(base());
  renderDash();
  expect(await screen.findByText("AMD")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Paper buy" }));
  await waitFor(() => {
    const call = fetchFn.mock.calls.find(([, i]) => i?.method === "POST");
    expect(call?.[0]).toBe("/api/signals/1/act");
  });
});

test("adjust sends overrides as act body", async () => {
  const fetchFn = mockFetch(base());
  renderDash();
  await screen.findByText("AMD");
  await userEvent.click(screen.getByRole("button", { name: "adjust" }));
  await userEvent.type(screen.getByLabelText("Risk %"), "0.5");
  await userEvent.type(screen.getByLabelText("Concentration %"), "5");
  await userEvent.click(screen.getByRole("button", { name: "Paper buy" }));
  await waitFor(() => {
    const call = fetchFn.mock.calls.find(([, i]) => i?.method === "POST");
    expect(JSON.parse(call?.[1]?.body as string)).toEqual({ risk_pct: "0.5", concentration_pct: "5" });
  });
});

test("409 on act shows inline message", async () => {
  mockFetch(base(), 409);
  renderDash();
  await screen.findByText("AMD");
  await userEvent.click(screen.getByRole("button", { name: "Paper buy" }));
  expect(await screen.findByText(/already ORDERED/)).toBeInTheDocument();
});

test("unfundable signal is dimmed and labelled", async () => {
  mockFetch(base({ buy_signals: [sig({ fundable: false, unfundable_reason: "not enough cash" })] }));
  renderDash();
  expect(await screen.findByText("not enough cash")).toBeInTheDocument();
  expect(screen.getByText("AMD").closest("tr")).toHaveClass("dim");
});

test("late signal is tagged", async () => {
  mockFetch(base({ buy_signals: [sig({ late: true })] }));
  renderDash();
  expect(await screen.findByText("late · 2026-11-20")).toBeInTheDocument();
});

test("problem banner shows when problems non-empty", async () => {
  mockFetch(base({ problems: ["missed: 2026-11-20 not processed yet"] }));
  renderDash();
  const banner = await screen.findByRole("alert");
  expect(banner).toHaveTextContent("missed: 2026-11-20 not processed yet");
});

test("no banner when no problems", async () => {
  mockFetch(base());
  renderDash();
  await screen.findByText("AMD");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("relogin warning highlighted", async () => {
  const d = base();
  d.gateway = { ...d.gateway!, relogin_warning: true };
  mockFetch(d);
  renderDash();
  const el = await screen.findByTestId("gateway");
  expect(el).toHaveClass("warn");
});

test("null gateway is neutral not-checked", async () => {
  mockFetch(base({ gateway: null }));
  renderDash();
  expect(await screen.findByText(/not checked yet/)).toBeInTheDocument();
  expect(screen.getByTestId("gateway")).not.toHaveClass("warn");
});

test("yahoo-only mode says IB Gateway is not used", async () => {
  mockFetch(base({ gateway: null, ibkr_enabled: false }));
  renderDash();
  expect(await screen.findByText(/not used \(Yahoo data only\)/)).toBeInTheDocument();
  expect(screen.queryByText(/not checked yet/)).toBeNull();
});

test("hold hides a sell row locally", async () => {
  const sell = sig({ id: 2, side: "SELL", ticker: "MSFT", shares: 20, unrealized_pnl: "1240.00", position_id: 5, sizing: null });
  const fetchFn = mockFetch(base({ buy_signals: [], sell_signals: [sell] }));
  renderDash();
  expect(await screen.findByText("MSFT")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Hold" }));
  expect(screen.queryByText("MSFT")).toBeNull();
  expect(fetchFn.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);
});

test("pending orders can be cancelled", async () => {
  const order = { id: 3, strategy_id: 1, symbol_id: 1, ticker: "AAA", currency: "CAD" as const, side: "BUY" as const,
    position_id: null, signal_id: 1, risk_pct: null, concentration_pct: null, fill_on: "2026-11-23",
    status: "PENDING", note: "", created_at: "2026-11-21T10:00:00Z" };
  const fetchFn = mockFetch(base({ buy_signals: [], pending_orders: [order] }));
  renderDash();
  expect(await screen.findByText("2026-11-23")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => {
    const call = fetchFn.mock.calls.find(([, i]) => i?.method === "DELETE");
    expect(call?.[0]).toBe("/api/orders/3");
  });
});

test("auto-closed USD trade shows USD", async () => {
  const trade = { id: 5, position_id: 2, side: "SELL" as const, shares: 10, price: "54.0000",
    currency: "USD" as const, fill_date: "2026-11-19", reason: "STOP", commission: "0",
    realized_pnl: "-60.00", fx_rate: "1.4", ticker: "INTC" };
  mockFetch(base({ auto_closed: [trade] }));
  renderDash();
  const li = (await screen.findByText(/INTC stopped out/)).closest("li")!;
  expect(li).toHaveTextContent("$54.00 USD");
  expect(li).toHaveTextContent("-$60 USD");
  expect(li).not.toHaveTextContent("CAD");
});

test("late run and missing symbols are shown", async () => {
  const d = base();
  d.last_run = { ...d.last_run!, late: true, missing_symbols: ["XYZ", "ABC"] };
  mockFetch(d);
  renderDash();
  expect(await screen.findByText("late")).toBeInTheDocument();
  expect(screen.getByText("missing: XYZ, ABC")).toBeInTheDocument();
});

test("no late tag on a normal run", async () => {
  mockFetch(base());
  renderDash();
  await screen.findByText("AMD");
  expect(screen.queryByText("late")).toBeNull();
  expect(screen.queryByText(/missing:/)).toBeNull();
});

test("native-currency cells carry currency code", async () => {
  const sell = sig({ id: 2, side: "SELL", ticker: "MSFT", shares: 20, unrealized_pnl: "1240.00", sizing: null });
  const pos = { id: 5, strategy_id: 1, strategy_name: "RSI", symbol_id: 1, ticker: "MSFT", currency: "USD" as const,
    shares: 20, avg_cost: "300.0000", stop_price: "270.0000", opened_on: "2026-11-01",
    last_price: "310.0000", market_value: "6200.00", unrealized_pnl: "200.00" };
  mockFetch(base({ sell_signals: [sell], positions: [pos] }));
  renderDash();
  await screen.findByText("AMD");
  expect(screen.getByText("$118.40 USD")).toBeInTheDocument();
  expect(screen.getByText("$106.56 USD")).toBeInTheDocument();
  expect(screen.getByText("+$1,240 USD")).toBeInTheDocument();
  expect(screen.getByText("$300.00 USD")).toBeInTheDocument();
  expect(screen.getByText("$310.00 USD")).toBeInTheDocument();
  expect(screen.getByText("$270.00 USD")).toBeInTheDocument();
  expect(screen.getByText("+$200 USD")).toBeInTheDocument();
  expect(screen.getByText("$10,110 CAD")).toBeInTheDocument();
});

test("disconnected gateway is styled as error and shows last connected", async () => {
  const d = base();
  d.gateway = { ...d.gateway!, connected: false, last_connected_at: "2026-11-18T10:00:00Z" };
  mockFetch(d);
  renderDash();
  const el = await screen.findByTestId("gateway");
  expect(el).toHaveClass("bad");
  expect(el).toHaveTextContent("Disconnected");
  expect(el).toHaveTextContent(/last connected/);
});

test("skip 409 shows message and refetches", async () => {
  const fetchFn = mockFetch(base(), 409);
  renderDash();
  await screen.findByText("AMD");
  const count = () => fetchFn.mock.calls.filter(([u]) => u === "/api/dashboard").length;
  const before = count();
  await userEvent.click(screen.getByRole("button", { name: "Skip" }));
  expect(await screen.findByText(/already ORDERED/)).toBeInTheDocument();
  await waitFor(() => expect(count()).toBeGreaterThan(before));
});

test("header names the latest run date", async () => {
  mockFetch(base());
  renderDash();
  expect(await screen.findByText(/Latest run: 2026-11-20/)).toBeInTheDocument();
  expect(screen.queryByText(/Signals from/)).toBeNull();
});

test("signal from the latest run is labelled today's close", async () => {
  mockFetch(base());
  renderDash();
  const row = (await screen.findByText("AMD")).closest("tr")!;
  expect(row).toHaveTextContent("today's close");
});

test("older signals show their date and age, buy and sell", async () => {
  const sell = sig({ id: 2, side: "SELL", ticker: "MSFT", shares: 20, unrealized_pnl: "1240.00",
    position_id: 5, sizing: null, run_date: "2026-11-19", run_days_ago: 1 });
  mockFetch(base({
    last_run: { ...base().last_run!, market_date: "2026-11-24" },
    buy_signals: [sig({ run_date: "2026-11-20", run_days_ago: 2 })],
    sell_signals: [sell],
  }));
  renderDash();
  const buy = (await screen.findByText("AMD")).closest("tr")!;
  expect(buy).toHaveTextContent("2026-11-20 · 2 trading days ago");
  expect(buy).not.toHaveTextContent("today's close");
  expect(screen.getByText("MSFT").closest("tr")).toHaveTextContent("2026-11-19 · 1 trading day ago");
});

test("signal blocked by risk limits says so, not cash", async () => {
  mockFetch(base({ buy_signals: [sig({ fundable: false, unfundable_reason: "no room under risk limits" })] }));
  renderDash();
  expect(await screen.findByText("no room under risk limits")).toBeInTheDocument();
  expect(screen.queryByText("not enough cash")).toBeNull();
  expect(screen.getByText("AMD").closest("tr")).toHaveClass("dim");
});
