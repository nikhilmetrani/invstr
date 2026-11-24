import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Drawer from "./Drawer";
import ReplayPanel from "./ReplayPanel";
import { duration, timing } from "./replays/replayText";

const base = {
  kind: "DAY", stocks: "STRATEGY", months: null,
  strategy_id: 4, strategy: "ORB + VWAP", account_id: 30, days_requested: 20, start: "2026-11-02", end: "2026-11-20",
  progress: 0, message: "", source_note: "Prices came from Yahoo; 1-minute history reaches back about 7 days.",
  created_by: null, reason: null, started_at: null, finished_at: null, step_done: null, step_total: null,
  step_started_at: null, stop_requested: false, return_pct: null, largest_drop_pct: null,
  win_rate: null, avg_win_pct: null, avg_loss_pct: null, closed_trades: 0, trades_per_day: null, days: [],
};
const running = { ...base, id: 1, status: "RUNNING", progress: 40, message: "Day 8 of 20 · trading" };
const done = {
  ...base, id: 1, status: "DONE", progress: 100, message: "Replayed 20 days", return_pct: "3.20", largest_drop_pct: "-1.10",
  win_rate: "55.00", avg_win_pct: "1.80", avg_loss_pct: "-0.90", closed_trades: 11, trades_per_day: "0.55",
  days: [{ date: "2026-11-03", trades: 2, pnl_cad: "120.50" }],
};

function setup(sequence: object[][], props: { kind?: "DAY" | "INVESTING"; useScan?: boolean } = {}, extra: Record<string, unknown> = {}) {
  let n = 0;
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.startsWith("/api/replays") && !init?.method && !url.includes("kind=") && url.split("/").length === 3) return ok(sequence[Math.max(0, Math.min(n, sequence.length) - 1)]);
    if (url in extra) return ok(extra[url]);
    if (url.startsWith("/api/replays?kind=") && !init?.method) return ok(sequence[Math.min(n++, sequence.length - 1)]);
    if (url === "/api/replays" && init?.method === "POST") return ok(running, 201);
    if (url === "/api/replays/1/days/2026-11-03") {
      return ok([{ id: 1, time: "09:41", ticker: "AMD", currency: "USD", side: "BUY", shares: "10", price: "152.10", reason: "SIGNAL", pnl: null },
        { id: 2, time: "10:20", ticker: "AMD", currency: "USD", side: "SELL", shares: "10", price: "154.70", reason: "TARGET", pnl: "26.00" }]);
    }
    if (url === "/api/replays/1/months/2026-10") return ok([{ id: 3, date: "2026-10-14", time: null, ticker: "AMD", currency: "USD", side: "BUY", shares: "5", price: "150", reason: "SIGNAL", pnl: null }]);
    if (url === "/api/replays/1/stop" && init?.method === "POST") return ok({ ...running, stop_requested: true });
    if (url === "/api/replays/1" && init?.method === "DELETE") return new Response(null, { status: 204 });
    return ok({}, 404);
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Drawer title="Replay" onClose={() => {}}><ReplayPanel strategyId={4} kind={props.kind ?? "DAY"} useScan={props.useScan} /></Drawer>
    </QueryClientProvider>,
  );
  return calls;
}

describe("ReplayPanel", () => {
  it("starts with 20 days, shows progress, then results labelled as an estimate with the source note", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const calls = setup([[], [running], [done]]);
      const days = await screen.findByLabelText("Trading days to replay");
      expect(days).toHaveValue(20);
      await userEvent.click(screen.getByRole("button", { name: "Start replay" }));
      expect(calls.find((c) => c.method === "POST")!.body).toEqual({ strategy_id: 4, days: 20, stocks: "STRATEGY" });
      expect(await screen.findByText(/Day 8 of 20 · trading/)).toBeInTheDocument();
      expect(screen.getByRole("progressbar", { name: "Replay progress" })).toHaveValue(40);
      expect(screen.getByRole("button", { name: "Start replay" })).toBeDisabled();
      await vi.advanceTimersByTimeAsync(5000);
      expect(await screen.findByText(/Return \+3.2/)).toBeInTheDocument();
      expect(screen.getAllByText(/Replay \(estimate\)/).length).toBeGreaterThan(0);
      expect(screen.getByText(/1-minute history reaches back about 7 days/)).toBeInTheDocument();
    } finally { vi.useRealTimers(); }
  });

  it("limits days to 60, opens a day's trades and asks before deleting", async () => {
    const calls = setup([[done]]);
    const days = await screen.findByLabelText("Trading days to replay");
    await userEvent.clear(days);
    await userEvent.type(days, "61");
    expect(screen.getByRole("button", { name: "Start replay" })).toBeDisabled();
    await userEvent.click(await screen.findByRole("button", { name: "Trades on 2026-11-03" }));
    expect(await screen.findByText(/Sold AMD 10 at/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Delete replay/ }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    const ask = screen.getByRole("group", { name: "Delete replay" });
    await userEvent.click(within(ask).getByRole("button", { name: "Delete replay" }));
    await vi.waitFor(() => expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/api/replays/1"]));
  });

  it("shows why a replay failed", async () => {
    setup([[{ ...base, id: 1, status: "FAILED", message: "interrupted by a restart" }]]);
    expect(await screen.findByRole("alert")).toHaveTextContent("interrupted by a restart");
  });

  it("stops a running replay and shows what was kept", async () => {
    const stopped = { ...base, id: 1, status: "STOPPED", message: "Stopped after 1 replayed days; prices fetched so far are kept",
      days: [{ date: "2026-11-03", trades: 2, pnl_cad: "120.50" }] };
    const calls = setup([[running], [{ ...running, stop_requested: true }], [stopped]]);
    await userEvent.click(await screen.findByRole("button", { name: "Stop replay" }));
    await vi.waitFor(() => expect(calls.filter((c) => c.method === "POST").map((c) => c.url)).toEqual(["/api/replays/1/stop"]));
    expect(await screen.findByRole("button", { name: "Stopping…" })).toBeDisabled();
    expect(await screen.findByText(/prices fetched so far are kept/, {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Replay days" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop replay" })).not.toBeInTheDocument();
  });
});

/** A list row: no lines (they come from GET /api/replays/1). */
const invDone = {
  ...base, kind: "INVESTING", months: 6, id: 1, status: "DONE", progress: 100, message: "Replayed 6 months",
  start: "2026-05-20", end: "2026-11-20", return_pct: "8.40", largest_drop_pct: "-4.00", closed_trades: 5,
  buy_and_hold: { return_pct: "5.10", largest_drop_pct: "-9.30" },
  trades_per_month: "1.50", months_rows: [{ month: "2026-10", trades: 2, pnl_cad: "310.00" }],
};
const invDetail = {
  ...invDone,
  series: [{ date: "2026-05-20", return_pct: "0.00" }, { date: "2026-11-20", return_pct: "8.40" }],
  buy_and_hold: { return_pct: "5.10", largest_drop_pct: "-9.30",
    series: [{ date: "2026-05-20", return_pct: "0.00" }, { date: "2026-11-20", return_pct: "5.10" }] },
};

describe("ReplayPanel for investing", () => {
  it("starts 6 months with C$25,000 and US$25,000, then compares with buy and hold", async () => {
    const calls = setup([[], [invDone]], { kind: "INVESTING" }, { "/api/accounts": [{ id: 1, name: "TFSA", platform: "x", total_cad: "1", change_pct: null, kind: "INVESTING" }] });
    const months = await screen.findByLabelText("Months to replay");
    expect(months).toHaveValue(6);
    expect(screen.getByLabelText("Starting cash (CAD)")).toHaveValue(25000);
    expect(screen.getByLabelText("Starting cash (USD)")).toHaveValue(25000);
    expect(screen.getByRole("radio", { name: "The strategy's stocks" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Start replay" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ strategy_id: 4, months: 6, stocks: "STRATEGY", cash_cad: 25000, cash_usd: 25000 });
  });

  it("shows return against buy and hold, both lines, and a month's trades", async () => {
    const calls = setup([[invDone]], { kind: "INVESTING" }, { "/api/replays/1": invDetail });
    expect(await screen.findByText(/Buy and hold \+5.1/)).toBeInTheDocument();
    expect(screen.getByText(/Dividends are left out of both/)).toBeInTheDocument();
    const legend = await screen.findByRole("button", { name: "Buy and hold" });
    expect(calls.some((c) => c.url === "/api/replays/1" && !c.method)).toBe(true);
    expect(legend).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replay" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Replay months" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Trades in 2026-10" }));
    await vi.waitFor(() => expect(calls.some((c) => c.url === "/api/replays/1/months/2026-10")).toBe(true));
    const list = await screen.findByRole("list", { name: "Trades in 2026-10" });
    expect(list).toHaveTextContent(/Oct 14|14 Oct|2026/);
    expect(list).toHaveTextContent("AMD");
  });

  it("shows no chart for a replay with too few points", async () => {
    setup([[invDone]], { kind: "INVESTING" },
      { "/api/replays/1": { ...invDetail, series: [], buy_and_hold: { return_pct: null, largest_drop_pct: null, series: [] } } });
    expect(await screen.findByText("No chart yet.")).toBeInTheDocument();
  });

  it("notes survivorship for a broader list over more than 3 months", async () => {
    setup([[]], { kind: "INVESTING" });
    await screen.findByLabelText("Months to replay");
    expect(screen.queryByText(/still favours stocks that survived/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "A broader list (S&P 500 + TSX 60)" }));
    expect(screen.getByText(/still favours stocks that survived/)).toBeInTheDocument();
  });
});

describe("ReplayPanel stock list for day strategies", () => {
  it("defaults to the broader list for a scan strategy and warns for a non-scan one", async () => {
    setup([[]], { kind: "DAY", useScan: true });
    expect(await screen.findByRole("radio", { name: "A broader list (S&P 500 + TSX 60)" })).toBeChecked();
    expect(screen.queryByText(/takes much longer/)).not.toBeInTheDocument();
  });

  it("warns that watching the broader list minute by minute takes longer", async () => {
    setup([[]], { kind: "DAY", useScan: false });
    await userEvent.click(await screen.findByRole("radio", { name: "A broader list (S&P 500 + TSX 60)" }));
    expect(screen.getByText("Watching about 560 stocks minute by minute takes much longer.")).toBeInTheDocument();
  });
});

describe("replay timing", () => {
  it("words durations", () => {
    expect(duration(20_000)).toBe("under a minute");
    expect(duration(4 * 60_000)).toBe("4 min");
    expect(duration(65 * 60_000)).toBe("1 h 5 min");
  });

  it("shows time running and the step's time left from its count", () => {
    const now = Date.parse("2026-11-24T03:10:00Z");
    const r = { ...base, id: 1, status: "RUNNING", started_at: "2026-11-24T03:00:00", step_started_at: "2026-11-24T03:06:00",
      step_done: 40, step_total: 100 } as any;
    expect(timing(r, now)).toBe("Running for 10 min · about 6 min left in this step");
    expect(timing({ ...r, step_done: 0 }, now)).toBe("Running for 10 min");
  });
});
