import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ReplayForm from "./ReplayForm";
import type { ReplayRow } from "../../api";

const stats = { closed: 0, win_rate: null, avg_gain_pct: null, avg_loss_pct: null, realized_cad: null };
const inv = { id: 1, name: "RSI swing", kind: "INVESTING", watchlist_ids: [], active: true, archived: false, locked: false, accounts: [], stats, open_value_cad: null,
  definition: { buy_all: [], sell_any: [], stop_pct: 10 } };
const oldInv = { ...inv, id: 3, name: "Old one", archived: true };
const dayDef = { markets: ["US"], use_scan: true, top_n: 20, bar_minutes: 1, entry_from: "09:35", entry_until: "11:30", buy_all: [], sell_any: [] };
const dayScan = { ...inv, id: 7, name: "ORB scan", kind: "DAY", definition: dayDef };
const dayList = { ...inv, id: 8, name: "ORB list", kind: "DAY", definition: { ...dayDef, use_scan: false } };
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
    expect(screen.getByRole("radio", { name: "The strategy's stocks" })).toBeChecked();
    expect(screen.queryByLabelText("Trading days to replay")).not.toBeInTheDocument();
  });

  it("lists archived strategies last, marked", async () => {
    setup([], null, { strategyId: 1 });
    await screen.findByLabelText("Months to replay");
    const names = screen.getAllByRole("option").map((o) => o.textContent);
    expect(names.at(-1)).toBe("Old one · investing (archived)");
    expect(names).toContain("ORB scan · day trading");
  });

  it("day strategy shows trading days, scan defaults to broader", async () => {
    setup([], null, { strategyId: 7 });
    expect(await screen.findByLabelText("Trading days to replay")).toHaveValue(20);
    expect(screen.queryByLabelText("Months to replay")).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /A broader list/ })).toBeChecked();
    await userEvent.selectOptions(screen.getByLabelText("Strategy"), "8");
    expect(screen.getByRole("radio", { name: "The strategy's stocks" })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: /A broader list/ }));
    expect(screen.getByText(/takes much longer/)).toBeInTheDocument();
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
    setup([], { kind: "INVESTING", strategy_id: 1, months: 12, stocks: "BROADER", cash_cad: "10000.00", cash_usd: "500.00" }, { strategyId: 1 });
    expect(await screen.findByLabelText("Months to replay")).toHaveValue(12);
    expect(screen.getByRole("radio", { name: /A broader list/ })).toBeChecked();
    expect(screen.getByLabelText("Starting cash (CAD)")).toHaveValue(10000);
    expect(screen.getByLabelText("Starting cash (USD)")).toHaveValue(500);
  });

  it("Start posts and reports the new run", async () => {
    const { calls, onStarted } = setup([], null, { strategyId: 1 });
    await screen.findByLabelText("Months to replay");
    await userEvent.click(screen.getByRole("button", { name: "Start replay" }));
    await vi.waitFor(() => expect(onStarted).toHaveBeenCalledWith(started));
    expect(calls.find((c) => c.method === "POST")!.body)
      .toEqual({ strategy_id: 1, months: 6, stocks: "STRATEGY", cash_cad: 25000, cash_usd: 25000 });
  });

  it("a day replay posts days and stocks", async () => {
    const { calls } = setup([], null, { strategyId: 7 });
    await screen.findByLabelText("Trading days to replay");
    await userEvent.click(screen.getByRole("button", { name: "Start replay" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ strategy_id: 7, days: 20, stocks: "BROADER" });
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
