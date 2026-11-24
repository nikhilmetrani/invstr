import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Strategies from "./Strategies";

const stats = { closed: 0, win_rate: null, avg_gain_pct: null, avg_loss_pct: null, realized_cad: null };
const ind = (indicator: string, params = {}) => ({ kind: "indicator", indicator, params, scale: 1, bars_ago: 0 });
const DAY_DEF = {
  markets: ["US", "CA"], use_scan: true, top_n: 20, bar_minutes: 1, entry_from: "09:35", entry_until: "11:30",
  buy_all: [{ left: ind("close"), op: "crosses_above", right: ind("or_high", { minutes: 5 }) }, { left: ind("close"), op: "above", right: ind("vwap") }],
  sell_any: [], stop: { kind: "LEVEL", level: "or_low" }, target: { kind: "R", r: 2 },
};
const dayRow = {
  id: 7, name: "ORB + VWAP", kind: "DAY", definition: DAY_DEF, watchlist_ids: [], active: false, archived: false, locked: false,
  accounts: [], stats, open_value_cad: null,
  rules_text: "1-min bars, entries 09:35-11:30 · Buy when Close crosses above Opening range high 5 min and Close > VWAP · Stop at the opening range low · Target 2x the risk",
};
const invRow = { id: 1, name: "RSI swing", kind: "INVESTING", watchlist_ids: [], active: true, archived: false, locked: false, accounts: [], stats, open_value_cad: null,
  definition: { buy_all: [{ left: { kind: "indicator", indicator: "rsi", params: { period: 14 } }, op: "below", right: { kind: "number", params: {}, value: 30 } }], sell_any: [], stop_pct: 10 } };
const dcmp = { account_id: 12, name: "ORB live", strategies: ["ORB + VWAP"], auto_trade: true, series: [], return_pct: "1.50", max_drawdown_pct: "-0.50",
  stats, invested_pct: "10.0", trades_per_day: "1.5" };
const replay = { id: 3, strategy_id: 7, strategy: "ORB + VWAP", account_id: 40, days_requested: 20, start: "2026-11-02", end: "2026-11-20", status: "DONE",
  progress: 100, message: "", source_note: "Prices came from Yahoo.", created_by: null, reason: null, started_at: null, finished_at: null,
  return_pct: "3.20", largest_drop_pct: "-1.10", win_rate: "55.00", avg_win_pct: null, avg_loss_pct: null, closed_trades: 4, trades_per_day: "0.55", days: [] };

function Where() { return <p data-testid="where">{useLocation().pathname}</p>; }

function setup() {
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.startsWith("/api/compare") && url.includes("kind=DAY")) return ok([dcmp]);
    if (url.startsWith("/api/compare")) return ok([]);
    if (url === "/api/claude/scorecard") return ok({ since: null, positions: { claude: stats, owner: stats }, strategies: { claude: [], owner: [], mixed: [] } });
    if (url === "/api/strategies?archived=false") return ok([invRow]);
    if (url === "/api/strategies?archived=false&kind=DAY") return ok([dayRow]);
    if (url === "/api/watchlists") return ok([]);
    if (url === "/api/replays?kind=DAY") return ok([replay]);
    if (url === "/api/strategies/7/test") return ok({ account_id: 55, name: "ORB + VWAP", activated: true }, 201);
    return ok({}, 404);
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><Routes><Route path="*" element={<><Strategies /><Where /></>} /></Routes></MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => localStorage.clear());

describe("Strategies: day trading tab", () => {
  it("lists only investing strategies on the Investing tab and only day ones on the Day trading tab, remembering the tab", async () => {
    const calls = setup();
    await screen.findByRole("article", { name: "RSI swing" });
    expect(screen.queryByRole("article", { name: "ORB + VWAP" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Day trading" }));
    const a = within(await screen.findByRole("article", { name: "ORB + VWAP" }));
    expect(screen.queryByRole("article", { name: "RSI swing" })).not.toBeInTheDocument();
    expect(a.getByText(/Buy when Close crosses above Opening range high 5 min/)).toBeInTheDocument();
    expect(a.getByText(/Markets: US and TSX · top 20 of the morning scan/)).toBeInTheDocument();
    expect(localStorage.getItem("strategies.tab")).toBe("day");
    expect(calls.some((c) => c.url === "/api/strategies?archived=false&kind=DAY")).toBe(true);
  });

  it("opens on the remembered tab and shows day compare with trades a day, and replays as estimates", async () => {
    localStorage.setItem("strategies.tab", "day");
    setup();
    await screen.findByRole("article", { name: "ORB + VWAP" });
    const cmp = within(await screen.findByRole("region", { name: "Day trading comparison" }));
    expect((await cmp.findAllByText("ORB live")).length).toBeGreaterThan(0);
    expect(cmp.getByRole("columnheader", { name: "Trades a day" })).toBeInTheDocument();
    expect(cmp.getByText("1.5")).toBeInTheDocument();
    const rep = within(await screen.findByRole("region", { name: "Replays" }));
    expect(await rep.findByRole("heading", { name: "Replays (estimates)" })).toBeInTheDocument();
    expect(rep.getByRole("columnheader", { name: "Replay (estimate)" })).toBeInTheDocument();
    expect(rep.getByText("Prices came from Yahoo.")).toBeInTheDocument();
  });

  it("Run it live starts a day test (no cash field) and goes to the new account's page", async () => {
    localStorage.setItem("strategies.tab", "day");
    const calls = setup();
    const a = within(await screen.findByRole("article", { name: "ORB + VWAP" }));
    await userEvent.click(a.getByRole("button", { name: "Run it live" }));
    const dlg = screen.getByRole("dialog", { name: "Run it live" });
    expect(within(dlg).queryByLabelText("Starting cash")).not.toBeInTheDocument();
    expect(within(dlg).getByText(/paused. Running it live resumes it/)).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("button", { name: "Run it live" }));
    await vi.waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/day/55"));
    expect(calls.find((c) => c.url === "/api/strategies/7/test")!.body).toEqual({ name: "ORB + VWAP" });
  });

  it("Replay recent days opens the replay panel", async () => {
    localStorage.setItem("strategies.tab", "day");
    setup();
    const a = within(await screen.findByRole("article", { name: "ORB + VWAP" }));
    await userEvent.click(a.getByRole("button", { name: "Replay recent days" }));
    const dlg = screen.getByRole("dialog", { name: "Replay ORB + VWAP" });
    expect(await within(dlg).findByLabelText("Trading days to replay")).toHaveValue(20);
  });
});
