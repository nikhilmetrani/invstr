import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ReplayRun from "./ReplayRun";
import { loadRunPrefs } from "./replayText";

const ind = { kind: "indicator", indicator: "rsi", params: { period: 14 } };
const num = (value: number) => ({ kind: "number", value, params: {} });
const rules = { buy_all: [{ left: ind, op: "below", right: num(30) }], sell_any: [{ left: ind, op: "above", right: num(70) }], stop_pct: 10 };
const series = [
  { date: "2026-06-01", return_pct: "0", value_cad: "50000" },
  { date: "2026-06-02", return_pct: "5", value_cad: "52500" },
  { date: "2026-06-03", return_pct: "12.4", value_cad: "56200" },
];
const invest = {
  id: 1, kind: "INVESTING", stocks: "BROADER", watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, broader: true, months: 6, strategy_id: 4, strategy: "Golden cross", account_id: 30, days_requested: 0,
  start: "2026-06-01", end: "2026-11-20", status: "DONE", progress: 100, message: "", source_note: "Prices came from Yahoo.",
  created_by: null, reason: null, started_at: "2026-11-24T10:00:00", finished_at: "2026-11-24T10:04:00", step_done: null, step_total: null,
  step_started_at: null, stop_requested: false, return_pct: "12.4", largest_drop_pct: "-4.0", win_rate: "60", avg_win_pct: "5", avg_loss_pct: "-2",
  closed_trades: 5, trades_per_day: null, days: [], spark: [], end_value_cad: "56200", cash_cad: "25000", cash_usd: "25000",
  stock_count: 521, settings: { risk_pct: "1", concentration_pct: "20", stop_pct: "10", commission_per_trade: "1", fx_fee_kind: "PCT", fx_fee_value: "1.5" },
  strategy_kind: "INVESTING", rules_changed: false, rules, series, trades_per_month: "2.5",
  months_rows: [{ month: "2026-10", trades: 2, pnl_cad: "100" }],
  buy_and_hold: { return_pct: "11.0", largest_drop_pct: "-5", series: series.map((p) => ({ ...p, return_pct: "11" })) },
};
const dayRun = {
  ...invest, id: 2, kind: "DAY", months: null, stocks: "STRATEGY", watchlists_all: true, watchlist_ids: [], scan_on: true, scan_markets: ["US"], scan_top_n: 20, broader: false, stock_count: null, strategy_kind: "DAY", rules: null, rules_changed: null,
  settings: null, buy_and_hold: null, trades_per_month: undefined, months_rows: undefined, trades_per_day: "0.5",
  days: [{ date: "2026-11-03", trades: 2, pnl_cad: "120.50" }],
};

function setup(rows: object[], handler?: (url: string, init?: RequestInit) => Response | undefined) {
  let n = 0;
  const calls: { url: string; method?: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method });
    const h = handler?.(url, init);
    if (h) return h;
    if (url.startsWith("/api/replays/") && (init?.method ?? "GET") === "GET" && url.split("/").length === 4) {
      return new Response(JSON.stringify(rows[Math.min(n++, rows.length - 1)]), { status: 200 });
    }
    if (init?.method === "DELETE") return new Response(null, { status: 204 });
    return new Response("[]", { status: 200 });
  }));
  const onDeleted = vi.fn();
  const onRunAgain = vi.fn();
  const id = (rows[0] as { id: number }).id;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ReplayRun id={id} onDeleted={onDeleted} onRunAgain={onRunAgain} />
    </QueryClientProvider>,
  );
  return { calls, onDeleted, onRunAgain };
}

describe("ReplayRun", () => {
  beforeEach(() => { localStorage.clear(); vi.unstubAllGlobals(); });

  describe("trade markers", () => {
    const side = (ccy: string, used = true) => ({ used, currency: ccy, start_value: "25000.00", end_value: "26000.00", flows: "0.00", gain: "1000.00", pct: "4.0",
      series: [{ date: "2026-06-01", pct: "0", value: "25000.00" }, { date: "2026-06-02", pct: "4.0", value: "26000.00" }], buy_and_hold: null });
    const marked = { ...invest, start_value_cad: "50000.00", gain_cad: "6200.00", sides: { CAD: side("CAD"), USD: side("USD") },
      trade_marks: [{ date: "2026-06-02", side: "BUY", ticker: "TD", shares: "2", price: "80", currency: "CAD", result_pct: null }, { date: "2026-06-03", side: "SELL", ticker: "TD", shares: "2", price: "84", currency: "CAD", result_pct: "5.00" }, { date: "2026-06-02", side: "BUY", ticker: "AAPL", shares: "1", price: "190", currency: "USD", result_pct: null }] };
    const marks = () => document.querySelectorAll("[data-mark]").length;

    it("has no switch when nothing traded", async () => {
      setup([{ ...invest, trade_marks: [] }]);
      await screen.findByRole("button", { name: "C$ value" });
      expect(screen.queryByRole("button", { name: "Trade markers" })).toBeNull();
    });

    it("is off by default, then shows every mark on Combined", async () => {
      setup([marked]);
      const sw = await screen.findByRole("button", { name: "Trade markers" });
      expect(sw).toHaveAttribute("aria-pressed", "false");
      expect(marks()).toBe(0);
      await userEvent.click(sw);
      expect(marks()).toBe(3);
      await userEvent.click(screen.getByRole("button", { name: "C$ value" }));
      expect(marks()).toBe(3);
    });

    it("marks carry the trade details as titles", async () => {
      setup([marked]);
      await userEvent.click(await screen.findByRole("button", { name: "Trade markers" }));
      const titles = [...document.querySelectorAll("[data-mark] title")].map((x) => x.textContent);
      expect(titles).toContain("Sell TD 2 sh at $84.00 · +5.0%");
      expect(titles).toContain("Buy AAPL 1 sh at US$190.00");
    });

    it("keeps only the side's currency and remembers the choice", async () => {
      setup([marked]);
      await userEvent.click(await screen.findByRole("button", { name: "Trade markers" }));
      await userEvent.click(screen.getByRole("button", { name: "USD" }));
      expect(marks()).toBe(1);
      expect(loadRunPrefs().trades).toBe(true);
    });

    it("day replay: bars on Combined only", async () => {
      const day = { ...dayRun, sides: { CAD: side("CAD"), USD: side("USD") }, days: [{ date: "2026-06-02", trades: 2, pnl_cad: "1" }, { date: "2026-06-03", trades: 0, pnl_cad: "0" }] };
      setup([day]);
      await userEvent.click(await screen.findByRole("button", { name: "Trade markers" }));
      expect(document.querySelectorAll("[data-bar]").length).toBe(1);
      await userEvent.click(screen.getByRole("button", { name: "CAD" }));
      expect(document.querySelectorAll("[data-bar]").length).toBe(0);
      expect(screen.getByRole("button", { name: "Trade markers" })).toBeInTheDocument();
    });

    it("day replay without trading days has no switch", async () => {
      setup([{ ...dayRun, days: [] }]);
      await screen.findByRole("button", { name: "C$ value" });
      expect(screen.queryByRole("button", { name: "Trade markers" })).toBeNull();
    });
  });

  it("done investment run shows numbers, graph and both tables", async () => {
    setup([invest]);
    expect(await screen.findByText(/^\+12\.4% ·/)).toBeInTheDocument();
    expect(screen.getByText("+11.0%")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Replay and buy-and-hold" })).toBeInTheDocument();
    expect(screen.getByText("Buy-and-hold", { selector: ".stat-label" })).toBeInTheDocument();
    expect(screen.getByText("Largest drop", { selector: ".stat-label" })).toBeInTheDocument();
    expect(screen.getByText("Win rate", { selector: ".stat-label" })).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("tab", { name: "Settings used" }));
    expect(screen.getByText("End value", { selector: "dt" })).toBeInTheDocument();
    expect(screen.getByText("Trades a month", { selector: "dt" })).toBeInTheDocument();
    expect(screen.getByText("The broader list is today's index members, so it still favours stocks that survived.")).toBeInTheDocument();
    expect(screen.getByText(/Dividends are left out of both sides/)).toBeInTheDocument();
  });

  it("currency switch sits in the run heading, above the numbers", async () => {
    setup([invest]);
    const sw = await screen.findByRole("group", { name: "Show returns in" });
    const head = screen.getByRole("heading", { name: "Golden cross", level: 2 }).closest(".run-head")!;
    expect(head).toContainElement(sw);
    expect(sw.compareDocumentPosition(screen.getByText(/^\+12\.4% ·/)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("running replay: settings shown right away, no measures yet", async () => {
    setup([{ ...invest, status: "RUNNING", progress: 40, months_rows: [], sides: null }]);
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Measures" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Show returns in" })).not.toBeInTheDocument();
  });

  it("Settings used is a tab beside Summary, Table and Timeline; no folding panel", async () => {
    setup([invest], (url) => {
      if (url === "/api/replays/1/positions") {
        return new Response(JSON.stringify([{
          position_id: 1, symbol_id: 7, ticker: "AMD", currency: "USD", open: false, bought_at: "2026-11-03T14:41:00Z", bought_date: "2026-11-03",
          sold_at: "2026-11-04T15:10:00Z", sold_date: "2026-11-04", group: "2026-11", held_days: 1, held_minutes: null, shares: "10",
          buy_price: "152.1000", sell_price: "153.1000", cost_cad: "2100", result_cad: "13.50", result_pct: "0.6", exit: "SIGNAL",
        }]), { status: 200 });
      }
    });
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Summary", "All trades", "Timeline", "Settings used"]);
    expect(screen.queryByRole("heading", { name: "Measures" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Settings used" }));
    for (const h of ["Measures", "Settings", "Rules"]) expect(screen.getByRole("heading", { name: h })).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /measures and settings/i })).not.toBeInTheDocument();
  });

  it("a replay without trades still offers Settings used", async () => {
    setup([invest]);
    expect(await screen.findByText("No trades in this replay.")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Settings used" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "Rules" })).toBeInTheDocument();
  });

  it("the unit and trade-marker controls sit above the graph, the Trades section below it", async () => {
    setup([invest]);
    const graph = await screen.findByRole("img", { name: "Replay and buy-and-hold" });
    const mode = screen.getByRole("group", { name: "Graph shows" });
    const trades = await screen.findByRole("heading", { name: "Trades" });
    expect(mode.compareDocumentPosition(graph) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(graph.compareDocumentPosition(trades) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("the value axis uses compact labels while the readout keeps the full figure", async () => {
    setup([invest]);
    await userEvent.click(await screen.findByRole("button", { name: "C$ value" }));
    const svg = screen.getByRole("img", { name: "Replay and buy-and-hold" });
    expect(svg.textContent).toMatch(/C\$\d+k/);
    expect(svg.textContent).not.toMatch(/C\$\d{2},\d{3}/);
    svg.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(await screen.findByText(/C\$\d{2},\d{3}/, { selector: "[aria-live]" })).toBeInTheDocument();
  });

  it("C$ switch plots values", async () => {
    setup([invest]);
    await userEvent.click(await screen.findByRole("button", { name: "C$ value" }));
    const svg = screen.getByRole("img", { name: "Replay and buy-and-hold" });
    svg.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(await screen.findByText(/C\$/, { selector: "[aria-live]" })).toBeInTheDocument();
  });

  it("USD switch plots the side and the readout follows", async () => {
    const usd = { used: true, currency: "USD", start_value: "25000.00", end_value: "26000.00", flows: "0.00", gain: "1000.00", pct: "4.0",
      series: [{ date: "2026-06-01", pct: "0", value: "25000.00" }, { date: "2026-06-02", pct: "4.0", value: "26000.00" }],
      buy_and_hold: null };
    setup([{ ...invest, start_value_cad: "50000.00", gain_cad: "6200.00", sides: { CAD: { ...usd, used: false, currency: "CAD" }, USD: usd } }]);
    await userEvent.click(await screen.findByRole("button", { name: "USD" }));
    expect(screen.getByText("+US$1,000")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "US$ value" }));
    const svg = screen.getByRole("img", { name: "Replay and buy-and-hold" });
    svg.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(await screen.findByText(/US\$/, { selector: "[aria-live]" })).toBeInTheDocument();
  });

  it("remembers the currency across a remount", async () => {
    localStorage.clear();
    const usd = { used: true, currency: "USD", start_value: "25000.00", end_value: "26000.00", flows: "0.00", gain: "1000.00", pct: "4.0", series: [], buy_and_hold: null };
    const row = { ...invest, start_value_cad: "50000.00", gain_cad: "6200.00", sides: { CAD: { ...usd, currency: "CAD" }, USD: usd } };
    const first = setup([row]);
    await userEvent.click(await screen.findByRole("button", { name: "USD" }));
    expect(first).toBeTruthy();
    cleanup();
    setup([row]);
    expect(await screen.findByRole("button", { name: "USD" })).toHaveAttribute("aria-pressed", "true");
    localStorage.clear();
  });

  it("finishes while open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      setup([{ ...invest, status: "RUNNING", progress: 40, message: "Replaying", return_pct: null }, invest]);
      expect(await screen.findByRole("progressbar", { name: "Replay progress" })).toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(2500);
      expect(await screen.findByText(/^\+12\.4% ·/)).toBeInTheDocument();
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    } finally { vi.useRealTimers(); }
  });

  it("too few days", async () => {
    setup([{ ...invest, series: series.slice(0, 1), buy_and_hold: { return_pct: "1", largest_drop_pct: "0", series: [] } }]);
    expect(await screen.findByText("Not enough days to draw a graph.")).toBeInTheDocument();
  });

  it("deleted strategy disables Run again", async () => {
    setup([{ ...invest, strategy: null }]);
    expect(await screen.findByRole("button", { name: "Run again" })).toBeDisabled();
    expect(screen.getByText("The strategy was deleted.")).toBeInTheDocument();
  });

  it("rules changed note, and Run again hands over the run", async () => {
    const { onRunAgain } = setup([{ ...invest, rules_changed: true }]);
    expect(await screen.findByText("The strategy's rules changed since this run; Run again uses the current rules.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run again" }));
    expect(onRunAgain).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }));
  });

  it("delete", async () => {
    const { calls, onDeleted } = setup([invest]);
    await userEvent.click(await screen.findByRole("button", { name: "Delete…" }));
    expect(screen.getByText("Delete this replay? Its results and trades are removed for good.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete replay" }));
    await vi.waitFor(() => expect(onDeleted).toHaveBeenCalled());
    expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/replays/1")).toBe(true);
  });

  it("day run shows the Trades section with its Summary tab", async () => {
    setup([dayRun], (url) => {
      if (url === "/api/replays/2/positions") {
        return new Response(JSON.stringify([{
          position_id: 1, symbol_id: 7, ticker: "AMD", currency: "USD", open: false, bought_at: "2026-11-03T14:41:00Z", bought_date: "2026-11-03",
          sold_at: "2026-11-03T15:10:00Z", sold_date: "2026-11-03", group: "2026-11-03", held_days: 0, held_minutes: 29, shares: "10",
          buy_price: "152.1000", sell_price: "153.1000", cost_cad: "2100", result_cad: "13.50", result_pct: "0.6", exit: "LIMIT",
        }]), { status: 200 });
      }
    });
    expect(await screen.findByRole("heading", { name: "Trades" })).toBeInTheDocument();
    expect(await screen.findByText("29 min")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Settings used" }));
    expect(screen.getByText("Trades a day", { selector: "dt" })).toBeInTheDocument();
  });

  it("day run shows the rules of an active strategy and the starting cash", async () => {
    const def = {
      markets: ["US"], use_scan: false, top_n: 5, bar_minutes: 1, entry_from: "09:45", entry_until: "11:00",
      buy_all: [{ left: { kind: "indicator", indicator: "close", params: {} }, op: "above", right: { kind: "indicator", indicator: "vwap", params: {} } }],
      sell_any: [], stop: { kind: "PCT", pct: 1 }, target: { kind: "PCT", pct: 2 },
    };
    const row = { id: dayRun.strategy_id, name: "Morning gap", kind: "DAY", archived: false, definition: def };
    setup([dayRun], (url) => {
      if (url === "/api/strategies?archived=false&kind=DAY") return new Response(JSON.stringify([row]), { status: 200 });
    });
    await userEvent.click(await screen.findByRole("tab", { name: "Settings used" }));
    expect(await screen.findByText(/Close > VWAP/)).toBeInTheDocument();
    expect(screen.getByText("$25,000 CAD")).toBeInTheDocument();
  });

  it("failed run shows the error and only Settings used, no Trades section", async () => {
    setup([{ ...invest, status: "FAILED", message: "No prices" }]);
    expect(await screen.findByText("No prices")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Settings used" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Trades" })).not.toBeInTheDocument();
    expect(screen.queryByText("No trades in this replay.")).not.toBeInTheDocument();
  });
});

describe("ReplayRun live", () => {
  beforeEach(() => { localStorage.clear(); vi.unstubAllGlobals(); });

  it("shows the live view while running and the result once done", async () => {
    const running = { ...invest, status: "RUNNING", progress: 50, message: "Replaying day 2 of 4", phase: "REPLAYING", trade_count: 1, recent_trades: [], months_rows: [], buy_and_hold: null, sides: null };
    setup([running, { ...invest, phase: null, trade_count: 5, recent_trades: [] }]);
    expect(await screen.findByText("Still to replay")).toBeInTheDocument();
    expect(await screen.findByText(/^\+12\.4% ·/, undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByText("Still to replay")).not.toBeInTheDocument();
  }, 8000);
});
