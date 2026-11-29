import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Shell from "./Shell";
import css from "../styles.css?raw";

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

describe("Shell styles", () => {
  it("keeps the account card a grid: the icon-button default is zero specificity and the card rule is scoped", () => {
    expect(css).toMatch(/^:where\(button:has\(> \.icon\), a:has\(> \.icon\)\) \{/m);
    expect(css).toMatch(/^\.acctsw \.acctsw-btn \{\s*display: grid; grid-template-columns: minmax\(0, 1fr\) auto;/m);
  });
});

describe("Shell", () => {
  it("shows the account name inside the switcher button as visible text", async () => {
    setup();
    const btn = await screen.findByRole("button", { name: "Switch account" });
    const name = await within(btn).findByText("Paper account");
    expect(name.closest(".sr-only")).toBeNull();
    expect(name.closest("[aria-hidden='true']")).toBeNull();
    expect(name.tagName).toBe("B");
    expect(within(btn).getByText("Investing")).toBeInTheDocument();
  });

  it("renders account switcher with accounts", async () => {
    setup();
    expect(await screen.findByText(/Paper account/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("RSI swing")).toBeInTheDocument();
    expect(within(menu).getByText("$5,000.00")).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: /All accounts/ })).toBeInTheDocument();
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
    expect(within(box).getByRole("button", { name: "Run now" })).toHaveClass("btn", "btn-secondary", "btn-sm");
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
    expect(await within(await screen.findByRole("button", { name: "Switch account" })).findByText("RSI swing")).toBeInTheDocument();
  });

  it("groups the sidebar nav and gives the phone bar five tabs", async () => {
    setup();
    await screen.findByText(/Paper account/);
    const side = screen.getByRole("navigation", { name: "Main" });
    const tabs = screen.getByRole("navigation", { name: "Tabs" });
    expect(within(side).getAllByRole("link").map((a) => a.textContent))
      .toEqual(["Home", "Activity", "Account settings", "Strategies", "Watchlists", "Replays", "Settings"]);
    expect(side).toHaveTextContent("This account");
    expect(side).toHaveTextContent("Workspace");
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent))
      .toEqual(["Home", "Activity", "Strategies", "Replays"]);
    expect(within(tabs).getAllByRole("link").length + within(tabs).getAllByRole("button").length).toBe(5);
  });

  it("More opens a sheet with Watchlists and Settings", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    const sheet = screen.getByRole("dialog", { name: "More" });
    expect(within(sheet).getByRole("link", { name: "Watchlists" })).toHaveFocus();
    expect(within(sheet).getByRole("link", { name: "Watchlists" })).toHaveAttribute("href", "/watchlists");
    expect(within(sheet).queryByRole("link", { name: "Accounts" })).not.toBeInTheDocument();
    expect(within(sheet).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
    await userEvent.click(within(sheet).getByRole("link", { name: "Settings" }));
    expect(screen.queryByRole("dialog", { name: "More" })).not.toBeInTheDocument();
  });

  it("hides This account on /all", async () => {
    setup("/all");
    await screen.findByRole("button", { name: "Switch account" });
    const side = screen.getByRole("navigation", { name: "Main" });
    expect(side).not.toHaveTextContent("This account");
    expect(screen.getByRole("button", { name: "Switch account" })).toHaveTextContent("Overview");
  });

  it("keeps the last account on workspace pages", async () => {
    localStorage.setItem("invstr.account", "2");
    setup("/strategies");
    const btn = await screen.findByRole("button", { name: "Switch account" });
    await waitFor(() => expect(btn).toHaveTextContent("RSI swing"));
    expect(btn).toHaveTextContent("Investing");
    const side = screen.getByRole("navigation", { name: "Main" });
    expect(within(side).getByRole("link", { name: "Home" })).toHaveAttribute("href", "/a/2");
    expect(within(side).getByRole("link", { name: "Activity" })).toHaveAttribute("href", "/a/2/activity");
    expect(within(side).getByRole("link", { name: "Account settings" })).toHaveAttribute("href", "/a/2/settings");
  });

  it("falls back to the first account when the stored one is gone", async () => {
    localStorage.setItem("invstr.account", "99");
    setup("/strategies");
    const btn = await screen.findByRole("button", { name: "Switch account" });
    await waitFor(() => expect(btn).toHaveTextContent("Paper account"));
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Home" })).toHaveAttribute("href", "/a/1");
    expect(localStorage.getItem("invstr.account")).toBe("99");
  });

  it("has no Day trading nav item", async () => {
    setup("/a/1", [...accounts, { id: 3, name: "Day", platform: "", total_cad: "1", change_pct: null, kind: "DAY" }]);
    await screen.findByText(/Paper account/);
    expect(within(screen.getByRole("navigation", { name: "Main" })).queryByRole("link", { name: "Day trading" })).not.toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Tabs" })).queryByRole("link", { name: "Day" })).not.toBeInTheDocument();
  });

  it("lists investing and day accounts in groups with today's change", async () => {
    setup("/a/1", [
      { ...accounts[0], today_change_cad: "12.00" },
      { id: 3, name: "ORB test", platform: "", total_cad: "900.00", change_pct: null, kind: "DAY", today_change_cad: "-4.50" },
    ]);
    await screen.findByText(/Paper account/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    const menu = screen.getByRole("menu");
    const inv = within(menu).getByRole("group", { name: "Investing" });
    const day = within(menu).getByRole("group", { name: "Day trading" });
    expect(within(inv).getByText("Paper account")).toBeInTheDocument();
    expect(within(inv).getByText("+$12.00")).toBeInTheDocument();
    expect(within(day).getByText("ORB test")).toBeInTheDocument();
    expect(within(day).getByText("-$4.50")).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: /All accounts/ })).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: "+ New account" })).toHaveAttribute("href", "/accounts/new");
    expect(within(menu).queryByRole("menuitem", { name: "Manage accounts" })).not.toBeInTheDocument();
    await userEvent.click(within(day).getByRole("menuitem", { name: /ORB test/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/a/3");
    expect(localStorage.getItem("invstr.account")).toBe("3");
  });

  it("All accounts goes to /all and the button says so", async () => {
    setup();
    await screen.findByText(/Paper account/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /All accounts/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/all");
    expect(screen.getByRole("button", { name: "Switch account" })).toHaveTextContent("All accounts");
  });

  it("on the new account page no account is selected, even after visiting one", async () => {
    localStorage.setItem("invstr.account", "1");
    setup("/accounts/new");
    await screen.findAllByRole("button", { name: "Switch account" });
    const btn = screen.getByRole("button", { name: "Switch account" });
    expect(btn).toHaveTextContent("New account");
    expect(btn).not.toHaveTextContent("Paper account");
    expect(screen.queryByRole("link", { name: "Account settings" })).not.toBeInTheDocument();
    await userEvent.click(btn);
    const menu = screen.getByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: "+ New account" })).toHaveClass("on");
    expect(within(menu).getByRole("menuitem", { name: /Paper account/ })).not.toHaveClass("on");
  });

  it("keeps All accounts chosen on workspace pages until an account is opened", async () => {
    localStorage.setItem("invstr.account", "1");
    setup("/all");
    const btn = await screen.findByRole("button", { name: "Switch account" });
    await waitFor(() => expect(btn).toHaveTextContent("All accounts"));
    for (const name of ["Strategies", "Replays", "Settings"]) {
      await userEvent.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name }));
      const b = screen.getByRole("button", { name: "Switch account" });
      expect(b).toHaveTextContent("All accounts");
      expect(b).not.toHaveTextContent("Paper account");
      expect(screen.queryByRole("link", { name: "Account settings" })).not.toBeInTheDocument();
    }
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /RSI swing/ }));
    await userEvent.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Strategies" }));
    expect(screen.getByRole("button", { name: "Switch account" })).toHaveTextContent("RSI swing");
  });

  it("a workspace page shows the last account when All accounts wasn't the last choice", async () => {
    localStorage.setItem("invstr.account", "1");
    setup("/strategies");
    const btn = await screen.findByRole("button", { name: "Switch account" });
    await waitFor(() => expect(btn).toHaveTextContent("Paper account"));
  });

  describe("live dot", () => {
    afterEach(() => vi.useRealTimers());
    const dayAcct = { id: 3, name: "ORB test", platform: "", total_cad: "900.00", change_pct: null, kind: "DAY" };
    it("marks day accounts live while the market is open", async () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2026-11-24T16:00:00Z")); // Tuesday 11:00 Toronto
      setup("/a/1", [...accounts, dayAcct]);
      await screen.findByText(/Paper account/);
      await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
      expect(screen.getByRole("menuitem", { name: /ORB test/ })).toHaveTextContent("live");
    });
    it("shows no live dot when the market is closed", async () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date("2026-11-22T16:00:00Z")); // Sunday
      setup("/a/1", [...accounts, dayAcct]);
      await screen.findByText(/Paper account/);
      await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
      expect(screen.getByRole("menuitem", { name: /ORB test/ })).not.toHaveTextContent("live");
    });
  });

  it("shows a search box over 8 accounts and filters by name", async () => {
    const many = Array.from({ length: 9 }, (_, i) => ({ id: i + 1, name: `Acct ${i + 1}`, platform: "", total_cad: "1.00", change_pct: null }));
    setup("/a/1", many);
    await screen.findByText(/Acct 1/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search accounts" }), "Acct 9");
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("Acct 9")).toBeInTheDocument();
    expect(within(menu).queryByText("Acct 2")).not.toBeInTheDocument();
  });

  it("has no search box with 8 accounts or fewer", async () => {
    setup();
    await screen.findByText(/Paper account/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });
});

describe("Shell switcher menu", () => {
  const open = async () => {
    await screen.findByText(/Paper account/);
    const card = screen.getByRole("button", { name: "Switch account" });
    await userEvent.click(card);
    return card;
  };
  it("renders in a portal outside the sidebar", async () => {
    setup();
    await open();
    const menu = screen.getByRole("menu");
    expect(menu.closest(".side")).toBeNull();
    expect(menu.parentElement).toBe(document.body);
  });
  it("closes on a press outside, and on choosing", async () => {
    setup();
    await open();
    await userEvent.click(document.body);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: /RSI swing/ }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("/a/2");
  });
  it("Escape closes after clicking outside and returns focus to the card", async () => {
    setup();
    const card = await open();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(card).toHaveFocus();
    await userEvent.click(card);
    await userEvent.click(within(screen.getByRole("menu")).getByText("Investing")); // focus drops to the body
    expect(document.body).toHaveFocus();
    expect(screen.getByRole("menu")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(card).toHaveFocus();
  });
  it("hides horizontal overflow on the sidebar", () => {
    expect(css).toMatch(/height: 100vh; overflow-y: auto; overflow-x: hidden;/);
  });
});

describe("Shell switcher label", () => {
  it("says Choose account when there are no accounts and not on /all", async () => {
    setup("/watchlists", []);
    const btn = await screen.findByRole("button", { name: "Switch account" });
    expect(btn).toHaveTextContent("Choose account");
    expect(btn).not.toHaveTextContent("All accounts");
  });
});

describe("Shell sidebar (desktop)", () => {
  const desktop = (on: boolean) => vi.stubGlobal("matchMedia", (q: string) => (
    { matches: on && q.includes("1100"), media: q, addEventListener() {}, removeEventListener() {} }));
  afterEach(() => { vi.unstubAllGlobals(); document.documentElement.style.removeProperty("--side-w"); });

  it("renders no resizer or collapse button below 1100px", async () => {
    desktop(false);
    setup();
    await screen.findByText(/Paper account/);
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Collapse sidebar" })).not.toBeInTheDocument();
  });

  it("resizes with the keyboard and resets on double-click", async () => {
    desktop(true);
    setup();
    const sep = await screen.findByRole("separator", { name: "Resize sidebar" });
    expect(sep).toHaveAttribute("aria-orientation", "vertical");
    expect(sep).toHaveAttribute("aria-valuemin", "180");
    expect(sep).toHaveAttribute("aria-valuemax", "320");
    expect(sep).toHaveAttribute("aria-valuenow", "208");
    sep.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(sep).toHaveAttribute("aria-valuenow", "224");
    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(sep).toHaveAttribute("aria-valuenow", "192");
    await userEvent.keyboard("{End}");
    expect(sep).toHaveAttribute("aria-valuenow", "320");
    expect(document.documentElement.style.getPropertyValue("--side-w")).toBe("320px");
    await userEvent.keyboard("{Home}");
    expect(sep).toHaveAttribute("aria-valuenow", "180");
    await userEvent.dblClick(sep);
    expect(sep).toHaveAttribute("aria-valuenow", "208");
    expect(JSON.parse(localStorage.getItem("invstr.sidebar")!).width).toBe(208);
  });

  it("collapses to a rail, keeps links reachable, and remembers it", async () => {
    desktop(true);
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Collapse sidebar" }));
    const expand = screen.getByRole("button", { name: "Expand sidebar" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(expand).toHaveFocus();
    expect(screen.getAllByRole("button", { name: /sidebar$/ })).toHaveLength(1);
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
    const link = within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Strategies" });
    expect(link).toHaveAttribute("title", "Strategies");
    expect(document.documentElement.style.getPropertyValue("--side-w")).toBe("60px");
    expect(await screen.findByRole("img", { name: /Status: .*IBKR connected/ })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Status" })).not.toBeInTheDocument();
    expect(await screen.findByText("PA")).toBeInTheDocument();
  });

  it("starts collapsed when saved, and expands again", async () => {
    desktop(true);
    localStorage.setItem("invstr.sidebar", JSON.stringify({ width: 250, collapsed: true }));
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Expand sidebar" }));
    expect(screen.getByRole("button", { name: "Collapse sidebar" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Collapse sidebar" })).toHaveFocus();
    expect(screen.getAllByRole("button", { name: /sidebar$/ })).toHaveLength(1);
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "250");
    expect(JSON.parse(localStorage.getItem("invstr.sidebar")!)).toEqual({ width: 250, collapsed: false });
  });
});
