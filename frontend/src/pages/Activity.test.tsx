import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import Activity from "./Activity";

const ledger = [
  { type: "trade", id: 1, date: "2026-11-20", currency: "USD", side: "SELL", shares: 10, price: "150.00",
    reason: "stop", ticker: "AMD", realized_pnl: "-42.50" },
  { type: "cash", id: 2, date: "2026-11-19", currency: "CAD", kind: "Deposit", amount: "5000", note: "top up" },
];

it("activity filters trades", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) =>
    url.startsWith("/api/accounts/3/ledger") ? new Response(JSON.stringify(ledger)) : new Response("{}", { status: 404 })));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText("Sold AMD")).toBeInTheDocument();
  expect(screen.getByText("Deposit")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Trades" }));
  expect(screen.getByText("Sold AMD")).toBeInTheDocument();
  expect(screen.queryByText("Deposit")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cash" }));
  expect(screen.queryByText("Sold AMD")).not.toBeInTheDocument();
  expect(screen.getByText("Deposit")).toBeInTheDocument();
});

it("activity shows import and re-import markers", async () => {
  const rows = [
    { type: "flow", id: 2, date: "2026-11-21", kind: "IMPORT", amount_cad: "60.00", note: "imported holdings" },
    { type: "flow", id: 1, date: "2026-11-21", kind: "REIMPORT", amount_cad: "-120.00", note: "re-import" },
    ...ledger,
  ];
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(rows))));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText("Imported holdings")).toBeInTheDocument();
  expect(screen.getByText("Re-imported holdings")).toBeInTheDocument();
  expect(screen.getByText("$60.00 CAD")).toBeInTheDocument();
  expect(screen.getByText("-$120.00 CAD")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Trades" }));  // a marker in trade history
  expect(screen.getByText("Re-imported holdings")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cash" }));
  expect(screen.queryByText("Imported holdings")).not.toBeInTheDocument();
});

const claudeTrade = { type: "trade", id: 5, date: "2026-11-21", currency: "CAD", side: "BUY", shares: 5, price: "10.00",
  reason: "MANUAL", ticker: "SHOP", realized_pnl: null, created_by: "claude", created_reason: "Dip looks bought" };

function setupActions(actions: object[]) {
  const urls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    if (url.startsWith("/api/accounts/3/ledger")) return new Response(JSON.stringify([claudeTrade, ...ledger]));
    if (url.startsWith("/api/claude/actions")) return new Response(JSON.stringify({ total: actions.length, actions }));
    return new Response("{}", { status: 404 });
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  return urls;
}

it("activity tags a trade Claude made, with its reason", async () => {
  setupActions([]);
  expect(await screen.findByText("by Claude")).toHaveAttribute("title", "Dip looks bought");
  expect(screen.getAllByText("by Claude")).toHaveLength(1);
});

it("activity lists Actions by Claude, and hides the section when there are none", async () => {
  const urls = setupActions([{ id: 1, created_at: "2026-11-23T17:00:00Z", tool: "set_strategy_active",
    summary: 'Pause strategy "RSI" · rules locked (it has traded).', reason: "Too many whipsaws",
    account_id: null, strategy_id: 1, plan_id: null }]);
  const sec = within(await screen.findByRole("region", { name: "Actions by Claude" }));
  expect(sec.getByText(/Pause strategy "RSI"/)).toBeInTheDocument();
  expect(sec.getByText(/Too many whipsaws/)).toBeInTheDocument();
  expect(urls).toContain("/api/claude/actions?limit=20&account_id=3");  // this account's, plus unscoped
});

it("activity hides Actions by Claude when empty", async () => {
  setupActions([]);
  await screen.findByText("Sold AMD");
  expect(screen.queryByRole("region", { name: "Actions by Claude" })).not.toBeInTheDocument();
  expect(screen.queryByText("Actions by Claude")).not.toBeInTheDocument();
});

it("activity lists morning scans and opens the picks for a date", async () => {
  const scans = [
    { date: "2026-11-26", state: "RAN", count: 2, sources: ["ibkr"], buy_signals: 0, checked: false, failed: [] },
    { date: "2026-11-25", state: "RAN", count: 1, sources: ["ibkr"], buy_signals: 1, checked: true, failed: [] },
    { date: "2026-11-24", state: "RAN", count: 6, sources: ["yahoo"], buy_signals: 0, checked: true, failed: [] },
    { date: "2026-11-23", state: "FAILED", count: 0, sources: [], buy_signals: 0, checked: true, failed: [{ market: "US", reason: "No market data", open: false }] },
    { date: "2026-11-27", state: "LATE", count: 0, sources: [], buy_signals: 0, checked: false, failed: [] },
    { date: "2026-11-22", state: "CLOSED", count: 0, sources: [], buy_signals: 0, checked: true, failed: [] },
  ];
  const fetchMock = vi.fn(async (url: string) =>
    url.startsWith("/api/accounts/3/scans") ? new Response(JSON.stringify(scans))
    : url.startsWith("/api/accounts/3/scan?date=2026-11-24")
      ? new Response(JSON.stringify({ date: "2026-11-24", state: "RAN", scanned_at: null, sources: ["yahoo"], markets: ["US"],
          top_n: 6, retrying: false, failed: [], pending: [], picks: [], buy_signals: 0 }))
    : url.startsWith("/api/accounts/3/ledger") ? new Response("[]") : new Response("{}", { status: 404 }));
  vi.stubGlobal("fetch", fetchMock);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText("1 pick · IBKR · 1 buy signal")).toBeInTheDocument();
  expect(screen.getByText("2 picks · IBKR · buy signals checked at the close")).toBeInTheDocument();
  expect(screen.getByText("6 picks · Yahoo · 0 buy signals")).toBeInTheDocument();
  expect(screen.getByText("Didn't run · No market data")).toBeInTheDocument();
  expect(screen.getByText("Running late")).toBeInTheDocument();
  expect(screen.queryByText("22 Nov")).not.toBeInTheDocument();
  await userEvent.click(screen.getAllByRole("button", { name: "See picks" })[2]);
  expect(await screen.findByText("Picks · 24 Nov")).toBeInTheDocument();
});
