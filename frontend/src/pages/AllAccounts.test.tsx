import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation } from "react-router-dom";
import AllAccounts from "./AllAccounts";
import Spark from "../components/Spark";
import { pick, picked } from "../testing/pick";
import type { Overview, OverviewAccount } from "../api";

vi.mock("../components/ValueChart", () => ({ default: ({ points }: { points: unknown[] }) => <div data-testid="chart">{points.length}</div> }));

const base = { platform: "", change_pct: "1.00", spark: ["100", "110"], plan_items: 0, investing: null, day: null };
const acct = (o: Partial<OverviewAccount> & { id: number; name: string }): OverviewAccount =>
  ({ ...base, kind: "INVESTING", total_cad: "1000.00", today_change_cad: "0.00", since_start_cad: "0.00", ...o });

const accounts: OverviewAccount[] = [
  acct({ id: 1, name: "TFSA", total_cad: "30000.00", today_change_cad: "10.00", since_start_cad: "500.00",
    investing: { holdings: 3, orders: 1, auto_trade: true } }),
  acct({ id: 2, name: "RRSP", total_cad: "20000.00", today_change_cad: "90.00", since_start_cad: "-50.00", plan_items: 2,
    investing: { holdings: 1, orders: 0, auto_trade: false } }),
  acct({ id: 7, name: "Day A", kind: "DAY", total_cad: "25000.00", today_change_cad: "-20.00", since_start_cad: "100.00",
    day: { open: 0, open_limit: 5, trades: 1, trades_limit: 10, loss_used: "0.00", loss_limit: "500.00", loss_hit: false } }),
  acct({ id: 8, name: "Day B", kind: "DAY", total_cad: "5000.00", today_change_cad: "-5.00", since_start_cad: "-10.00",
    day: { open: 2, open_limit: 5, trades: 4, trades_limit: 10, loss_used: "500.00", loss_limit: "500.00", loss_hit: true } }),
];
const holding = (i: number) => ({ symbol_id: i, ticker: `T${i}`, currency: "CAD" as const, direction: "LONG" as const, shares: "10", value_cad: String(1000 - i),
  pct_of_total: "1.0", day_change_pct: "0.50", accounts: [{ id: 1, name: "TFSA" }] });
const overview: Overview = {
  total: { total_cad: "80000.00", today_change_cad: "75.00", since_start_cad: "540.00", change_pct: "0.68" },
  groups: {
    INVESTING: { total_cad: "50000.00", today_change_cad: "100.00", since_start_cad: "450.00", count: 2 },
    DAY: { total_cad: "30000.00", today_change_cad: "-25.00", since_start_cad: "90.00", count: 2 },
  },
  accounts, holdings: Array.from({ length: 8 }, (_, i) => holding(i + 1)),
};
const notice = { key: "k1", tone: "warn", title: "Prices missing", detail: "AAPL has no price", tickers: [], actions: [] };

function setup() {
  const urls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    urls.push(url);
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/overview") return ok(overview);
    if (url.startsWith("/api/overview/history")) return ok([{ date: "2026-11-01", total_cad: "1" }, { date: "2026-11-02", total_cad: "2" }]);
    if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [notice], dismissed: [] });
    return new Response("{}", { status: 404 });
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AllAccounts /></MemoryRouter>
    </QueryClientProvider>,
  );
  return urls;
}

const rowNames = () => screen.getAllByRole("row").map((r) => r.querySelector("th")?.textContent ?? "");

beforeEach(() => { try { localStorage.clear(); } catch { /* none */ } });

it("shows the combined total, today's change and the chart", async () => {
  setup();
  expect(await screen.findByText("$80,000.00")).toBeInTheDocument();
  expect(screen.getByText(/\$75\.00/)).toBeInTheDocument();
  expect(await screen.findByTestId("chart")).toHaveTextContent("2");
});

it("groups accounts with subtotals and collapses a group", async () => {
  const user = userEvent.setup();
  setup();
  const toggle = await screen.findByRole("button", { name: /^Investing, 2 accounts/ });
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText("$50,000.00")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "TFSA" })).toBeInTheDocument();
  await user.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("link", { name: "TFSA" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Day A" })).toBeInTheDocument();
});

it("sorts by today's change", async () => {
  const user = userEvent.setup();
  setup();
  await screen.findByRole("link", { name: "TFSA" });
  const names = () => screen.getAllByRole("link").map((l) => l.textContent).filter((t) => ["TFSA", "RRSP"].includes(t ?? ""));
  expect(names()).toEqual(["TFSA", "RRSP"]);
  const head = screen.getByRole("button", { name: /^Today/ });
  await user.click(head);
  expect(head.closest("th")).toHaveAttribute("aria-sort", "descending");
  expect(names()).toEqual(["RRSP", "TFSA"]);
  await user.click(head);
  expect(names()).toEqual(["TFSA", "RRSP"]);
});

it("filters to day accounts and refetches the chart for DAY", async () => {
  const urls = setup();
  await screen.findByRole("link", { name: "TFSA" });
  await pick("Show accounts", "DAY");
  expect(screen.queryByRole("link", { name: "TFSA" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Day A" })).toBeInTheDocument();
  expect(screen.getAllByText("$30,000.00")).toHaveLength(2); // the headline and the group subtotal
  // Holdings and Needs attention are not filtered by the toggle.
  expect(screen.getByRole("link", { name: "T1" })).toBeInTheDocument();
  expect(screen.getByText(/RRSP: 2 plan items/)).toBeInTheDocument();
  await vi.waitFor(() => expect(urls.some((u) => u.endsWith("range=1M&kind=DAY"))).toBe(true));
  expect(localStorage.getItem("all.kind")).toBe("DAY");
});

it("writes status text for each kind", async () => {
  setup();
  await screen.findByRole("link", { name: "TFSA" });
  expect(screen.getByText("3 holdings · 1 order waiting · auto trading")).toBeInTheDocument();
  expect(screen.getByText("1 holding")).toBeInTheDocument();
  expect(screen.getByText("0/5 open · 1/10 trades")).toBeInTheDocument();
  expect(screen.getByText("Loss limit hit")).toBeInTheDocument();
});

it("lists holdings in an aligned table, top 6 with Show all", async () => {
  const user = userEvent.setup();
  setup();
  const table = await screen.findByRole("table", { name: "Holdings across accounts" });
  for (const h of ["Stock", "Held in", "Shares", "Value", "Today"]) expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
  expect(within(table).getAllByRole("row")).toHaveLength(7); // header + 6
  expect(within(table).getAllByRole("row")[1]).toHaveTextContent(/T1.*TFSA.*10.*\$999\.00.*\+0\.5%/);
  await user.click(screen.getByRole("button", { name: "Show all 8" }));
  expect(within(table).getAllByRole("row")).toHaveLength(9);
});

it("links a holding to its first investing account, or to a day account without an anchor", async () => {
  const mixed = { ...overview, holdings: [
    { ...holding(1), ticker: "DAYFIRST", accounts: [{ id: 7, name: "Day A" }, { id: 2, name: "RRSP" }] },
    { ...holding(2), ticker: "DAYONLY", accounts: [{ id: 7, name: "Day A" }] },
  ] };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/overview") return ok(mixed);
    if (url === "/api/accounts/summary" || url === "/api/watchlists") return ok([]);
    if (url.startsWith("/api/overview/history")) return ok([]);
    return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AllAccounts /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("link", { name: "DAYFIRST" })).toHaveAttribute("href", "/stocks/DAYFIRST.TO");
  expect(screen.getByRole("link", { name: "Holding: DAYFIRST in RRSP" })).toHaveAttribute("href", "/a/2#holding-1");
  expect(screen.getByRole("link", { name: "DAYONLY" })).toHaveAttribute("href", "/stocks/DAYONLY.TO");
  expect(screen.getByRole("link", { name: "Holding: DAYONLY in Day A" })).toHaveAttribute("href", "/a/7");
  expect(document.querySelector("button a")).toBeNull();
});

it("puts needs-attention items above the accounts table, from notifications, plan items and loss limits", async () => {
  setup();
  const head = await screen.findByRole("heading", { name: "Needs attention" });
  const sec = head.parentElement?.parentElement as HTMLElement;
  expect(await within(sec).findByText("Prices missing")).toBeInTheDocument();
  expect(within(sec).getByText(/RRSP/)).toHaveTextContent("2 plan items");
  expect(within(sec).getByText(/Day B/)).toHaveTextContent("Loss limit hit");
  const accountsTable = screen.getByRole("table", { name: "Accounts" });
  expect(head.compareDocumentPosition(accountsTable) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("has no Needs attention section when nothing needs attention", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/overview") return ok({ ...overview, accounts: [accounts[0]] });
    if (url.startsWith("/api/overview/history")) return ok([]);
    if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
    return new Response("{}", { status: 404 });
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AllAccounts /></MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByRole("link", { name: "TFSA" });
  expect(screen.queryByRole("heading", { name: "Needs attention" })).toBeNull();
  expect(screen.queryByText(/Nothing needs attention/)).toBeNull();
});

it("filters with a Show accounts filter in the header that clears back to All", async () => {
  setup();
  await screen.findByRole("link", { name: "TFSA" });
  const head = within(document.querySelector(".phdr") as HTMLElement);
  expect(picked(head.getByRole("combobox", { name: "Show accounts" }))).toBe("All");
  await pick("Show accounts", "INVESTING");
  expect(screen.queryByRole("link", { name: "Day A" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Clear Show accounts" }));
  expect(picked("Show accounts")).toBe("All");
  expect(screen.getByRole("link", { name: "Day A" })).toBeInTheDocument();
});

it("opens an account from its row", async () => {
  setup();
  expect(await screen.findByRole("link", { name: "RRSP" })).toHaveAttribute("href", "/a/2");
  expect(rowNames().length).toBeGreaterThan(4);
});

describe("Spark", () => {
  it("draws nothing for fewer than 2 values and colours by direction", () => {
    const { container, rerender } = render(<Spark values={["1"]} />);
    expect(container.querySelector("svg")).toBeNull();
    rerender(<Spark values={["1", "2"]} />);
    expect(container.querySelector("polyline")).toHaveAttribute("stroke", "var(--up)");
    rerender(<Spark values={["2", "1"]} />);
    expect(container.querySelector("polyline")).toHaveAttribute("stroke", "var(--down)");
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });
});

it("keeps a notification's link, and says 1 account", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/overview") return ok({ ...overview, accounts: [accounts[0]], groups: { ...overview.groups, INVESTING: { ...overview.groups.INVESTING, count: 1 } } });
    if (url.startsWith("/api/overview/history")) return new Response("{}", { status: 500 });
    if (url === "/api/status") return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, dismissed: [],
      notifications: [{ ...notice, actions: [{ kind: "link", label: "Open", to: "/a/1#holding-5" }] }] });
    return new Response("{}", { status: 404 });
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AllAccounts /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/^1 account/)).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Prices missing" })).toHaveAttribute("href", "/a/1#holding-5");
  expect(await screen.findByText(/Could not load the chart/)).toBeInTheDocument();
  expect(screen.queryByText(/chart fills in/)).toBeNull();
});

it("lists a stock held long and short as two rows, the short tagged with its Today colour flipped", async () => {
  const both = { ...overview, holdings: [
    { ...holding(1), ticker: "SHOP", direction: "LONG" as const, day_change_pct: "-2.00" },
    { ...holding(1), ticker: "SHOP", direction: "SHORT" as const, value_cad: "-500.00", day_change_pct: "-2.00",
      accounts: [{ id: 2, name: "RRSP" }] },
  ] };
  const errors = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/overview") return ok(both);
    if (url === "/api/accounts/summary" || url === "/api/watchlists") return ok([]);
    if (url.startsWith("/api/overview/history")) return ok([]);
    return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AllAccounts /></MemoryRouter>
    </QueryClientProvider>,
  );
  const table = await screen.findByRole("table", { name: "Holdings across accounts" });
  const [, longRow, shortRow] = within(table).getAllByRole("row");
  expect(within(longRow).queryByText("Short")).toBeNull();
  expect(within(shortRow).getByText("Short")).toHaveClass("tag");
  expect(within(shortRow).getByText("-$500.00")).toBeInTheDocument();
  expect(within(longRow).getByText("-2.0%")).toHaveClass("dn");
  expect(within(shortRow).getByText("-2.0%")).toHaveClass("up");
  expect(errors.mock.calls.some((c) => String(c[0]).includes("same key"))).toBe(false);
  errors.mockRestore();
});

function Loc() { const l = useLocation(); return <p data-testid="loc">{l.pathname + l.hash}</p>; }

describe("account actions", () => {
  const setupOf = (o: object = {}) => ({ strategy_count: 3, watchlists_all: true, watchlist_count: 0, watchlist_ids: [], scan_on: false,
    scan_markets: [], scan_top_n: 20, auto_trade: true, day: null, ...o });
  const summary = [
    { account_id: 1, kind: "INVESTING", name: "TFSA", platform: "Wealthsimple", total_cad: "30000.00", change_pct: null, setup: setupOf(),
      created_by: "claude", reason: "Test account" },
    { account_id: 2, kind: "INVESTING", name: "RRSP", platform: "", total_cad: "20000.00", change_pct: null, setup: setupOf({ auto_trade: false, strategy_count: 1 }) },
    { account_id: 7, kind: "DAY", name: "Day A", platform: "", total_cad: "25000.00", change_pct: null,
      setup: setupOf({ day: { max_open_positions: 5, max_trades_per_day: 10 }, scan_on: true, scan_markets: ["US"], watchlists_all: false }) },
  ];
  function go() {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
      if (url === "/api/overview") return ok(overview);
      if (url.startsWith("/api/overview/history")) return ok([]);
      if (url === "/api/accounts/summary") return ok(summary);
      if (url === "/api/watchlists") return ok([]);
      return ok({ ibkr_enabled: false, gateway: null, last_run: null, running: false, notifications: [], dismissed: [] });
    }));
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter><AllAccounts /><Loc /></MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("has Import from Wealthsimple and a primary New account link in the header", async () => {
    go();
    await screen.findByRole("link", { name: "TFSA" });
    const head = within(document.querySelector(".phdr") as HTMLElement);
    expect(head.getByRole("link", { name: "Import from Wealthsimple" })).toHaveAttribute("href", "/import/wealthsimple");
    const add = head.getByRole("link", { name: "New account" });
    expect(add).toHaveAttribute("href", "/accounts/new");
    expect(add).toHaveClass("btn-primary");
  });

  it("shows the setup line, platform tag and ByClaude on a row", async () => {
    go();
    const row = (await screen.findByRole("link", { name: "TFSA" })).closest("tr") as HTMLElement;
    await vi.waitFor(() => expect(row).toHaveTextContent("3 strategies"));
    expect(row).toHaveTextContent("auto trading on");
    expect(row).toHaveTextContent("Wealthsimple");
    expect(within(row).getByText("by Claude")).toHaveAttribute("title", "Test account");
    const rrsp = screen.getByRole("link", { name: "RRSP" }).closest("tr") as HTMLElement;
    expect(rrsp).toHaveTextContent("auto trading off");
    expect(rrsp).not.toHaveTextContent(/Claude/);
  });

  it("links Settings and offers Import holdings and Delete in the menu", async () => {
    const user = userEvent.setup();
    go();
    const row = within((await screen.findByRole("link", { name: "TFSA" })).closest("tr") as HTMLElement);
    expect(row.getByRole("link", { name: "Settings TFSA" })).toHaveAttribute("href", "/a/1/settings");
    await user.click(row.getByRole("button", { name: "More for TFSA" }));
    expect(screen.getByRole("menuitem", { name: "Import holdings" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Delete…" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Settings" })).toHaveClass("phone-only");
  });

  it("Delete… opens the account's settings at the delete section", async () => {
    const user = userEvent.setup();
    go();
    const row = within((await screen.findByRole("link", { name: "TFSA" })).closest("tr") as HTMLElement);
    await user.click(row.getByRole("button", { name: "More for TFSA" }));
    await user.click(screen.getByRole("menuitem", { name: "Delete…" }));
    expect(screen.getByTestId("loc")).toHaveTextContent("/a/1/settings#delete");
  });

  it("has no Import holdings for a day account and no actions on group rows", async () => {
    const user = userEvent.setup();
    go();
    const row = within((await screen.findByRole("link", { name: "Day A" })).closest("tr") as HTMLElement);
    await user.click(row.getByRole("button", { name: "More for Day A" }));
    expect(screen.queryByRole("menuitem", { name: "Import holdings" })).toBeNull();
    expect(screen.getByRole("menuitem", { name: "Delete…" })).toBeInTheDocument();
    const grp = document.querySelector("tr.grp") as HTMLElement;
    expect(within(grp).queryByRole("link")).toBeNull();
    expect(within(grp).queryByRole("button", { name: /More for/ })).toBeNull();
  });
});
