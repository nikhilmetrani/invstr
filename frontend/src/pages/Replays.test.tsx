import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Replays from "./Replays";
import { picked } from "../testing/pick";

const base = {
  kind: "INVESTING", stocks: "BROADER", watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, broader: true, months: 6, strategy_id: 4, strategy: "Golden cross 50/200", account_id: 30,
  days_requested: 0, start: "2026-05-24", end: "2026-11-24", status: "DONE", progress: 100, message: "", source_note: "",
  created_by: null, reason: null, started_at: null, finished_at: null, step_done: null, step_total: null,
  step_started_at: null, stop_requested: false, return_pct: "8.20", largest_drop_pct: null, win_rate: null,
  avg_win_pct: null, avg_loss_pct: null, closed_trades: 0, trades_per_day: null, days: [],
  spark: ["0", "2", "1", "5", "8.2"], end_value_cad: null, cash_cad: "0", cash_usd: "0", stock_count: 10,
  settings: null, strategy_kind: "INVESTING", rules_changed: false, rules: null, buy_and_hold: { return_pct: "11.0", largest_drop_pct: null },
};
const golden = { ...base, id: 1 };
const ema = { ...base, id: 2, strategy: "EMA crossover 12/26", return_pct: "12.40" };
const dayRow = { ...base, id: 3, kind: "DAY", strategy: "Morning gap", months: null, broader: false, scan_on: true, scan_top_n: 20, days_requested: 10, status: "STOPPED", return_pct: "-1.30", buy_and_hold: null };
const running = { ...base, id: 4, status: "RUNNING", strategy: "RSI 2 pullback", progress: 41, message: "Getting prices", return_pct: null, spark: [] };

function Where() { return <div data-testid="where">{useLocation().pathname}{useLocation().search}</div>; }

function setup(rows: object[], path = "/replays") {
  const calls: { url: string; method?: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method });
    const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url === "/api/replays" && !init?.method) return json(rows);
    if (url === "/api/strategies?archived=false") return json([{ id: 3, name: "RSI swing", kind: "INVESTING", archived: false, definition: {} }]);
    if (url.startsWith("/api/strategies")) return json([]);
    if (url === "/api/replays/4/stop" && init?.method === "POST") return json({ ...running, stop_requested: true });
    const one = /^\/api\/replays\/(\d+)$/.exec(url);
    const hit = one && rows.find((r: any) => r.id === Number(one[1]));
    if (hit) return json(hit);
    return json({ detail: "not found" }, 404);
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/replays" element={<><Replays /><Where /></>} />
          <Route path="/replays/:replayId" element={<><Replays /><Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

describe("Replays page", () => {
  it("lists every replay with tabs filtering by kind", async () => {
    setup([golden, ema, dayRow], "/replays/1");
    expect(await screen.findByText("EMA crossover 12/26")).toBeInTheDocument();
    expect(screen.getByText("Morning gap")).toBeInTheDocument();
    expect(screen.getByText("Golden cross 50/200")).toBeInTheDocument();
    expect(screen.getAllByText("6 months · broader list · May 24")).toHaveLength(2);
    expect(screen.getByText("10 days · watchlists + scan (US, 20/day) · Stopped")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Day trading" }));
    const list = screen.getByRole("list", { name: "Replays" });
    expect(within(list).getByText("Morning gap")).toBeInTheDocument();
    expect(within(list).queryByText("EMA crossover 12/26")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Investing" }));
    expect(within(list).queryByText("Morning gap")).toBeNull();
    expect(within(list).getByText("EMA crossover 12/26")).toBeInTheDocument();
  });

  it("clicking a row opens it in the address bar", async () => {
    setup([golden, ema], "/replays/1");
    await userEvent.click(await screen.findByText("EMA crossover 12/26"));
    expect(screen.getByTestId("where")).toHaveTextContent("/replays/2");
  });

  it("running row shows progress and Stop", async () => {
    const calls = setup([golden, running], "/replays/1");
    expect(await screen.findByRole("progressbar")).toHaveValue(41);
    expect(screen.getByRole("checkbox", { name: /RSI 2 pullback/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(calls.some((c) => c.url === "/api/replays/4/stop" && c.method === "POST")).toBe(true);
    expect(screen.getByTestId("where")).toHaveTextContent("/replays/1");
  });

  it("opens the newest finished replay by default", async () => {
    setup([golden, ema, running, dayRow]);
    await screen.findByText("EMA crossover 12/26");
    expect(await screen.findByRole("heading", { name: "EMA crossover 12/26" })).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("/replays/2");
  });

  it("empty state", async () => {
    setup([]);
    expect(await screen.findByText("No replays yet")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "+ New replay" }).length).toBeGreaterThan(0);
  });

  it("unknown replay", async () => {
    setup([golden], "/replays/99");
    expect(await screen.findByText("This replay no longer exists.")).toBeInTheDocument();
    expect(screen.getByText("Golden cross 50/200")).toBeInTheDocument();
  });

  it("Deleted strategy", async () => {
    setup([{ ...golden, strategy: null }], "/replays/1");
    expect(await screen.findByText("Deleted strategy")).toBeInTheDocument();
  });

  it("ticking two rows compares them; clicking a name clears the ticks and opens that run", async () => {
    setup([golden, ema, { ...golden, id: 5, strategy: "Breakout" }], "/replays/1");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Golden cross/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /EMA crossover/ }));
    expect(await screen.findByRole("heading", { name: "Comparing 2 replays" })).toBeInTheDocument();
    await userEvent.click(screen.getByText("Breakout"));
    expect(screen.getByTestId("where")).toHaveTextContent("/replays/5");
    expect(screen.queryByRole("heading", { name: "Comparing 2 replays" })).toBeNull();
    expect(screen.getByRole("checkbox", { name: /Golden cross/ })).not.toBeChecked();
  });

  it("changing tab clears the ticks", async () => {
    setup([golden, ema], "/replays/1");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Golden cross/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /EMA crossover/ }));
    await screen.findByRole("heading", { name: "Comparing 2 replays" });
    await userEvent.click(screen.getByRole("button", { name: "Day trading" }));
    expect(screen.queryByRole("heading", { name: "Comparing 2 replays" })).toBeNull();
  });

  it("?new=1&strategy=3 shows the form with that strategy picked", async () => {
    setup([golden], "/replays?new=1&strategy=3");
    expect(await screen.findByRole("heading", { name: "New replay" })).toBeInTheDocument();
    expect(await screen.findByLabelText("Months to replay")).toBeInTheDocument();
    expect(picked("Strategy")).toBe("RSI swing");
  });

  it("the list shows the day the run was started", async () => {
    setup([{ ...golden, started_at: "2026-11-24T10:00:00" }, { ...ema, start: "2026-03-02" }], "/replays/1");
    expect(await screen.findByText("6 months · broader list · Nov 24")).toBeInTheDocument();
    expect(screen.getByText("6 months · broader list · Mar 2")).toBeInTheDocument();
  });

  it("ticking a row while the form is open shows the compare pane instead", async () => {
    setup([golden, ema], "/replays?new=1&strategy=3");
    await screen.findByRole("heading", { name: "New replay" });
    await userEvent.click(screen.getByRole("checkbox", { name: /Golden cross/ }));
    expect(screen.getByTestId("where")).not.toHaveTextContent("new=1");
    expect(screen.queryByRole("heading", { name: "New replay" })).toBeNull();
    expect(await screen.findByText("Tick another replay to compare.")).toBeInTheDocument();
  });

  it("the open row is not highlighted while the form shows", async () => {
    setup([golden, ema], "/replays/1");
    await screen.findByRole("heading", { name: "Golden cross 50/200" });
    await userEvent.click(screen.getAllByRole("button", { name: "+ New replay" })[0]);
    await screen.findByRole("heading", { name: "New replay" });
    const list = screen.getByRole("list", { name: "Replays" });
    expect(list.querySelector(".row.sel")).toBeNull();
  });

  it("Cancel drops ?new", async () => {
    setup([golden], "/replays?new=1&strategy=3");
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(screen.getByTestId("where")).not.toHaveTextContent("new=1");
  });

  it("again prefills from that run", async () => {
    setup([{ ...golden, months: 12, cash_cad: "9000.00" }], "/replays?new=1&strategy=3&again=1");
    expect(await screen.findByLabelText("Months to replay")).toHaveValue(12);
    expect(screen.getByLabelText("Starting cash (CAD)")).toHaveValue(9000);
  });
});
