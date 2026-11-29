import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { pick } from "../testing/pick";
import Activity from "./Activity";

const ledger = [
  { type: "trade", id: 1, date: "2026-11-20", currency: "USD", side: "SELL", shares: "10", price: "150.00",
    reason: "STOP", ticker: "AMD", realized_pnl: "-42.50", pnl_pct: "-2.75", value: "1500.00",
    strategy_id: 4, strategy_name: "RSI 2 pullback", symbol_id: 9 },
  { type: "cash", id: 2, date: "2026-11-19", currency: "CAD", kind: "DEPOSIT", amount: "5000", note: "Deposit" },
];
const summary = { since: "2026-10-27", net_deposits_cad: "5000.00", realized_pnl: { CAD: "0.00", USD: "-42.50" },
  fees: { CAD: "4.95", USD: "0.00" }, buys: 0, sells: 1 };

type Routes_ = Record<string, unknown>;
function setup(extra: Routes_ = {}) {
  const urls: string[] = [];
  const routes: Routes_ = {
    "/api/accounts/3/ledger": ledger, "/api/accounts/3/activity/summary": summary,
    "/api/accounts/3/scans": [], "/api/claude/actions": { total: 0, actions: [] }, "/api/strategies": [],
    "/api/accounts": [], ...extra,
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    const key = Object.keys(routes).filter((k) => url.startsWith(k)).sort((a, b) => b.length - a.length)[0];
    return key ? new Response(JSON.stringify(routes[key])) : new Response("{}", { status: 404 });
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  return urls;
}

it("shows trades with their strategy, value and P&L, and cash without a repeated note", async () => {
  setup();
  expect(await screen.findByRole("link", { name: "AMD" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "AMD" }).closest(".row-title")).toHaveTextContent(/^Sold AMD/);
  expect(screen.getByText("RSI 2 pullback")).toBeInTheDocument();
  expect(screen.getByText("US$1,500.00")).toBeInTheDocument();
  expect(screen.getByText("P&L -US$42.50 · -2.8%")).toBeInTheDocument();
  expect(screen.getByText("10 sh @ US$150.00 · stop hit")).toBeInTheDocument();
  const dep = screen.getByText("Deposit").closest(".row") as HTMLElement;
  expect(within(dep).queryAllByText("Deposit")).toHaveLength(1);
  expect(within(dep).getByText("+$5,000.00")).toHaveClass("up");
  expect(screen.getByRole("region", { name: "Fri 20 Nov" })).toBeInTheDocument();
});

it("filters by kind, with counts, and searches by ticker", async () => {
  setup();
  await screen.findByRole("link", { name: "AMD" });
  await pick("Show", "trades");
  expect(screen.getByRole("link", { name: "AMD" })).toBeInTheDocument();
  expect(screen.queryByText("Deposit")).not.toBeInTheDocument();
  await pick("Show", "cash");
  expect(screen.queryByRole("link", { name: "AMD" })).not.toBeInTheDocument();
  expect(screen.getByText("Deposit")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Clear Show" }));
  await userEvent.type(screen.getByRole("searchbox", { name: "Search ticker" }), "amd");
  expect(screen.getByRole("link", { name: "AMD" })).toBeInTheDocument();
  expect(screen.queryByText("Deposit")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
  expect(screen.getByRole("option", { name: /Trades\s*1/ })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
});

it("shows the period summary and refetches for another period", async () => {
  const urls = setup();
  const sec = within(await screen.findByRole("region", { name: "Summary" }));
  expect(await sec.findByText("$5,000.00")).toBeInTheDocument();
  expect(sec.getByText("-US$42.50")).toHaveClass("down");
  expect(sec.getByText("$4.95")).toBeInTheDocument();
  const head = within(document.querySelector(".phdr") as HTMLElement);
  expect(head.getByRole("group", { name: "Period" })).toHaveClass("seg-l");
  expect(head.getByRole("link", { name: /Export CSV/ })).toHaveClass("btn", "btn-secondary");
  expect(screen.getByRole("combobox", { name: "Show" })).toHaveClass("flt-trig");
  await userEvent.click(head.getByRole("button", { name: "All time" }));
  expect(urls).toContain("/api/accounts/3/activity/summary");
  expect(urls.some((u) => u.startsWith("/api/accounts/3/activity/summary?since="))).toBe(true);
  expect(screen.getByRole("link", { name: /Export CSV/ })).toHaveAttribute("href", "/api/accounts/3/ledger.csv");
});

it("shows import and re-import markers with the trades", async () => {
  setup({ "/api/accounts/3/ledger": [
    { type: "flow", id: 2, date: "2026-11-21", kind: "IMPORT", amount_cad: "60.00", note: "imported holdings" },
    { type: "flow", id: 1, date: "2026-11-21", kind: "REIMPORT", amount_cad: "-120.00", note: "re-import" },
    ...ledger,
  ] });
  expect(await screen.findByText("Imported holdings")).toBeInTheDocument();
  expect(screen.getByText("Re-imported holdings")).toBeInTheDocument();
  expect(screen.getByText("$60.00")).toBeInTheDocument();
  expect(screen.getByText("-$120.00")).toBeInTheDocument();
  await pick("Show", "trades");
  expect(screen.getByText("Re-imported holdings")).toBeInTheDocument();
  await pick("Show", "cash");
  expect(screen.queryByText("Imported holdings")).not.toBeInTheDocument();
});

it("tags a trade Claude made, with its reason", async () => {
  setup({ "/api/accounts/3/ledger": [{ type: "trade", id: 5, date: "2026-11-21", currency: "CAD", side: "BUY",
    shares: "5", price: "10.00", reason: "MANUAL", ticker: "SHOP", realized_pnl: null, created_by: "claude",
    created_reason: "Dip looks bought", strategy_name: null, value: "50.00" }, ...ledger] });
  expect(await screen.findByText("by Claude")).toHaveAttribute("title", "Dip looks bought");
  expect(screen.getByText("No strategy")).toBeInTheDocument();
});

it("lists Claude's actions in the timeline with a short title, the reason and the current lock state", async () => {
  const urls = setup({
    "/api/claude/actions": { total: 1, actions: [{ id: 1, created_at: "2026-11-20T17:00:00Z", tool: "create_strategy",
      summary: 'Create strategy "RSI 25/70": Buy when RSI 14 < 25 · rules editable (it has not traded).',
      reason: "Too many whipsaws", account_id: null, strategy_id: 7, plan_id: null }] },
    "/api/strategies": [{ id: 7, name: "RSI 25/70", locked: true }],
  });
  const row = (await screen.findByText('Created strategy "RSI 25/70"')).closest(".row") as HTMLElement;
  expect(within(row).getByText("Buy when RSI 14 < 25")).toBeInTheDocument();
  expect(within(row).getByText("Too many whipsaws")).toBeInTheDocument();
  expect(await within(row).findByText("Rules locked")).toBeInTheDocument();
  expect(within(row).queryByText(/rules editable/)).not.toBeInTheDocument();
  expect(within(row).getByRole("link", { name: "Open strategy" })).toHaveAttribute("href", "/strategies");
  expect(urls).toContain("/api/claude/actions?limit=50&account_id=3");
  await pick("Show", "claude");
  expect(screen.queryByText("Sold AMD")).not.toBeInTheDocument();
});

it("lists morning scans and opens the picks for a date", async () => {
  setup({
    "/api/accounts/3/ledger": [],
    "/api/accounts/3/scans": [
      { date: "2026-11-26", state: "RAN", count: 2, sources: ["ibkr"], buy_signals: 0, checked: false, failed: [] },
      { date: "2026-11-25", state: "RAN", count: 1, sources: ["ibkr"], buy_signals: 1, checked: true, failed: [] },
      { date: "2026-11-24", state: "RAN", count: 6, sources: ["yahoo"], buy_signals: 0, checked: true, failed: [] },
      { date: "2026-11-23", state: "FAILED", count: 0, sources: [], buy_signals: 0, checked: true, failed: [{ market: "US", reason: "No market data", open: false }] },
      { date: "2026-11-27", state: "LATE", count: 0, sources: [], buy_signals: 0, checked: false, failed: [] },
      { date: "2026-11-22", state: "CLOSED", count: 0, sources: [], buy_signals: 0, checked: true, failed: [] },
    ],
    "/api/accounts/3/scan?date=2026-11-24": { date: "2026-11-24", state: "RAN", scanned_at: null, sources: ["yahoo"],
      markets: ["US"], top_n: 6, retrying: false, failed: [], pending: [], picks: [], buy_signals: 0 },
  });
  expect(await screen.findByText("1 buy signal")).toHaveClass("up");
  expect(screen.getByText("1 buy signal").closest(".row")).toHaveClass("sel");
  expect(screen.getByText("IBKR · buy signals checked at the close")).toBeInTheDocument();
  expect(screen.getByText("Yahoo · no buy signals")).toBeInTheDocument();
  expect(screen.getByText("Didn't run · No market data")).toBeInTheDocument();
  expect(screen.getByText("Running late")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Sun 22 Nov" })).not.toBeInTheDocument();
  const day24 = within(screen.getByRole("region", { name: "Tue 24 Nov" }));
  await userEvent.click(day24.getByRole("button", { name: "See picks" }));
  expect(await screen.findByText("Picks · 24 Nov")).toBeInTheDocument();
});

it("a morning scan with losers names its Falling group", async () => {
  setup({
    "/api/accounts/3/ledger": [],
    "/api/accounts/3/scans": [
      { date: "2026-11-26", state: "RAN", count: 12, sources: ["ibkr"], buy_signals: 0, checked: true, failed: [],
        groups: [{ side: "UP", label: "Rising", count: 10 }, { side: "DOWN", label: "Falling", count: 2 }] },
      { date: "2026-11-25", state: "RAN", count: 3, sources: ["ibkr"], buy_signals: 0, checked: true, failed: [],
        groups: [{ side: "UP", label: "Rising", count: 3 }] },
    ],
  });
  expect(await screen.findByText("Rising 10 · Falling 2")).toBeInTheDocument();
  expect(screen.queryByText("Rising 3")).toBeNull();
});

it("reads shorts, covers, margin calls and weekly borrow fees, counting fees under Cash", async () => {
  const fee = (id: number, date: string) => ({ type: "cash", id, date, currency: "CAD", kind: "BORROW_FEE",
    amount: "-0.50", note: "1 night", position_id: 5, ticker: "SHOP.TO" });
  setup({ "/api/accounts/3/ledger": [
    { type: "trade", id: 11, date: "2026-11-27", currency: "USD", side: "COVER", shares: "5", price: "190.00",
      reason: "MARGIN_CALL", ticker: "ABNB", realized_pnl: "-1512.00", value: "950.00", strategy_name: null, symbol_id: 3 },
    { type: "trade", id: 10, date: "2026-11-26", currency: "USD", side: "COVER", shares: "120", price: "13.40",
      reason: "STOP", ticker: "RIVN", realized_pnl: "-289.40", value: "1608.00", strategy_name: null, symbol_id: 2 },
    fee(22, "2026-11-25"), fee(21, "2026-11-24"),
    { type: "trade", id: 9, date: "2026-11-20", currency: "CAD", side: "SHORT", shares: "40", price: "152.30",
      reason: "SIGNAL", ticker: "SHOP.TO", value: "6092.00", strategy_name: "Breakdown", symbol_id: 1 },
  ] });
  expect(await screen.findByRole("link", { name: "SHOP.TO" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "SHOP.TO" }).closest(".row-title")).toHaveTextContent(/^Shorted SHOP.TO/);
  expect(screen.getByRole("link", { name: "RIVN" }).closest(".row-title")).toHaveTextContent(/^Covered RIVN/);
  expect(screen.getByRole("link", { name: "ABNB" }).closest(".row-title")).toHaveTextContent(/^Margin call ABNB/);
  expect(screen.getByText("Borrow fee SHOP.TO · 2 days")).toBeInTheDocument();
  expect(screen.getByText("-$1.00")).toHaveClass("dn");
  await userEvent.click(screen.getByRole("combobox", { name: "Show" }));
  expect(screen.getByRole("option", { name: /Cash\s*1/ })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
});
