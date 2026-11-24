import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ReplayCompare from "./ReplayCompare";

const pt = (date: string, r: string, v: string) => ({ date, return_pct: r, value_cad: v });
const settings = { risk_pct: "1", concentration_pct: "20", stop_pct: "10", commission_per_trade: "1", fx_fee_kind: "PCT", fx_fee_value: "1.5" };
const base = {
  kind: "INVESTING", stocks: "BROADER", watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, broader: true, months: 6, strategy_id: 4, account_id: 30, days_requested: 0,
  start: "2026-05-24", end: "2026-11-24", status: "DONE", progress: 100, message: "", source_note: "", created_by: null, reason: null,
  started_at: null, finished_at: null, step_done: null, step_total: null, step_started_at: null, stop_requested: false,
  largest_drop_pct: "-4.0", win_rate: "60", avg_win_pct: "5", avg_loss_pct: "-2", closed_trades: 5, trades_per_day: null, days: [],
  spark: [], end_value_cad: "56200", cash_cad: "25000", cash_usd: "25000", stock_count: 10, settings, strategy_kind: "INVESTING",
  rules_changed: false, rules: null, trades_per_month: "2.5",
  series: [pt("2026-05-24", "0", "50000"), pt("2026-05-25", "5", "52500")],
  buy_and_hold: { return_pct: "11.0", largest_drop_pct: "-5.0", series: [pt("2026-05-24", "0", "50000"), pt("2026-05-25", "2", "51000")] },
};
const a = { ...base, id: 1, strategy: "Golden cross", return_pct: "8.20" };
const b = { ...base, id: 2, strategy: "EMA crossover", return_pct: "12.40" };

function setup(rows: object[]) {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const m = /^\/api\/replays\/(\d+)$/.exec(url);
    const hit = m && rows.find((r: any) => r.id === Number(m[1]));
    return new Response(JSON.stringify(hit ?? { detail: "no" }), { status: hit ? 200 : 404 });
  }));
  const onClear = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ReplayCompare ids={rows.map((r: any) => r.id)} onClear={onClear} />
    </QueryClientProvider>,
  );
  return onClear;
}

describe("ReplayCompare", () => {
  it("two runs: heading, both numbers, one graph, measure columns", async () => {
    setup([a, b]);
    expect(await screen.findByRole("heading", { name: "Comparing 2 replays" })).toBeInTheDocument();
    await screen.findAllByText("+8.2%");
    expect(screen.getAllByText("+12.4%").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("img", { name: "Replays compared" })).toHaveLength(1);
    const cols = within(screen.getByRole("table", { name: "Measures" })).getAllByRole("columnheader").map((c) => c.textContent);
    expect(cols).toEqual(["Golden cross", "EMA crossover", "Buy-and-hold"]);
  });

  it("different periods default to From start", async () => {
    setup([a, { ...b, start: "2026-06-24" }]);
    expect(await screen.findByText("Different periods")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "From start" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByText("Day 0").length).toBeGreaterThan(0);
  });

  it("same period defaults to By date", async () => {
    setup([a, b]);
    await screen.findAllByText("+8.2%");
    expect(screen.getByRole("button", { name: "By date" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "C$ value" })).toBeEnabled();
  });

  it("C$ disabled when cash differs", async () => {
    setup([a, { ...b, cash_cad: "10000" }]);
    expect(await screen.findByText("Starting cash differs, so values are shown as % return.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "C$ value" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "% return" })).toHaveAttribute("aria-pressed", "true");
  });

  it("differing settings rows are marked", async () => {
    setup([a, { ...b, settings: { ...settings, stop_pct: "5" } }]);
    await screen.findAllByText("+8.2%");
    const table = screen.getByRole("table", { name: "Settings" });
    const stop = within(table).getByRole("row", { name: /^Stop/ });
    expect(stop).toHaveClass("diff");
    expect(stop).toHaveTextContent("(differs)");
    expect(within(table).getByRole("row", { name: /^Risk per trade/ })).not.toHaveClass("diff");
  });

  it("different stocks give each run its own buy-and-hold", async () => {
    const bhB = { ...base.buy_and_hold, return_pct: "3.0", largest_drop_pct: "-9.0" };
    setup([a, { ...b, stock_count: 20, buy_and_hold: bhB }]);
    await screen.findAllByText("+8.2%");
    const cols = within(screen.getByRole("table", { name: "Measures" })).getAllByRole("columnheader").map((c) => c.textContent);
    expect(cols).toEqual(["Golden cross", "EMA crossover", "Buy-and-hold (Golden cross)", "Buy-and-hold (EMA crossover)"]);
    const ret = within(screen.getByRole("table", { name: "Measures" })).getByRole("row", { name: /^Return/ });
    expect(ret).toHaveTextContent("+11.0%");
    expect(ret).toHaveTextContent("+3.0%");
    expect(screen.getByText("Buy-and-hold (EMA crossover)", { selector: ".small" })).toBeInTheDocument();
    expect(screen.getByText("Buy-and-hold (Golden cross)", { selector: ".small" })).toBeInTheDocument();
  });

  it("a run without settings does not misalign the settings table", async () => {
    setup([{ ...a, settings: null }, b]);
    await screen.findAllByText("+12.4%");
    const row = within(screen.getByRole("table", { name: "Settings" })).getByRole("row", { name: /^Stop/ });
    const cells = within(row).getAllByRole("cell").map((c) => c.textContent);
    expect(cells).toEqual(["—", "10%"]);
  });

  it("Clear empties the selection", async () => {
    const onClear = setup([a, b]);
    await userEvent.click(await screen.findByRole("button", { name: "Clear" }));
    expect(onClear).toHaveBeenCalled();
  });
});
