import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Shell from "./Shell";

const accounts = [
  { id: 1, name: "Paper account", platform: "", total_cad: "104320.18", change_pct: "4.32" },
  { id: 2, name: "RSI swing", platform: "Questrade", total_cad: "5000.00", change_pct: null },
];

const status = {
  ibkr_enabled: true, running: false, notifications: [], dismissed: [],
  gateway: { connected: true, checked_at: new Date().toISOString(), last_connected_at: null,
    relogin_due_at: "2026-11-29T06:00:00Z", relogin_warning: false },
  last_run: { id: 1, market_date: "2026-11-20", started_at: "", finished_at: "", status: "OK", sources: [],
    late: false, missing_symbols: [], message: "" },
};

function Where() { return <div data-testid="where">{useLocation().pathname}</div>; }

function setup(path = "/a/1", list: object[] = accounts) {
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/accounts") return ok(list);
    if (url === "/api/status") return ok(status);
    if (url === "/api/runs" && init?.method === "POST") return ok({ status: "started" });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchFn);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Shell aside={<p>ticket here</p>}><Routes><Route path="*" element={<Where />} /></Routes></Shell>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return fetchFn;
}

beforeEach(() => { localStorage.clear(); });

describe("Shell", () => {
  it("renders account switcher with accounts", async () => {
    setup();
    expect(await screen.findByText(/Paper account/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("RSI swing")).toBeInTheDocument();
    expect(within(menu).getByText("$5,000.00")).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: "All accounts" })).toHaveAttribute("href", "/accounts");
    expect(screen.getByText("ticket here")).toBeInTheDocument();
  });

  it("switching account navigates to /a/:id and stores it", async () => {
    setup();
    await screen.findByText(/Paper account/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /RSI swing/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/a/2");
    expect(localStorage.getItem("invstr.account")).toBe("2");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("pins the status with Run now and no theme switch", async () => {
    const fetchFn = setup();
    const box = await screen.findByRole("region", { name: "Status" });
    expect(within(box).getByText("IBKR connected")).toBeInTheDocument();
    expect(within(box).getByText("Prices updated")).toBeInTheDocument();
    expect(within(box).getByText("Fri 20 Nov")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Theme" })).not.toBeInTheDocument();
    await userEvent.click(within(box).getByRole("button", { name: "Run now" }));
    expect(fetchFn.mock.calls.some(([u, i]) => u === "/api/runs" && i?.method === "POST")).toBe(true);
  });

  it("phone status pill opens the status panel", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Status" }));
    const sheet = screen.getByRole("dialog", { name: "Status" });
    expect(within(sheet).getByRole("button", { name: "Run now" })).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("backdrop"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("the import page shows its account in the switcher", async () => {
    setup("/accounts/2/import");
    expect(await screen.findByText("RSI swing ▾")).toBeInTheDocument();
  });

  it("lists Strategies in both navs and no Settings in the tab bar", async () => {
    setup();
    await screen.findByText(/Paper account/);
    const side = screen.getByRole("navigation", { name: "Main" });
    const tabs = screen.getByRole("navigation", { name: "Tabs" });
    expect(within(side).getAllByRole("link").map((a) => a.textContent))
      .toEqual(["Home", "Activity", "Watchlists", "Strategies", "Replays", "Accounts", "Settings"]);
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent))
      .toEqual(["Home", "Activity", "Lists", "Strategies", "Replays", "Accounts"]);
  });

  it("shows Day trading only when a DAY account exists", async () => {
    setup("/a/1", [...accounts, { id: 3, name: "Day", platform: "", total_cad: "1", change_pct: null, kind: "DAY" }]);
    const side = screen.getByRole("navigation", { name: "Main" });
    expect(await within(side).findByRole("link", { name: "Day trading" })).toHaveAttribute("href", "/day");
    expect(within(screen.getByRole("navigation", { name: "Tabs" })).getByRole("link", { name: "Day" })).toBeInTheDocument();
  });

  it("lists DAY accounts under Day trading, linking to /day/:id, not as investing accounts", async () => {
    setup("/a/1", [...accounts, { id: 3, name: "ORB test", platform: "", total_cad: "1", change_pct: null, kind: "DAY" }]);
    await screen.findByText(/Paper account/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("Day trading")).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: /ORB test/ })).toHaveAttribute("href", "/day/3");
    expect(within(menu).getAllByRole("menuitem").filter((m) => m.tagName === "BUTTON").map((m) => m.textContent))
      .not.toContainEqual(expect.stringContaining("ORB test"));
  });
});
