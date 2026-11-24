import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Strategies from "./Strategies";

const rsi = (op: string, n: number, p = 14) => ({
  left: { kind: "indicator", indicator: "rsi", params: { period: p } }, op,
  right: { kind: "number", params: {}, value: n },
});
const DEF = { buy_all: [rsi("below", 30)], sell_any: [rsi("above", 70)], stop_pct: 10 };
const stats = { closed: 0, win_rate: null, avg_gain_pct: null, avg_loss_pct: null, realized_cad: null };

const seed = {
  id: 1, name: "RSI swing", definition: DEF, watchlist_ids: [], active: true, archived: false,
  locked: false, accounts: [{ id: 1, name: "TFSA" }], stats, open_value_cad: null,
};
const locked = {
  ...seed, id: 2, name: "Traded one", locked: true, watchlist_ids: [5], accounts: [],
  stats: { closed: 3, win_rate: "66.67", avg_gain_pct: "4.20", avg_loss_pct: "-2.10", realized_cad: "310.50" },
};
const old = { ...seed, id: 3, name: "Old one", archived: true, active: false, locked: true, accounts: [] };

const crow = (over: object = {}) => ({
  account_id: 4, name: "Trial", strategies: ["RSI swing"], auto_trade: true,
  series: [{ date: "2026-11-19", return_pct: "0.00" }, { date: "2026-11-20", return_pct: "4.30" }],
  return_pct: "4.30", max_drawdown_pct: "-2.50",
  stats: { closed: 3, win_rate: "66.67", avg_gain_pct: "4.20", avg_loss_pct: "-2.10", realized_cad: "310.50" },
  invested_pct: "35.20", ...over,
});

const noScore = { since: null, positions: {
  claude: { ...stats, open_positions: 0, open_pnl_cad: "0.00" }, owner: { ...stats, open_positions: 0, open_pnl_cad: "0.00" },
}, strategies: { claude: [], owner: [], mixed: [] } };

function setup(rows: object[] = [seed, locked], compare: unknown[] = [], score: unknown = noScore) {
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.startsWith("/api/compare")) return ok(compare);
    if (url === "/api/replays?kind=INVESTING") return ok([{ id: 1, kind: "INVESTING", stocks: "STRATEGY", months: 6, strategy_id: 1, strategy: "RSI swing",
      status: "DONE", start: "2026-05-20", end: "2026-11-20", return_pct: "8.40", largest_drop_pct: "-4.00", win_rate: "60.00", source_note: "",
      buy_and_hold: { return_pct: "5.10", largest_drop_pct: "-9.30", series: [] }, days: [] }]);
    if (url === "/api/claude/scorecard") return ok(score);
    if (url === "/api/strategies?archived=false") return ok(rows);
    if (url === "/api/strategies?archived=true") return ok([old]);
    if (url === "/api/watchlists") return ok([{ id: 5, name: "Tech", items: [] }, { id: 6, name: "Banks", items: [] }]);
    if (url === "/api/strategies" && init?.method === "POST") return ok({ ...seed, id: 9 }, 201);
    if (/\/api\/strategies\/\d+$/.test(url) && init?.method === "DELETE") return new Response(null, { status: 204 });
    if (/\/api\/strategies\/\d+$/.test(url) && init?.method === "PUT") return ok(seed);
    if (url.endsWith("/test")) return ok({ account_id: 4, name: "Trial" }, 201);
    if (url.endsWith("/restore")) return ok(old);
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><Strategies /></MemoryRouter></QueryClientProvider>);
  return calls;
}

const card = async (name: string) => within(await screen.findByRole("article", { name }));

describe("Strategies page", () => {
  it("lists strategies with rules, lists, accounts and results", async () => {
    setup();
    const a = await card("RSI swing");
    expect(a.getByText("Buy when RSI 14 < 30 · Sell when RSI 14 > 70 · Stop 10%")).toBeInTheDocument();
    expect(a.getByText(/All watchlists/)).toBeInTheDocument();
    expect(a.getByText(/TFSA/)).toBeInTheDocument();
    expect(a.getByText(/No closed trades yet/)).toBeInTheDocument();
    const b = await card("Traded one");
    expect(b.getByText(/Tech/)).toBeInTheDocument();
    expect(b.getByText(/3 closed/)).toBeInTheDocument();
    expect(b.getByText(/67% won/)).toBeInTheDocument();
  });

  it("creates a strategy from the builder", async () => {
    const calls = setup();
    await userEvent.click(await screen.findByRole("button", { name: "New strategy" }));
    const dlg = screen.getByRole("dialog", { name: "New strategy" });
    await userEvent.type(within(dlg).getByLabelText("Name"), "Dip buyer");
    await userEvent.selectOptions(within(dlg).getByLabelText("Buy 1 operator"), "crosses_above");
    await userEvent.selectOptions(within(dlg).getByLabelText("Buy 1 right type"), "sma");
    await userEvent.clear(within(dlg).getByLabelText("Buy 1 right period"));
    await userEvent.type(within(dlg).getByLabelText("Buy 1 right period"), "50");
    await userEvent.selectOptions(within(dlg).getByLabelText("Buy 1 indicator"), "close");
    await userEvent.click(within(dlg).getByRole("checkbox", { name: "All watchlists" }));
    await userEvent.click(within(dlg).getByRole("checkbox", { name: "Banks" }));
    expect(within(dlg).getByText(/ranked by how far past the first buy rule/)).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    await screen.findByRole("article", { name: "RSI swing" });
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/strategies");
    expect(post.body).toEqual({
      name: "Dip buyer", watchlist_ids: [6],
      definition: {
        buy_all: [{ left: { kind: "indicator", indicator: "close", params: {} }, op: "crosses_above",
          right: { kind: "indicator", indicator: "sma", params: { period: 50 } } }],
        sell_any: [rsi("above", 70)], stop_pct: 10,
      },
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("blocks Save with no sell rules", async () => {
    const calls = setup();
    await userEvent.click(await screen.findByRole("button", { name: "New strategy" }));
    const dlg = screen.getByRole("dialog", { name: "New strategy" });
    await userEvent.type(within(dlg).getByLabelText("Name"), "X");
    await userEvent.click(within(dlg).getByRole("button", { name: "Remove sell rule 1" }));
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    expect(await within(dlg).findByText(/at least one sell rule/i)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("a locked strategy's edit hides rule editing and sends only name and lists", async () => {
    const calls = setup();
    await userEvent.click(within(await screen.findByRole("article", { name: "Traded one" }))
      .getByRole("button", { name: "Edit" }));
    const dlg = screen.getByRole("dialog", { name: "Edit strategy" });
    expect(within(dlg).getByText(/Rules locked/)).toBeInTheDocument();
    expect(within(dlg).queryByLabelText("Buy 1 operator")).not.toBeInTheDocument();
    expect(within(dlg).queryByLabelText("Stop %")).not.toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("checkbox", { name: "Banks" }));
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    await screen.findAllByRole("article");
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ name: "Traded one", watchlist_ids: [5, 6] });
  });

  it("asks before deleting", async () => {
    const calls = setup();
    const a = await card("RSI swing");
    await userEvent.click(a.getByRole("button", { name: "Delete" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(a.getByRole("button", { name: "Delete RSI swing" }));
    await screen.findAllByRole("article");
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/api/strategies/1"]);
  });

  it("editing drops watchlists that no longer exist and the page explains pausing", async () => {
    const calls = setup([{ ...seed, watchlist_ids: [5, 99] }]);
    const a = await card("RSI swing");
    expect(screen.getByText(/Orders already placed still fill/)).toBeInTheDocument();
    await userEvent.click(a.getByRole("button", { name: "Edit" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Save" }));
    await screen.findAllByRole("article");
    expect(calls.find((c) => c.method === "PUT")?.body.watchlist_ids).toEqual([5]);
  });

  it("compare table says its figures run from account start", async () => {
    setup([seed], [crow()]);
    expect(await screen.findByText("Table figures are since each account started.")).toBeInTheDocument();
  });

  it("locked strategies offer Archive, not Delete", async () => {
    setup();
    const b = await card("Traded one");
    expect(b.getByRole("button", { name: "Archive" })).toBeInTheDocument();
    expect(b.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("Test this strategy posts name and starting cash", async () => {
    const calls = setup();
    const a = await card("RSI swing");
    await userEvent.click(a.getByRole("button", { name: "Test this strategy" }));
    const dlg = screen.getByRole("dialog", { name: "Test this strategy" });
    const name = within(dlg).getByLabelText("Account name");
    expect(name).toHaveValue("RSI swing");
    await userEvent.clear(name);
    await userEvent.type(name, "Trial");
    await userEvent.type(within(dlg).getByLabelText("Starting cash"), "5000");
    await userEvent.click(within(dlg).getByRole("button", { name: "Start test" }));
    await screen.findAllByRole("article");
    expect(calls.find((c) => c.url === "/api/strategies/1/test")!.body)
      .toEqual({ name: "Trial", starting_cash_cad: "5000" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("investing cards offer Replay and the tab lists investment replays", async () => {
    setup();
    const a = await card("RSI swing");
    expect(a.getByRole("button", { name: "Replay" })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Replays" });
    expect(within(table).getByText("Buy and hold")).toBeInTheDocument();
    expect(within(table).getByText("RSI swing")).toBeInTheDocument();
    expect(within(table).getByText("+5.1%")).toBeInTheDocument();
    await userEvent.click(a.getByRole("button", { name: "Replay" }));
    expect(await screen.findByLabelText("Months to replay")).toBeInTheDocument();
  });

  it("the replay drawer follows the strategy's kind, not the tab", async () => {
    setup();
    const a = await card("RSI swing");
    await userEvent.click(a.getByRole("button", { name: "Replay" }));
    expect(await screen.findByLabelText("Months to replay")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Day trading", hidden: true }));
    expect(await screen.findByLabelText("Months to replay")).toBeInTheDocument();
    expect(screen.queryByLabelText("Trading days to replay")).not.toBeInTheDocument();
    localStorage.removeItem("strategies.tab");  // the tab is remembered; leave it as found
  });

  it("pause switch sends active", async () => {
    const calls = setup();
    const a = await card("RSI swing");
    await userEvent.click(a.getByRole("switch", { name: "Pause RSI swing" }));
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ active: false });
  });

  it("shows archived strategies with Restore", async () => {
    const calls = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Archived" }));
    const o = await card("Old one");
    await userEvent.click(o.getByRole("button", { name: "Restore" }));
    await vi.waitFor(() => expect(calls.some((c) => c.url.endsWith("/3/restore"))).toBe(true));
  });

  describe("Compare", () => {
    it("shows the empty state without tests", async () => {
      setup();
      expect(await screen.findByRole("heading", { name: "Compare" })).toBeInTheDocument();
      expect(await screen.findByText("No strategy tests yet. Use Test this strategy on a strategy to start one."))
        .toBeInTheDocument();
    });

    it("renders a table row per account with formatted figures and dashes for nulls", async () => {
      setup([seed], [crow(), crow({ account_id: 5, name: "Fresh", strategies: [], series: [], return_pct: null,
        max_drawdown_pct: null, invested_pct: null,
        stats: { closed: 0, win_rate: null, avg_gain_pct: null, avg_loss_pct: null, realized_cad: null } })]);
      const trial = within(await screen.findByRole("row", { name: /Trial/ }));
      for (const text of ["RSI swing", "+4.3%", "-2.5%", "3", "67%", "+4.2%", "-2.1%", "35.2%"]) {
        expect(trial.getByText(text)).toBeInTheDocument();
      }
      const fresh = within(screen.getByRole("row", { name: /Fresh/ }));
      expect(fresh.getAllByText("—").length).toBeGreaterThanOrEqual(6);
      const table = within(screen.getByRole("row", { name: /Trial/ }).closest("table")!);
      for (const h of ["Account", "Strategies", "Return", "Largest drop", "Trades", "Win rate", "Avg gain", "Avg loss", "In holdings"]) {
        expect(table.getByRole("columnheader", { name: h })).toBeInTheDocument();
      }
    });

    it("include-all asks the API for every account", async () => {
      const calls = setup([seed], [crow()]);
      await screen.findByRole("row", { name: /Trial/ });
      await userEvent.click(screen.getByRole("checkbox", { name: "Include all accounts" }));
      await vi.waitFor(() => expect(calls.some((c) => c.url === "/api/compare?include_all=true")).toBe(true));
    });

    it("has range tabs", async () => {
      setup([seed], [crow()]);
      await screen.findByRole("row", { name: /Trial/ });
      const one = screen.getByRole("button", { name: "1M" });
      await userEvent.click(one);
      expect(one).toHaveAttribute("aria-pressed", "true");
      expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "false");
    });
  });

  it("tags a strategy Claude created, with its reason", async () => {
    setup([{ ...seed, created_by: "claude", reason: "Dips bounce" }, locked]);
    const a = await card("RSI swing");
    expect(a.getByText("by Claude")).toHaveAttribute("title", "Dips bounce");
    const b = await card("Traded one");
    expect(b.queryByText("by Claude")).not.toBeInTheDocument();
  });

  describe("Claude scorecard", () => {
    const rec = (over: object) => ({ closed: 2, win_rate: "50.00", avg_gain_pct: "10.00", avg_loss_pct: "-5.00",
      realized_cad: "50.00", open_positions: 1, open_pnl_cad: "20.00", ...over });

    it("says there is no Claude activity yet", async () => {
      setup();
      expect(await screen.findByText("No Claude activity yet")).toBeInTheDocument();
    });

    it("with only strategies and no Claude orders yet, shows the strategy tables and no positions", async () => {
      setup([seed], [], { ...noScore, strategies: { claude: [crow({ name: "Claude trial" })], owner: [], mixed: [crow({ name: "Both trial" })] } });
      const sc = within(await screen.findByRole("region", { name: "Claude scorecard" }));
      expect(await sc.findByText("Claude trial")).toBeInTheDocument();
      expect(sc.getByText("Both trial")).toBeInTheDocument();
      expect(sc.queryByRole("table", { name: "Positions" })).not.toBeInTheDocument();
      expect(sc.queryByText("No Claude activity yet")).not.toBeInTheDocument();
    });

    it("shows Claude's record next to the owner's", async () => {
      setup([seed], [], { since: "2026-11-10", positions: { claude: rec({}), owner: rec({ closed: 1, win_rate: "100.00",
        realized_cad: "30.00", open_pnl_cad: "-10.00" }) }, strategies: { claude: [crow({ name: "Claude trial" })], owner: [crow({ name: "My trial" })], mixed: [] } });
      const sc = within(await screen.findByRole("region", { name: "Claude scorecard" }));
      expect(await sc.findByText(/since .*10 Nov/)).toBeInTheDocument();
      const positions = within(sc.getByRole("table", { name: "Positions" }));
      const row = (n: string) => within(positions.getByRole("row", { name: new RegExp(`^${n}`) }));
      expect(row("Claude").getByText("50%")).toBeInTheDocument();
      expect(row("Claude").getByText("+$20")).toBeInTheDocument();
      expect(row("You").getByText("100%")).toBeInTheDocument();
      expect(row("You").getByText("-$10")).toBeInTheDocument();
      expect(sc.getByText("Claude trial")).toBeInTheDocument();
      expect(sc.getByText("My trial")).toBeInTheDocument();
    });
  });
});
