import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Account from "./Account";

vi.mock("lightweight-charts", () => ({
  createChart: () => ({
    addSeries: () => ({ setData: () => {} }),
    timeScale: () => ({ fitContent: () => {} }),
    remove: () => {},
  }),
  LineSeries: {},
}));

const account = {
  cad_cash: "61880.00", usd_cash: "5.00", holdings_cad: "42440.00", total_cad: "104320.00",
  usd_cad: "1.4000", stale_fx: false, fx_charges_total: "75.00",
  positions: {
    CAD: [],
    USD: [{ id: 7, strategy_id: 1, strategy_name: "RSI 30/70", symbol_id: 3, ticker: "AMD",
      currency: "USD", shares: 61, avg_cost: "118.40", stop_price: "106.56", opened_on: "2026-11-01",
      last_price: "120.00", market_value: "7320.00", unrealized_pnl: "97.60" }],
  },
};
const ledger = [
  { type: "cash", id: 1, date: "2026-11-20", currency: "CAD", amount: "-75.00", kind: "FX_CHARGE", trade_id: null, note: "FX charge" },
  { type: "cash", id: 2, date: "2026-11-19", currency: "CAD", amount: "5000.00", kind: "DEPOSIT", trade_id: null, note: "Deposit" },
];

function mockFetch(over: Record<string, Response> = {}) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (init?.method === "POST" && over[url]) return over[url].clone();
    if (url.startsWith("/api/symbols/search"))
      return ok([{ ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1 }]);
    if (url === "/api/symbols" && init?.method === "POST") return ok({ id: 3, ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1, name: "AMD" }, 201);
    if (init?.method === "POST") return ok({});
    if (url === "/api/account") return ok(account);
    if (url === "/api/account/ledger") return ok(ledger);
    if (url === "/api/account/history") return ok([{ date: "2026-11-19", total_cad: "100000", net_deposits_cad: "100000" }]);
    if (url === "/api/watchlists") return ok([]);
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderAccount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><Account /></QueryClientProvider>);
}

describe("Account", () => {
  it("shows CAD and USD cash separately and an FX_CHARGE ledger row", async () => {
    mockFetch();
    renderAccount();
    expect(await screen.findByText("CAD cash")).toBeInTheDocument();
    expect(screen.getByText("USD cash")).toBeInTheDocument();
    const row = (await screen.findByText("FX_CHARGE")).closest("tr")!;
    expect(within(row).getByText("FX charge")).toBeInTheDocument();
    expect(screen.getByText(/FX charges paid to date/)).toBeInTheDocument();
    expect(screen.getByText("AMD")).toBeInTheDocument();
  });

  it("posts a deposit as {amount_cad}", async () => {
    const fn = mockFetch();
    renderAccount();
    await userEvent.type(await screen.findByLabelText("Deposit amount (CAD)"), "5000");
    await userEvent.click(screen.getByRole("button", { name: "Deposit" }));
    await waitFor(() => {
      const call = fn.mock.calls.find(([u, i]) => u === "/api/account/deposit" && i?.method === "POST");
      expect(call).toBeTruthy();
      expect(JSON.parse(call![1]!.body as string)).toEqual({ amount_cad: "5000" });
    });
  });

  it("sells a position via a manual order", async () => {
    const fn = mockFetch();
    renderAccount();
    await userEvent.click(await screen.findByRole("button", { name: "Sell" }));
    await waitFor(() => {
      const call = fn.mock.calls.find(([u, i]) => u === "/api/orders" && i?.method === "POST");
      expect(JSON.parse(call![1]!.body as string)).toEqual({ symbol_id: 3, side: "SELL", position_id: 7 });
    });
  });

  async function searchAndBuy() {
    await userEvent.type(await screen.findByLabelText("Buy symbol search"), "AMD");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(await screen.findByRole("button", { name: "Buy" }));
  }

  it("buys manually: symbols then orders, no watchlist call", async () => {
    const fn = mockFetch();
    renderAccount();
    await searchAndBuy();
    await waitFor(() => {
      const order = fn.mock.calls.find(([u, i]) => u === "/api/orders" && i?.method === "POST");
      expect(JSON.parse(order![1]!.body as string)).toEqual({ symbol_id: 3, side: "BUY" });
    });
    const posts = fn.mock.calls.filter(([, i]) => i?.method === "POST").map(([u]) => u);
    expect(posts).toEqual(["/api/symbols", "/api/orders"]);
    expect(fn.mock.calls.some(([u]) => String(u).includes("watchlists"))).toBe(false);
  });

  it("shows a 409 duplicate buy inline", async () => {
    mockFetch({ "/api/orders": new Response(JSON.stringify({ detail: "order already pending" }), { status: 409 }) });
    renderAccount();
    await searchAndBuy();
    expect(await screen.findByText("order already pending")).toBeInTheDocument();
  });

  it("shows a 422 buy error inline", async () => {
    mockFetch({ "/api/orders": new Response(JSON.stringify({ detail: "not enough cash" }), { status: 422 }) });
    renderAccount();
    await searchAndBuy();
    expect(await screen.findByText("not enough cash")).toBeInTheDocument();
  });

  it("converts with the right body and refetches the account", async () => {
    const fn = mockFetch();
    renderAccount();
    await userEvent.type(await screen.findByLabelText("Convert amount"), "1000");
    const accountCalls = () => fn.mock.calls.filter(([u]) => u === "/api/account").length;
    const before = accountCalls();
    await userEvent.click(screen.getByRole("button", { name: "Convert" }));
    await waitFor(() => {
      const call = fn.mock.calls.find(([u, i]) => u === "/api/account/convert" && i?.method === "POST");
      expect(JSON.parse(call![1]!.body as string)).toEqual({ from_ccy: "CAD", to_ccy: "USD", amount: "1000", amount_is: "from" });
    });
    await waitFor(() => expect(accountCalls()).toBeGreaterThan(before));
  });
});
