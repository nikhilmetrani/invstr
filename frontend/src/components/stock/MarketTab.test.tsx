import { render, screen, waitFor, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import MarketTab from "./MarketTab";

const ok = (data: unknown) => new Response(JSON.stringify({ status: "ok", fetched_at: "2026-11-26T12:00:00Z", data }), { status: 200 });
const loading = () => new Response(JSON.stringify({ status: "loading" }), { status: 202 });
const analysts = { count: 54, mean: 1.8, consensus: "Buy", buckets: { strong_buy: 22, buy: 26, hold: 5, sell: 1, strong_sell: 0 },
  target: { low: 130, mean: 215, high: 260 },
  changes: [{ firm: "Citi", action: "up", from_grade: "Neutral", to_grade: "Buy", date: "2026-11-20" },
    { firm: "UBS", action: "down", from_grade: "Buy", to_grade: "Hold", date: "2026-11-19" }] };
const news = [{ title: "Chips surge", publisher: "Reuters", url: "https://x.test/a", published_at: new Date(Date.now() - 3600_000 * 3).toISOString() }];
const rel = [{ ticker: "AMD", currency: "USD", exchange: "NASDAQ", name: "", price: 120.5, change_pct: 1.2, spark: [1, 2, 3] }];

function setup(handler: (part: string) => Response) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/symbols" && init?.method === "POST") return new Response(JSON.stringify({ id: 99, ticker: "AMD" }), { status: 200 });
    const m = /part=(\w+)/.exec(url);
    return handler(m![1]);
  });
  vi.stubGlobal("fetch", fn);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/stocks/7"]}><Routes>
    <Route path="/stocks/:id" element={<MarketTab symbolId={7} price="149.30" currency="USD" />} />
    <Route path="/stocks/AMD" element={<p>AMD page</p>} />
  </Routes></MemoryRouter></QueryClientProvider>);
  return fn;
}

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("MarketTab", () => {
  it("shows skeletons then the data", async () => {
    setup((p) => (p === "analysts" ? ok(analysts) : p === "news" ? ok(news) : ok(rel)));
    expect(screen.getAllByRole("status").length).toBeGreaterThan(0);
    expect(await screen.findByRole("img", { name: "Ratings: 22 strong buy, 26 buy, 5 hold, 1 sell, 0 strong sell" })).toBeInTheDocument();
    expect(screen.getByText(/\+44% from now/)).toBeInTheDocument();
    expect(screen.getByText("Upgrade")).toBeInTheDocument();
    expect(screen.getByText("Downgrade")).toBeInTheDocument();
    expect(screen.getByText(/54 analysts · Yahoo/)).toBeInTheDocument();
  });

  it("opens news in a new tab safely", async () => {
    setup((p) => (p === "analysts" ? ok(analysts) : p === "news" ? ok(news) : ok([])));
    const a = await screen.findByRole("link", { name: "Chips surge" });
    expect(a).toHaveAttribute("href", "https://x.test/a");
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText(/Reuters · 3 h ago/)).toBeInTheDocument();
  });

  it("upserts a related stock and opens its page on click", async () => {
    const fn = setup((p) => (p === "related" ? ok(rel) : ok(p === "news" ? [] : { ...analysts, count: 0 })));
    await userEvent.click(await screen.findByRole("button", { name: /AMD/ }));
    expect(await screen.findByText("AMD page")).toBeInTheDocument();
    const call = fn.mock.calls.find(([u]) => u === "/api/symbols")!;
    expect(JSON.parse((call[1] as RequestInit).body as string)).toMatchObject({ ticker: "AMD", currency: "USD", exchange: "NASDAQ" });
  });

  it("shows empty copy and hides Related when Yahoo is unavailable", async () => {
    setup((p) => (p === "related" ? new Response(JSON.stringify({ status: "unavailable" })) : ok(p === "news" ? [] : { ...analysts, count: 0 })));
    expect(await screen.findByText("No analyst coverage on Yahoo.")).toBeInTheDocument();
    expect(screen.getByText("No recent headlines.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Related companies")).not.toBeInTheDocument());
  });

  it("gives up after 30 s of loading and hides Related", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setup((p) => (p === "related" ? loading() : ok(p === "news" ? [] : { ...analysts, count: 0 })));
    await screen.findByText("No recent headlines.");
    expect(screen.getAllByRole("status").length).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(31_000); });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByText("Related companies")).not.toBeInTheDocument();
  });

  it("skips the now marker and the from-now text when the price is unknown", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const part = /part=(\w+)/.exec(url)![1];
      return part === "analysts" ? ok(analysts) : ok([]);
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><MemoryRouter><MarketTab symbolId={7} price="" currency="USD" /></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByText(/Target US\$130\.00 – US\$260\.00 · mean US\$215\.00$/)).toBeInTheDocument();
    expect(screen.queryByText(/from now/)).toBeNull();
    expect(document.querySelector(".target-mark.now")).toBeNull();
  });

  it("drops unsafe news links and guards invalid dates", async () => {
    setup((p) => (p === "analysts" ? ok({ ...analysts, count: 0 }) : p === "news"
      ? ok([{ title: "Bad", publisher: null, url: "javascript:alert(1)", published_at: "nope" }]) : ok([])));
    expect(await screen.findByText("Bad")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Bad" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/NaN/);
  });

  it("shows an error line when a related stock can't be opened, and ignores double clicks while busy", async () => {
    let release!: () => void;
    const fn = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/symbols" && init?.method === "POST") {
        await new Promise<void>((r) => { release = r; });
        return new Response(JSON.stringify({ detail: "no" }), { status: 500 });
      }
      const part = /part=(\w+)/.exec(url)![1];
      return part === "related" ? ok(rel) : ok(part === "news" ? [] : { ...analysts, count: 0 });
    });
    vi.stubGlobal("fetch", fn);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><MemoryRouter><MarketTab symbolId={7} price="149.30" currency="USD" /></MemoryRouter></QueryClientProvider>);
    const card = await screen.findByRole("button", { name: /AMD/ });
    await userEvent.click(card);
    expect(card).toBeDisabled();
    await userEvent.click(card);
    release();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not open AMD");
    expect(fn.mock.calls.filter(([u]) => u === "/api/symbols")).toHaveLength(1);
  });

  it("stops polling once it has given up", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fn = setup((p) => (p === "related" ? loading() : ok(p === "news" ? [] : { ...analysts, count: 0 })));
    await screen.findByText("No recent headlines.");
    await act(async () => { await vi.advanceTimersByTimeAsync(34_000); });
    const n = fn.mock.calls.filter(([u]) => String(u).includes("part=related")).length;
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
    expect(fn.mock.calls.filter(([u]) => String(u).includes("part=related")).length).toBe(n);
  });
});
