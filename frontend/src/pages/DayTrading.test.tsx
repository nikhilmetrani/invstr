import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import DayTrading, { DayRoot, marketOpen } from "./DayTrading";
import type { DayLive } from "../api";

const accounts = [
  { id: 1, name: "TFSA", platform: "", total_cad: "1", change_pct: null, kind: "INVESTING" },
  { id: 5, name: "ORB test", platform: "", total_cad: "1", change_pct: null, kind: "DAY" },
];

function live(over: Partial<DayLive> = {}): DayLive {
  return {
    as_of: "2026-11-23T15:50:00", as_of_local: "10:50", delayed: true, source: "yahoo", pnl_cad: "212.40",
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
    scan: [
      { market: "US", rank: 1, symbol_id: 1, ticker: "AMD", gap_pct: 4.2, rel_volume: 3.1, source: "yahoo", reason: "gapped up on news" },
      { market: "US", rank: 2, symbol_id: 3, ticker: "PLTR", gap_pct: -2.0, rel_volume: 2.5, source: "yahoo", reason: "heavy volume" },
    ],
    events: [
      { id: 2, at: "", time: "09:52", kind: "SELL", text: "RIVN stop hit, sold at 12.80", symbol_id: 4, strategy_id: null },
      { id: 1, at: "", time: "09:41", kind: "SELL", text: "PLTR target hit, sold at 24.85", symbol_id: 3, strategy_id: null },
    ],
    ...over,
  };
}

function setup(payload: DayLive = live(), path = "/day/5") {
  const calls: { url: string; method?: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method });
    if (url === "/api/accounts") return ok(accounts);
    if (url === "/api/day/accounts/5/live") return ok(payload);
    if (url === "/api/day/accounts/5/positions/11/sell") return ok({ id: 9 }, 201);
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/day" element={<DayRoot />} />
          <Route path="/day/:accountId" element={<DayTrading />} />
          <Route path="/accounts" element={<p>accounts page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

beforeEach(() => { localStorage.clear(); });
afterEach(() => { vi.useRealTimers(); });

describe("DayTrading", () => {
  it("shows the strip, delayed Yahoo note, positions, trades with reason tags", async () => {
    setup();
    expect(await screen.findByText(/Prices as of 10:50 \(15 min delayed\) from Yahoo \(stand-in\)/)).toBeInTheDocument();
    expect(screen.getByText("+$212")).toBeInTheDocument();
    expect(screen.getByText("4 / 10")).toBeInTheDocument();
    expect(screen.getByText("2 / 5")).toBeInTheDocument();
    expect(screen.getByText("$0 CAD / $500 CAD")).toBeInTheDocument();
    expect(screen.getByText("$38,120 CAD · $1,000 USD")).toBeInTheDocument();
    const amd = screen.getByRole("row", { name: /AMD ORB \+ VWAP/ });
    expect(within(amd).getByRole("img", { name: /67% of the way/ })).toBeInTheDocument();
    expect(within(amd).getByText("$150.80 → $154.70")).toBeInTheDocument();
    const shop = screen.getByRole("row", { name: /SHOP/ });
    expect(within(shop).queryByRole("img")).not.toBeInTheDocument();
    expect(within(shop).getByText("stop $97.40")).toBeInTheDocument();
    const rivn = screen.getByRole("row", { name: /RIVN/ });
    expect(within(rivn).getByText("stop")).toHaveClass("tag");
    expect(within(screen.getByRole("row", { name: /PLTR/ })).getByText("target")).toHaveClass("tag");
  });

  it("the log collapses and remembers", async () => {
    setup();
    const log = await screen.findByRole("complementary", { name: "What happened" });
    expect(within(log).getByText("RIVN stop hit, sold at 12.80")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide log" }));
    expect(localStorage.getItem("day.logOpen")).toBe("false");
    expect(log).toHaveClass("closed");
    expect(screen.getByRole("button", { name: "Show log" })).toHaveAttribute("aria-expanded", "false");
  });

  it("starts collapsed when remembered", async () => {
    localStorage.setItem("day.logOpen", "false");
    setup();
    expect(await screen.findByRole("complementary", { name: "What happened" })).toHaveClass("closed");
  });

  it("Sell now calls the endpoint", async () => {
    const calls = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Sell now AMD" }));
    await waitFor(() => expect(calls).toContainEqual({ url: "/api/day/accounts/5/positions/11/sell", method: "POST" }));
  });

  it("lists the scan with reasons", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: /see all and why/ }));
    expect(screen.getByText("gapped up on news")).toBeInTheDocument();
    expect(screen.getByText("3.1×")).toBeInTheDocument();
  });

  it("/day goes to the first DAY account", async () => {
    setup(live(), "/day");
    expect(await screen.findByText(/Prices as of/)).toBeInTheDocument();
  });

  it("/day explains when there is no DAY account", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([accounts[0]]), { status: 200 })));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/day"]}>
      <Routes><Route path="/day" element={<DayRoot />} /></Routes></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByText(/no day-trading account yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Accounts/ })).toHaveAttribute("href", "/accounts");
  });
});

describe("polling", () => {
  it("starts refetching once the market opens, even if the page was opened before", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(new Date("2026-11-23T14:29:30Z")); // Mon 09:29:30 Toronto
    const calls = setup();
    const lives = () => calls.filter((c) => c.url.endsWith("/live")).length;
    expect(await screen.findByText(/Prices as of 10:50/)).toBeInTheDocument();
    expect(screen.queryByText(/updates every minute/)).not.toBeInTheDocument();
    expect(lives()).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); }); // 09:30:30
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); }); // a poll
    expect(lives()).toBeGreaterThan(1);
    expect(screen.getByText(/updates every minute/)).toBeInTheDocument();
  });
});

describe("marketOpen", () => {
  it("is Toronto weekdays 09:30 to 16:30", () => {
    expect(marketOpen(new Date("2026-11-23T15:00:00Z"))).toBe(true); // Mon 10:00
    expect(marketOpen(new Date("2026-11-23T14:00:00Z"))).toBe(false); // Mon 09:00
    expect(marketOpen(new Date("2026-11-23T22:00:00Z"))).toBe(false); // Mon 17:00
    expect(marketOpen(new Date("2026-11-22T15:00:00Z"))).toBe(false); // Sun
  });
});
