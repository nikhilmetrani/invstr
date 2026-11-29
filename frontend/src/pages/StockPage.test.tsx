import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import StockPage from "./StockPage";
import PriceBlock from "../components/stock/PriceBlock";
import type { StockQuote } from "../api";

const NOON_THU = new Date("2026-11-26T18:00:00Z");

const quote = (over: Partial<StockQuote> = {}): StockQuote => ({
  price: "149.30", price_kind: "close", price_at: null, prev_close: "155.36", change_pct: -3.9, currency: "USD",
  market_open: false, extended: null, market_state: "CLOSED", close_at: "2026-11-26", ...over,
});

const nulls = { open: null, prev_close: null, day_low: null, day_high: null, low_52w: null, high_52w: null, pos_52w: null,
  volume: null, avg_volume_20: null, volume_ratio: null, sma50: null, sma200: null, rsi14: null, volatility20: null,
  above_sma50: null, above_sma200: null };

function summary(over: Record<string, unknown> = {}) {
  return {
    symbol: { id: 7, ticker: "NVDA", name: "NVIDIA Corporation", exchange: "NASDAQ", currency: "USD", yahoo: "NVDA", slug: "NVDA" },
    quote: quote(), key_numbers: nulls,
    watchlists: [{ id: 1, name: "Tech", member: true }, { id: 2, name: "Spare", member: false }],
    scan_markets: ["US"], account: { id: 1, kind: "INVESTING" }, positions: [], held_elsewhere: [], plan: null,
    strategies: [], hints: { signal: null, held: false, stance: null, earnings_in_days: null, news_24h: null },
    ...over,
  };
}

function mockFetch(sum: unknown = summary(), status = 200, shortEnabled = false, kind = "INVESTING") {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, st = 200) => new Response(JSON.stringify(b), { status: st });
    if (url === "/api/accounts/1/settings") return ok({ short_enabled: shortEnabled });
    if (url === "/api/accounts") return ok([{ id: 1, name: "Main", platform: "x", total_cad: "1000", change_pct: null, kind }]);
    if (url === "/api/stocks/resolve/NVDA") return ok({ id: 7, ticker: "NVDA", currency: "USD", exchange: "NASDAQ", slug: "NVDA" });
    if (url.startsWith("/api/stocks/resolve/")) return ok({ detail: "unknown stock" }, 404);
    if (url.startsWith("/api/stocks/7?")) return ok(sum, status);
    if (url.startsWith("/api/stocks/")) return ok({ detail: "unknown stock or account" }, 404);
    if (url === "/api/watchlists/2/items" && init?.method === "POST") return ok({ id: 2, name: "Spare", items: [] }, 201);
    if (url === "/api/watchlists/1/items/7" && init?.method === "DELETE") return ok({ id: 1, name: "Tech", items: [] });
    if (url.startsWith("/api/research/request")) return ok({ text: "Research NVDA" });
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

const fetchCalled = (u: string) => vi.mocked(fetch).mock.calls.some(([x]) => x === u);

function Where() { return <p data-testid="where">{useLocation().pathname}</p>; }

function renderPage(slug: string | number = "NVDA") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/stocks/${slug}`]}>
        <Routes><Route path="/stocks/:slug" element={<><StockPage /><Where /></>} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const heldPos = (id: number) => ({ id, source: "APP", strategy_id: null, strategy_name: null, symbol_id: 7, ticker: "NVDA",
  currency: "USD", exchange: "NASDAQ", shares: "10", avg_cost: "100", stop_price: null, opened_on: "2026-11-01",
  last_price: "149.30", market_value: "1493", unrealized_pnl: "493" });

describe("StockPage", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("with no account, offers Create an account at /accounts/new", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/accounts") return new Response("[]");
      if (url === "/api/stocks/resolve/NVDA") return new Response(JSON.stringify({ id: 7, ticker: "NVDA", currency: "USD", exchange: "NASDAQ", slug: "NVDA" }));
      return new Response("{}", { status: 404 });
    }));
    renderPage("NVDA");
    expect(await screen.findByRole("link", { name: "Create an account" })).toHaveAttribute("href", "/accounts/new");
  });

  it("resolves the slug to the stock", async () => {
    const fn = mockFetch();
    renderPage("NVDA");
    expect(await screen.findByRole("heading", { name: "NVDA" })).toBeInTheDocument();
    expect(fn.mock.calls.some(([u]) => u === "/api/stocks/resolve/NVDA")).toBe(true);
    expect(screen.getByTestId("where")).toHaveTextContent("/stocks/NVDA");
  });

  it("a lowercase slug is replaced with the canonical one", async () => {
    const fn = mockFetch();
    const base = fn.getMockImplementation()!;
    fn.mockImplementation(async (url: string, init?: RequestInit) =>
      url === "/api/stocks/resolve/nvda" ? base("/api/stocks/resolve/NVDA", init) : base(url, init));
    renderPage("nvda");
    expect(await screen.findByRole("heading", { name: "NVDA" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/stocks/NVDA"));
  });

  it("an old numeric link loads by id and is replaced with the slug", async () => {
    mockFetch();
    renderPage(7);
    expect(await screen.findByRole("heading", { name: "NVDA" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/stocks/NVDA"));
  });

  it("an unknown slug offers to look it up: one match upserts and opens it", async () => {
    const fn = mockFetch();
    const base = fn.getMockImplementation()!;
    fn.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/api/symbols/search")) return new Response(JSON.stringify([{ ticker: "ZZZ", currency: "USD", exchange: "NYSE", con_id: null }]), { status: 200 });
      if (url === "/api/symbols" && init?.method === "POST") return new Response(JSON.stringify({ id: 9, ticker: "ZZZ", currency: "USD", exchange: "NYSE", con_id: null, name: "", slug: "ZZZ" }), { status: 201 });
      return base(url, init);
    });
    renderPage("ZZZ");
    expect(await screen.findByText("invstr doesn't know ZZZ yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Look it up" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/stocks/ZZZ"));
  });

  it("an unknown slug with no single match focuses the header search with the text", async () => {
    const fn = mockFetch();
    const base = fn.getMockImplementation()!;
    fn.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/api/symbols/search")) return new Response("[]", { status: 200 });
      return base(url, init);
    });
    const heard: string[] = [];
    window.addEventListener("invstr:search", (e) => heard.push(String((e as CustomEvent).detail)));
    renderPage("ZZZ");
    await userEvent.click(await screen.findByRole("button", { name: "Look it up" }));
    await waitFor(() => expect(heard).toEqual(["ZZZ"]));
  });

  it("shows the ticker, tags, name and sub line", async () => {
    mockFetch(summary({ positions: [heldPos(3)], hints: { signal: null, held: true, stance: "BULLISH", earnings_in_days: null, news_24h: null } }));
    renderPage();
    expect(await screen.findByRole("heading", { name: "NVDA" })).toBeInTheDocument();
    expect(screen.getByText("NASDAQ · USD")).toBeInTheDocument();
    expect(within(screen.getByRole("tablist")).getByText("Held")).toBeInTheDocument();
    expect(screen.getAllByText("Held")).toHaveLength(2);
    expect(screen.getByText("Research · bullish")).toBeInTheDocument();
    expect(screen.getByText("NVIDIA Corporation")).toBeInTheDocument();
    expect(screen.getByText("on Tech watchlist · in today's US scan picks")).toBeInTheDocument();
  });

  it("hides a whitespace-only name", async () => {
    mockFetch(summary({ symbol: { id: 7, ticker: "NVDA", name: "   ", exchange: "NASDAQ", currency: "USD", yahoo: "NVDA", slug: "NVDA" } }));
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    expect(container.querySelector(".stock-name")).toBeNull();
  });

  it("hides Sell when the stock is not held and shows it when it is", async () => {
    mockFetch();
    const { unmount } = renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    expect(screen.getAllByRole("button", { name: "Buy" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Sell" })).not.toBeInTheDocument();
    unmount();
    mockFetch(summary({ positions: [heldPos(3)] }));
    renderPage();
    expect(await screen.findByRole("button", { name: "Sell" })).toBeInTheDocument();
  });

  it("on a phone: a bottom bar holds Buy and, when held, Sell; tabs sit in the scrolling section", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 699"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(summary({ positions: [heldPos(3)] }));
    renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    const bar = screen.getByRole("group", { name: "Trade" });
    expect(bar).toHaveClass("stock-bar");
    expect(within(bar).getByRole("button", { name: "Buy" })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Sell" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Buy" })).toHaveLength(1);
    expect(screen.getByRole("tablist", { name: "Stock sections" }).closest(".stock-tabs")).not.toBeNull();
    expect(screen.getByRole("tablist", { name: "Stock sections" })).toHaveClass("tabs-l");
  });

  it("on a phone without a holding: Buy only", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 699"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch();
    renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    const bar = screen.getByRole("group", { name: "Trade" });
    expect(within(bar).queryByRole("button", { name: "Sell" })).not.toBeInTheDocument();
  });

  it("stock bar offers Short", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 699"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(summary(), 200, true);
    renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    const bar = screen.getByRole("group", { name: "Trade" });
    expect(await within(bar).findByRole("button", { name: "Short" })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Buy" })).toBeInTheDocument();
    await userEvent.click(within(bar).getByRole("button", { name: "Short" }));
    const dlg = await screen.findByRole("dialog");
    expect(within(dlg).getByRole("button", { name: "Short" })).toHaveAttribute("aria-pressed", "true");
  });

  it("no Short while shorting is off or shares are held; Cover when a short is held", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 699"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(summary({ positions: [heldPos(3)] }), 200, true);
    const { unmount } = renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    let bar = screen.getByRole("group", { name: "Trade" });
    await within(bar).findByRole("button", { name: "Sell" });
    expect(within(bar).queryByRole("button", { name: "Short" })).toBeNull();
    unmount();
    mockFetch(summary({ positions: [{ ...heldPos(4), direction: "SHORT" }] }), 200, false);
    renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    bar = screen.getByRole("group", { name: "Trade" });
    expect(within(bar).getByRole("button", { name: "Cover" })).toBeInTheDocument();
    expect(within(bar).queryByRole("button", { name: "Sell" })).toBeNull();
    expect(within(bar).queryByRole("button", { name: "Buy" })).toBeNull();
  });

  it("on a DAY account, Short opens the bracket ticket on Short", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 699"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(summary({ account: { id: 1, kind: "DAY" } }), 200, true, "DAY");
    renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    const bar = screen.getByRole("group", { name: "Trade" });
    await userEvent.click(await within(bar).findByRole("button", { name: "Short" }));
    const dlg = await screen.findByRole("dialog", { name: "Short with a stop and target" });
    expect(await within(dlg).findByRole("button", { name: "Place short" })).toBeInTheDocument();
    expect(within(dlg).getByRole("button", { name: "Short" })).toHaveAttribute("aria-pressed", "true");
  });

  it("no trade bar when there is nothing to trade (a DAY short with shorting off)", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 699"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(summary({ account: { id: 1, kind: "DAY" }, positions: [{ ...heldPos(4), direction: "SHORT" }] }), 200, false, "DAY");
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    await waitFor(() => expect(fetchCalled("/api/accounts/1/settings")).toBe(true));
    expect(screen.queryByRole("group", { name: "Trade" })).toBeNull();
    expect(container.querySelector(".stock-page")).not.toHaveClass("has-bar");
  });

  it("leaves out the name line when the stored name is the ticker", async () => {
    mockFetch(summary({ symbol: { id: 7, ticker: "NVDA", name: "NVDA", exchange: "NASDAQ", currency: "USD", yahoo: "NVDA", slug: "NVDA" } }));
    renderPage();
    await screen.findByRole("heading", { name: "NVDA" });
    expect(document.querySelector(".stock-name")).toBeNull();
  });

  it("toggles watchlist membership from the menu", async () => {
    const fn = mockFetch();
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /^Watchlists/ }));
    const menu = within(screen.getByRole("listbox", { name: "Watchlists" }));
    expect(menu.getAllByRole("option")).toHaveLength(2);
    expect(menu.getByRole("option", { name: "Tech" })).toHaveAttribute("aria-selected", "true");
    expect(menu.getByRole("option", { name: "Spare" })).toHaveAttribute("aria-selected", "false");
    await userEvent.click(menu.getByRole("option", { name: "Spare" }));
    await waitFor(() => expect(screen.getByText("Saved")).toBeInTheDocument());
    await userEvent.click(menu.getByRole("option", { name: "Tech" }));
    await waitFor(() => expect(fn.mock.calls.some(([u, i]) => u === "/api/watchlists/1/items/7" && (i as RequestInit | undefined)?.method === "DELETE")).toBe(true));
    const calls = fn.mock.calls.map(([u, i]) => `${(i as RequestInit | undefined)?.method ?? "GET"} ${u}`);
    expect(calls).toContain("POST /api/watchlists/2/items");
    expect(calls).toContain("DELETE /api/watchlists/1/items/7");
  });

  it("links to Yahoo Finance in a new tab from the more menu", async () => {
    mockFetch();
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "More actions" }));
    const link = screen.getByRole("menuitem", { name: "Open on Yahoo Finance" });
    expect(link).toHaveAttribute("href", "https://finance.yahoo.com/quote/NVDA");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
  });

  it("shows the error notice with a way back for an unknown stock", async () => {
    mockFetch();
    renderPage(999);
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown stock");
    expect(screen.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/");
  });

  it("shows a dash for each key number with too little history", async () => {
    mockFetch();
    renderPage();
    const open = (await screen.findByText("Open")).closest(".stat") as HTMLElement;
    expect(within(open).getAllByText("—").length).toBeGreaterThan(0);
    const range = screen.getByText("52-week range").closest(".stat") as HTMLElement;
    expect(within(range).getByText("—")).toBeInTheDocument();
    expect(screen.getByText("Trend").closest(".stat")).toHaveTextContent("—");
  });

  it("fills the key numbers when there is history", async () => {
    mockFetch(summary({ key_numbers: { ...nulls, open: "150.00", prev_close: "155.36", day_low: "148.10", day_high: "151.00",
      low_52w: "86.60", high_52w: "1212.2", pos_52w: 0.5, volume: 1234567, volume_ratio: 1.4, rsi14: 41.2, volatility20: 38.5,
      above_sma50: false, above_sma200: true } }));
    renderPage();
    expect(await screen.findByText("1,234,567")).toBeInTheDocument();
    expect(screen.getByText("1.4× the 20-day average")).toBeInTheDocument();
    expect(screen.getByText("Prev close US$155.36")).toBeInTheDocument();
    expect(screen.getByText("148.10 – 151.00")).toBeInTheDocument();
    expect(screen.getByText("86.60 – 1,212.20")).toBeInTheDocument();
    expect(screen.getByText("Below SMA 50, above SMA 200")).toBeInTheDocument();
    expect(screen.getByText("RSI 14 41.2 · volatility 38.5%")).toBeInTheDocument();
  });
});

describe("PriceBlock", () => {
  it("live: price, change today and the time", () => {
    render(<PriceBlock now={NOON_THU} currency="USD"
      quote={quote({ market_state: "REGULAR", market_open: true, price_kind: "minute", price_at: "2026-11-26T19:32:00+00:00", close_at: "2026-11-25" })} />);
    expect(screen.getByText("US$149.30")).toBeInTheDocument();
    expect(screen.getByText(/▼ US\$6\.06 \(-3\.90%\) today/)).toBeInTheDocument();
    expect(screen.getByText("Live · 14:32")).toBeInTheDocument();
  });

  it("after hours: the close on top and the extended price from the close below", () => {
    render(<PriceBlock now={NOON_THU} currency="USD"
      quote={quote({ market_state: "POST", extended: { kind: "POST", price: "150.12", change: "0.82", change_pct: 0.55, at: "2026-11-26T19:42:00+00:00" } })} />);
    expect(screen.getByText("At close · 16:00")).toBeInTheDocument();
    expect(screen.getByText("US$150.12")).toBeInTheDocument();
    expect(screen.getByText("+US$0.82 (+0.55%)")).toBeInTheDocument();
    expect(screen.getByText("After hours · 14:42")).toBeInTheDocument();
  });

  it("pre-market line and a close dated when it is not today", () => {
    render(<PriceBlock now={NOON_THU} currency="USD"
      quote={quote({ market_state: "PRE", close_at: "2026-11-25",
        extended: { kind: "PRE", price: "151.02", change: "1.72", change_pct: 1.15, at: "2026-11-26T13:15:00+00:00" } })} />);
    expect(screen.getByText("At close · Nov 25, 16:00")).toBeInTheDocument();
    expect(screen.getByText("Pre-market · 08:15")).toBeInTheDocument();
  });

  it("closed or Canadian: the close only, no extended line", () => {
    render(<PriceBlock now={NOON_THU} currency="CAD" quote={quote({ currency: "CAD", price: "64.74", prev_close: "64.23", change_pct: 0.79 })} />);
    expect(screen.getByText("$64.74")).toBeInTheDocument();
    expect(screen.getByText("At close · 16:00")).toBeInTheDocument();
    expect(screen.queryByText(/After hours|Pre-market/)).not.toBeInTheDocument();
  });
});
