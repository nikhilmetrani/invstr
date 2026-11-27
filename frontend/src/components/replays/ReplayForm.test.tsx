import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ReplayForm from "./ReplayForm";
import type { ReplayRow } from "../../api";
import { pick } from "../../testing/pick";

const stats = { closed: 0, win_rate: null, avg_gain_pct: null, avg_loss_pct: null, realized_cad: null };
const inv = { id: 1, name: "RSI swing", kind: "INVESTING", active: true, archived: false, locked: false, accounts: [], stats, open_value_cad: null,
  definition: { buy_all: [], sell_any: [], stop_pct: 10 } };
const oldInv = { ...inv, id: 3, name: "Old one", archived: true };
const dayDef = { markets: ["US"], bar_minutes: 1, entry_from: "09:35", entry_until: "11:30", buy_all: [], sell_any: [] };
const dayScan = { ...inv, id: 7, name: "ORB scan", kind: "DAY", definition: dayDef };
const dayList = { ...inv, id: 8, name: "ORB list", kind: "DAY", definition: dayDef };
const busy = { id: 9, status: "RUNNING" };
const started = { id: 55, kind: "INVESTING", status: "QUEUED" };

function setup(replays: object[] = [], again: object | null = null, props: { strategyId?: number | null } = {}) {
  const calls: { url: string; method?: string; body?: any }[] = [];
  const onStarted = vi.fn();
  const onCancel = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/strategies?archived=false") return ok([inv]);
    if (url === "/api/strategies?archived=true") return ok([oldInv]);
    if (url === "/api/strategies?archived=false&kind=DAY") return ok([dayScan, dayList]);
    if (url === "/api/strategies?archived=true&kind=DAY") return ok([]);
    if (url === "/api/watchlists") return ok([{ id: 5, name: "Tech", items: [{ id: 1, ticker: "AAPL" }, { id: 2, ticker: "MSFT" }] }]);
    if (url === "/api/accounts/1/settings") return ok({ watchlists_all: false, watchlist_ids: [5], scan_on: true, scan_markets: ["US"], scan_top_n: 7 });
    if (url === "/api/accounts") return ok([{ id: 1, name: "TFSA", platform: "x", total_cad: "1", change_pct: null, kind: "INVESTING" }]);
    if (url === "/api/replays" && !init?.method) return ok(replays);
    if (url === "/api/replays" && init?.method === "POST") return ok(started, 201);
    return ok({}, 404);
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ReplayForm strategyId={props.strategyId ?? null} again={again as ReplayRow | null} onStarted={onStarted} onCancel={onCancel} />
    </QueryClientProvider>,
  );
  return { calls, onStarted, onCancel };
}

describe("ReplayForm", () => {
  it("investment strategy shows months, cash, settings from", async () => {
    setup([], null, { strategyId: 1 });
    expect(await screen.findByLabelText("Months to replay")).toHaveValue(6);
    expect(screen.getByLabelText("Starting cash (CAD)")).toHaveValue(25000);
    expect(screen.getByLabelText("Starting cash (USD)")).toHaveValue(25000);
    expect(await screen.findByLabelText("Copy settings from (optional)")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Use watchlists" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Use the morning scan" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Use the broader list" })).not.toBeChecked();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Trading days to replay")).not.toBeInTheDocument();
  });

  it("lists archived strategies last, marked", async () => {
    setup([], null, { strategyId: 1 });
    await screen.findByLabelText("Months to replay");
    await userEvent.click(screen.getByRole("combobox", { name: "Strategy" }));
    const box = within(screen.getByRole("listbox", { name: "Strategy" }));
    expect(box.getAllByRole("option").map((o) => o.dataset.value)).toEqual(["1", "7", "8", "3"]);
    expect(box.getAllByRole("presentation").map((g) => g.textContent)).toEqual(["Investing", "Day trading", "Archived · investing"]);
    expect(screen.getByRole("combobox", { name: "Strategy" })).toHaveTextContent("RSI swingInvesting");
  });

  it("day strategy shows trading days, the scan on by default; broader warns", async () => {
    setup([], null, { strategyId: 7 });
    expect(await screen.findByLabelText("Trading days to replay")).toHaveValue(20);
    expect(screen.queryByLabelText("Months to replay")).not.toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Use the morning scan" })).toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "Use the broader list" }));
    expect(screen.getByText(/takes much longer/)).toBeInTheDocument();
  });

  it("the three cards tick together and the summary follows", async () => {
    setup([], null, { strategyId: 1 });
    await screen.findByLabelText("Months to replay");
    await userEvent.click(screen.getByRole("checkbox", { name: "Use the morning scan" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Use the broader list" }));
    for (const n of ["Use watchlists", "Use the morning scan", "Use the broader list"]) {
      expect(screen.getByRole("checkbox", { name: n })).toBeChecked();
    }
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent("The replay can buy from about 580 stocks + up to 20 scan picks a day");
    expect(screen.getByText(/takes longer/)).toBeInTheDocument();
  });

  it("scan on an investment replay warns about the wait; nothing ticked blocks Start", async () => {
    setup([], null, { strategyId: 1 });
    await screen.findByLabelText("Months to replay");
    expect(screen.queryByText(/takes longer/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Use the morning scan" }));
    expect(screen.getByText(/takes longer/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Use the morning scan" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Use watchlists" }));
    expect(screen.getByRole("button", { name: "Start replay" })).toBeDisabled();
  });

  it("a day replay counts scan picks only in its strategy's markets; scanning only others blocks Start", async () => {
    setup([], null, { strategyId: 7 }); // trades US only
    await screen.findByLabelText("Trading days to replay");
    await userEvent.click(screen.getByRole("button", { name: "Canada" })); // scan US + CA
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent("+ up to 20 scan picks a day");
    await userEvent.click(screen.getByRole("button", { name: "US" })); // scan CA only
    await userEvent.click(screen.getByRole("checkbox", { name: "Use watchlists" }));
    expect(screen.getByText("The replay has no stocks to buy.")).toBeInTheDocument();
    expect(screen.getByText(/doesn't trade in the markets scanned/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start replay" })).toBeDisabled();
  });

  it("prefills from the settings-from account", async () => {
    setup([], null, { strategyId: 1 });
    await pick(await screen.findByLabelText("Copy settings from (optional)"), "1");
    await vi.waitFor(() => expect(screen.getByRole("checkbox", { name: "Use the morning scan" })).toBeChecked());
    expect(screen.getByTestId("stocks-summary")).toHaveTextContent("The replay can buy from 2 watchlist stocks + up to 7 scan picks a day");
  });

  it("limits days to 60", async () => {
    setup([], null, { strategyId: 8 });
    const days = await screen.findByLabelText("Trading days to replay");
    await userEvent.clear(days);
    await userEvent.type(days, "61");
    expect(screen.getByRole("button", { name: "Start replay" })).toBeDisabled();
    expect(screen.getByText("Choose 1 to 60 days.")).toBeInTheDocument();
  });

  it("prefills from again", async () => {
    setup([], { kind: "INVESTING", strategy_id: 1, months: 12, cash_cad: "10000.00", cash_usd: "500.00",
      watchlists_all: false, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, broader: true }, { strategyId: 1 });
    expect(await screen.findByLabelText("Months to replay")).toHaveValue(12);
    expect(screen.getByRole("checkbox", { name: "Use the broader list" })).toBeChecked();
    expect(screen.getByLabelText("Starting cash (CAD)")).toHaveValue(10000);
    expect(screen.getByLabelText("Starting cash (USD)")).toHaveValue(500);
  });

  it("Start posts and reports the new run", async () => {
    const { calls, onStarted } = setup([], null, { strategyId: 1 });
    await screen.findByLabelText("Months to replay");
    await userEvent.click(screen.getByRole("button", { name: "Start replay" }));
    await vi.waitFor(() => expect(onStarted).toHaveBeenCalledWith(started));
    expect(calls.find((c) => c.method === "POST")!.body)
      .toEqual({
        strategy_id: 1, months: 6, cash_cad: 25000, cash_usd: 25000, watchlists_all: true, watchlist_ids: [],
        scan_on: false, scan_markets: ["US", "CA"], scan_top_n: 10, broader: false,
      });
  });

  it("a day replay posts days and the six stock fields", async () => {
    const { calls } = setup([], null, { strategyId: 7 });
    await screen.findByLabelText("Trading days to replay");
    await userEvent.click(screen.getByRole("button", { name: "Start replay" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({
      strategy_id: 7, days: 20, watchlists_all: true, watchlist_ids: [], scan_on: true, scan_markets: ["US"], scan_top_n: 20, broader: false,
    });
  });

  it("disabled while a replay runs", async () => {
    setup([busy], null, { strategyId: 1 });
    expect(await screen.findByText("A replay is already running; one runs at a time.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start replay" })).toBeDisabled();
  });

  it("Cancel calls onCancel", async () => {
    const { onCancel } = setup([], null, { strategyId: 1 });
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalled();
  });
});
