import { act, screen, waitFor, within } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import { setLastAccount } from "../account";
import { renderRoutes } from "../testing/router";
import { pick, picked } from "../testing/pick";
import NewAccount from "./NewAccount";

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof api>()),
  getAccounts: vi.fn(), getAccountDefaults: vi.fn(), getAccountSettings: vi.fn(), getDaySettings: vi.fn(), getWatchlists: vi.fn(),
  getStrategiesFull: vi.fn(), getDayStrategies: vi.fn(), getDayScans: vi.fn(), createAccount: vi.fn(), patchAccount: vi.fn(),
}));
const m = vi.mocked(api);

const settings = (over: Partial<api.AccountSettings> = {}): api.AccountSettings => ({
  name: "TFSA growth", platform: "Wealthsimple", risk_pct: "1", concentration_pct: "10", stop_pct: "8",
  commission_per_trade: "0", fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [5], auto_trade: true,
  short_enabled: false, short_margin_pct: "50", borrow_fee_pct: "3", short_stop_pct: "10", max_short_pct: null,
  watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, ...over,
});
const day: api.DaySettings = {
  max_daily_loss_kind: "CAD", max_daily_loss_value: "500", also_sell_on_loss_limit: false, max_trades_per_day: 10,
  max_open_positions: 3, max_position_pct: "25", no_buys_after: "15:30", slippage_pct: "0.05", sell_at_close: true,
};
const defaults = (kind: api.AccountKind): api.AccountDefaults => {
  const { name: _n, platform: _p, ...rest } = kind === "DAY"
    ? settings({ risk_pct: "0.5", strategy_ids: [], auto_trade: false, watchlists_all: false, scan_on: true })
    : settings({ risk_pct: "1.25", auto_trade: false });
  return { settings: rest, day_settings: kind === "DAY" ? { ...day, max_daily_loss_kind: "PCT", max_daily_loss_value: "2", max_trades_per_day: 8 } : null };
};
const acct = (id: number, name: string, kind: api.AccountKind): api.AccountSummary =>
  ({ id, name, platform: "", total_cad: "1000", change_pct: null, kind });

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  m.getAccounts.mockResolvedValue([acct(1, "TFSA growth", "INVESTING"), acct(2, "Margin", "INVESTING"), acct(3, "Day desk", "DAY")]);
  m.getAccountSettings.mockImplementation(async (id) =>
    id === 1 ? settings()
    : id === 2 ? settings({ name: "Margin", platform: "", risk_pct: "2" })
    : settings({ name: "Day desk", platform: "", strategy_ids: [9], risk_pct: "0.5", scan_on: true }));
  m.getDaySettings.mockResolvedValue(day);
  m.getAccountDefaults.mockImplementation(async (kind) => defaults(kind));
  m.getWatchlists.mockResolvedValue([]);
  m.getStrategiesFull.mockResolvedValue([
    { id: 5, name: "RSI 2 pullback", definition: null } as unknown as api.StrategyRow,
  ]);
  m.getDayStrategies.mockResolvedValue([]);
  m.getDayScans.mockResolvedValue([]);
  m.createAccount.mockResolvedValue({ id: 99, name: "New", platform: "", total_cad: "0", change_pct: null });
  m.patchAccount.mockImplementation(async (_id, body) => ({ ...settings(), ...body }) as api.AccountSettings);
});

const routes = [
  { path: "/accounts/new", element: <NewAccount /> },
  { path: "/a/:accountId", element: <p>account home</p> },
  { path: "/a/:accountId/settings", element: <p>settings page</p> },
  { path: "/all", element: <p>all accounts</p> },
];
const open = async () => {
  const r = renderRoutes(routes, "/accounts/new");
  await screen.findByRole("heading", { level: 2, name: "New account" });
  return r;
};
const line = (title: string) => screen.getByRole("button", { name: `Change ${title}` }).closest("li")!;
const foot = () => screen.getByRole("region", { name: "Create" });
const sourceTag = () => screen.getByRole("combobox", { name: "Settings from" }).querySelector(".sp-tag")?.textContent ?? null;

describe("NewAccount page", () => {
  it("defaults to investing with the basics and the Defaults source, even with a last used account", async () => {
    setLastAccount(2);
    await open();
    expect(screen.getByText("Paper money only. You can change everything later in its settings.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "‹ All accounts" })).toHaveAttribute("href", "/all");
    const kinds = screen.getByRole("radiogroup", { name: "Kind of account" });
    expect(within(kinds).getByRole("radio", { name: /Investing/ })).toHaveAttribute("aria-checked", "true");
    expect(within(kinds).getByRole("radio", { name: /Day trading/ })).toHaveAttribute("aria-checked", "false");
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
    expect(screen.getByLabelText("Platform")).toHaveAttribute("placeholder", "Wealthsimple");
    expect(screen.getByLabelText("Starting cash")).toBeInTheDocument();
    expect(screen.getByText("Empty for the default from Settings")).toBeInTheDocument();
    await waitFor(() => expect(picked("Settings from")).toBe("Defaults"));
    expect(m.getAccountDefaults).toHaveBeenCalledWith("INVESTING");
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25% · 10% · 8%"));
    expect(line("Strategies")).toHaveTextContent("1");
    expect(sourceTag()).toBeNull();
    expect(screen.queryByRole("button", { name: /^Reset to/ })).toBeNull();
    expect(line("Shorting")).toHaveTextContent("Off");
    expect(screen.queryByRole("button", { name: "Change Day limits" })).toBeNull();
    expect(foot()).toHaveTextContent("Opens the new account's Home when it's ready.");
  });

  it("lists Defaults first, then the accounts of the kind", async () => {
    await open();
    await userEvent.click(screen.getByRole("combobox", { name: "Settings from" }));
    const opts = within(screen.getByRole("listbox", { name: "Settings from" })).getAllByRole("option");
    expect(opts.map((o) => o.dataset.value)).toEqual(["0", "1", "2"]);
    expect(opts[0]).toHaveTextContent("What a new account starts with");
  });

  it("marks a changed source Custom and Reset to restores it", async () => {
    await open();
    await pick("Settings from", 2);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("2% · 10% · 8%"));
    expect(sourceTag()).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Change Sizing" }));
    const risk = screen.getByLabelText("Risk per trade");
    await userEvent.clear(risk);
    await userEvent.type(risk, "3");
    expect(picked("Settings from")).toBe("Margin");
    expect(sourceTag()).toBe("Custom");
    await userEvent.click(screen.getByRole("button", { name: "Reset to Margin" }));
    expect(screen.queryByRole("region", { name: "Sizing" })).toBeNull();
    expect(line("Sizing")).toHaveTextContent("2% · 10% · 8%");
    expect(sourceTag()).toBeNull();
    expect(screen.queryByRole("button", { name: /^Reset to/ })).toBeNull();
    expect(foot()).toHaveTextContent("Opens the new account's Home when it's ready.");
  });

  it("choosing Defaults again discards the changes", async () => {
    await open();
    await pick("Settings from", 2);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("2%"));
    await userEvent.click(screen.getByRole("button", { name: "Change Sizing" }));
    await userEvent.clear(screen.getByLabelText("Risk per trade"));
    await userEvent.type(screen.getByLabelText("Risk per trade"), "3");
    await pick("Settings from", 0);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25% · 10% · 8%"));
    expect(sourceTag()).toBeNull();
    expect(foot()).not.toHaveTextContent("Changed from");
  });

  it("Defaults with no change posts only, with no PATCH", async () => {
    const { router } = await open();
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25%"));
    await userEvent.type(screen.getByLabelText("Name"), "Plain");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/a/99"));
    expect(m.createAccount).toHaveBeenCalledWith({ name: "Plain" });
    expect(m.patchAccount).not.toHaveBeenCalled();
  });

  it("Defaults with a change marks it Custom and PATCHes the change", async () => {
    const { router } = await open();
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25%"));
    await userEvent.click(screen.getByRole("button", { name: "Change Sizing" }));
    await userEvent.clear(screen.getByLabelText("Risk per trade"));
    await userEvent.type(screen.getByLabelText("Risk per trade"), "2.5");
    expect(sourceTag()).toBe("Custom");
    expect(foot()).toHaveTextContent("Changed from Defaults: Sizing");
    expect(screen.getByRole("button", { name: "Reset to Defaults" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "Tuned");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/a/99"));
    expect(m.patchAccount).toHaveBeenCalledWith(99, expect.objectContaining({ risk_pct: "2.5", strategy_ids: [5] }));
  });

  it("opens a group's card with Change, marks an edit and names it in the footer, and Done closes it", async () => {
    await open();
    await pick("Settings from", 2);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("2%"));
    await userEvent.click(screen.getByRole("button", { name: "Change Sizing" }));
    expect(screen.getByRole("region", { name: "Sizing" })).toBeInTheDocument();
    const risk = screen.getByLabelText("Risk per trade");
    await userEvent.clear(risk);
    await userEvent.type(risk, "1.5");
    expect(screen.getByRole("region", { name: "Sizing" })).toHaveAttribute("data-dirty", "true");
    expect(foot()).toHaveTextContent("Changed from Margin: Sizing");
    await userEvent.click(screen.getByRole("button", { name: "Done with Sizing" }));
    expect(screen.queryByRole("region", { name: "Sizing" })).toBeNull();
    expect(line("Sizing")).toHaveAttribute("data-dirty", "true");
    expect(line("Sizing")).toHaveTextContent("1.5% · 10% · 8%");
  });

  it("creates an investing account and copies the settings without name or platform", async () => {
    const { router } = await open();
    await pick("Settings from", 2);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("2%"));
    await userEvent.type(screen.getByLabelText("Name"), "TFSA dividends");
    await userEvent.type(screen.getByLabelText("Platform"), "Wealthsimple");
    await userEvent.type(screen.getByLabelText("Starting cash"), "25000");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/a/99"));
    expect(m.createAccount).toHaveBeenCalledWith({ name: "TFSA dividends", platform: "Wealthsimple", starting_cash_cad: "25000" });
    expect(m.patchAccount).toHaveBeenCalledTimes(1);
    const [id, body] = m.patchAccount.mock.calls[0];
    expect(id).toBe(99);
    expect(body).not.toHaveProperty("name");
    expect(body).not.toHaveProperty("platform");
    expect(body).toMatchObject({ risk_pct: "2", strategy_ids: [5], auto_trade: true, watchlists_all: true, short_enabled: false, fx_fee_value: "1.5" });
  });

  it("leaves out an empty platform and starting cash", async () => {
    await open();
    await pick("Settings from", 1);
    await userEvent.type(screen.getByLabelText("Name"), "Plain");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(m.createAccount).toHaveBeenCalledWith({ name: "Plain" }));
  });

  it("creates a day account with both cash amounts and the changed day limits", async () => {
    const { router } = await open();
    await userEvent.click(screen.getByRole("radio", { name: /Day trading/ }));
    expect(screen.getByLabelText("Starting cash, CAD")).toHaveValue(25000);
    expect(screen.getByLabelText("Starting cash, USD")).toHaveValue(25000);
    expect(screen.getByText("US stocks trade in USD with no conversion fee per trade.")).toBeInTheDocument();
    expect(screen.getByLabelText("Platform")).toHaveAttribute("placeholder", "Paper");
    await waitFor(() => expect(picked("Settings from")).toBe("Defaults"));
    await userEvent.click(screen.getByRole("combobox", { name: "Settings from" }));
    const opts = within(screen.getByRole("listbox", { name: "Settings from" })).getAllByRole("option");
    expect(opts.map((o) => o.dataset.value)).toEqual(["0", "3"]);
    await userEvent.keyboard("{Escape}");
    await pick("Settings from", 3);
    await waitFor(() => expect(line("Day limits")).toHaveTextContent("−C$500 · 10"));
    expect(screen.queryByRole("button", { name: "Change Sizing" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Change Day limits" }));
    const trades = screen.getByLabelText(/Max trades/);
    await userEvent.clear(trades);
    await userEvent.type(trades, "6");
    expect(foot()).toHaveTextContent("Changed from Day desk: Day limits");
    await userEvent.type(screen.getByLabelText("Name"), "Gap day");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/a/99"));
    expect(m.createAccount).toHaveBeenCalledWith(expect.objectContaining({
      name: "Gap day", kind: "DAY", starting_cash_cad: "25000", starting_cash_usd: "25000",
      day_settings: expect.objectContaining({ max_trades_per_day: 6, max_daily_loss_value: "500", max_daily_loss_kind: "CAD" }),
    }));
    expect(m.patchAccount).toHaveBeenCalledWith(99, expect.objectContaining({ strategy_ids: [9], risk_pct: "0.5", scan_on: true }));
  });

  it("an edit to another group leaves the day limits as the source has them, even after a refetch", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderRoutes(routes, "/accounts/new", qc);
    await screen.findByRole("heading", { level: 2, name: "New account" });
    await userEvent.click(screen.getByRole("radio", { name: /Day trading/ }));
    await pick("Settings from", 3);
    await waitFor(() => expect(line("Day limits")).toHaveTextContent("−C$500 · 10"));
    await userEvent.click(screen.getByRole("button", { name: "Change Fees" }));
    const com = screen.getByLabelText("Commission per trade (CAD)");
    await userEvent.clear(com);
    await userEvent.type(com, "1");
    expect(foot()).toHaveTextContent("Changed from Day desk: Fees");
    m.getDaySettings.mockResolvedValue({ ...day, max_trades_per_day: 7 });
    await act(() => qc.invalidateQueries({ queryKey: ["day-settings"] }));
    await waitFor(() => expect(line("Day limits")).toHaveTextContent("−C$500 · 7"));
    expect(foot()).toHaveTextContent("Changed from Day desk: Fees");
    expect(foot()).not.toHaveTextContent("Day limits");
  });

  it("switching kind resets the source to Defaults and closes open groups", async () => {
    await open();
    await pick("Settings from", 1);
    await waitFor(() => expect(line("Strategies")).toHaveTextContent("1"));
    await userEvent.click(screen.getByRole("button", { name: "Change Strategies" }));
    expect(screen.getByRole("region", { name: "Strategies" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /Day trading/ }));
    expect(screen.queryByRole("region", { name: "Strategies" })).toBeNull();
    await waitFor(() => expect(picked("Settings from")).toBe("Defaults"));
    expect(m.getAccountDefaults).toHaveBeenCalledWith("DAY");
    await waitFor(() => expect(line("Day limits")).toHaveTextContent("−2% · 8"));
    await userEvent.click(screen.getByRole("radio", { name: /Investing/ }));
    await waitFor(() => expect(picked("Settings from")).toBe("Defaults"));
  });

  it("changing the source reloads the lines and closes groups", async () => {
    await open();
    await pick("Settings from", 1);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1% · 10% · 8%"));
    await userEvent.click(screen.getByRole("button", { name: "Change Sizing" }));
    await pick("Settings from", 2);
    expect(screen.queryByRole("region", { name: "Sizing" })).toBeNull();
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("2% · 10% · 8%"));
  });

  it("with no account of the kind, offers only Defaults and posts the day defaults with no PATCH", async () => {
    m.getAccounts.mockResolvedValue([acct(1, "TFSA growth", "INVESTING")]);
    await open();
    await userEvent.click(screen.getByRole("radio", { name: /Day trading/ }));
    expect(screen.queryByText(/Starts with the defaults/)).toBeNull();
    await waitFor(() => expect(line("Day limits")).toHaveTextContent("−2% · 8"));
    await userEvent.click(screen.getByRole("combobox", { name: "Settings from" }));
    const opts = within(screen.getByRole("listbox", { name: "Settings from" })).getAllByRole("option");
    expect(opts.map((o) => o.dataset.value)).toEqual(["0"]);
    await userEvent.keyboard("{Escape}");
    await userEvent.type(screen.getByLabelText("Name"), "Gap day");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(m.createAccount).toHaveBeenCalled());
    const body = m.createAccount.mock.calls[0][0];
    expect(body).toMatchObject({ kind: "DAY", starting_cash_cad: "25000", starting_cash_usd: "25000" });
    expect(body.day_settings).toMatchObject({ max_daily_loss_kind: "PCT", max_daily_loss_value: "2", max_trades_per_day: 8 });
    expect(m.patchAccount).not.toHaveBeenCalled();
  });

  it("first run shows the welcome, the Wealthsimple import and no Cancel or back link", async () => {
    m.getAccounts.mockResolvedValue([]);
    await open();
    expect(screen.getByRole("heading", { name: "Welcome to invstr" })).toBeInTheDocument();
    expect(screen.getByText("Start with a paper account. It trades with pretend money on real prices, and nothing is ever sent to a broker.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Import from Wealthsimple instead/ })).toHaveAttribute("href", "/import/wealthsimple");
    expect(screen.queryByRole("link", { name: "Cancel" })).toBeNull();
    expect(screen.queryByRole("link", { name: "‹ All accounts" })).toBeNull();
    expect(screen.queryByText(/Starts with the defaults/)).toBeNull();
    await waitFor(() => expect(picked("Settings from")).toBe("Defaults"));
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25% · 10% · 8%"));
  });

  it("Cancel goes back to All accounts", async () => {
    await open();
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute("href", "/all");
    expect(screen.queryByRole("link", { name: /Import from Wealthsimple instead/ })).toBeNull();
  });

  it("requires a name and day cash above 0", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Name is required")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveAttribute("aria-invalid", "true");
    await userEvent.click(screen.getByRole("radio", { name: /Day trading/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Gap day");
    await userEvent.clear(screen.getByLabelText("Starting cash, USD"));
    await userEvent.type(screen.getByLabelText("Starting cash, USD"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Starting cash must be above 0 in both currencies")).toBeInTheDocument();
    expect(m.createAccount).not.toHaveBeenCalled();
  });

  it("opens a group with a broken field and blocks Create", async () => {
    await open();
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25%"));
    await userEvent.click(screen.getByRole("button", { name: "Change Sizing" }));
    await userEvent.clear(screen.getByLabelText("Risk per trade"));
    await userEvent.click(screen.getByRole("button", { name: "Done with Sizing" }));
    await userEvent.type(screen.getByLabelText("Name"), "X");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Risk % must be between 0 and 100")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Sizing" })).toBeInTheDocument();
    expect(m.createAccount).not.toHaveBeenCalled();
  });

  it("says the account was created when its settings could not be saved", async () => {
    m.patchAccount.mockRejectedValue(new Error("boom"));
    const { router } = await open();
    await pick("Settings from", 1);
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1% · 10% · 8%"));
    await userEvent.type(screen.getByLabelText("Name"), "X");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/The account was created, but its settings could not be saved: boom/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /settings page/ })).toHaveAttribute("href", "/a/99/settings");
    expect(router.state.location.pathname).toBe("/accounts/new");
    expect(screen.getByRole("button", { name: "Create account" })).toBeDisabled();
  });

  it("moves between the kind cards with the arrow keys", async () => {
    await open();
    const inv = screen.getByRole("radio", { name: /Investing/ });
    inv.focus();
    await userEvent.keyboard("{ArrowRight}");
    const dayCard = screen.getByRole("radio", { name: /Day trading/ });
    expect(dayCard).toHaveAttribute("aria-checked", "true");
    expect(dayCard).toHaveFocus();
    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByRole("radio", { name: /Investing/ })).toHaveAttribute("aria-checked", "true");
  });
  it("keeps Create disabled while the Defaults load", async () => {
    m.getAccountDefaults.mockImplementation(() => new Promise(() => {}));
    await open();
    await userEvent.type(screen.getByLabelText("Name"), "X");
    expect(screen.getByText("Loading its settings…")).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Create account" });
    expect(btn).toBeDisabled();
    await userEvent.click(btn);
    expect(m.createAccount).not.toHaveBeenCalled();
  });

  it("shows a failed source load with Try again and keeps Create disabled", async () => {
    m.getAccountSettings.mockRejectedValueOnce(new Error("down"));
    await open();
    await pick("Settings from", 1);
    expect(await screen.findByText(/Could not load its settings: down/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "X");
    expect(screen.getByRole("button", { name: "Create account" })).toBeDisabled();
    expect(m.createAccount).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1% · 10% · 8%"));
    expect(screen.getByRole("button", { name: "Create account" })).toBeEnabled();
  });

  it("shows a failed Defaults load with Try again and keeps Create disabled", async () => {
    m.getAccountDefaults.mockRejectedValueOnce(new Error("down"));
    await open();
    expect(await screen.findByText(/Could not load its settings: down/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "X");
    expect(screen.getByRole("button", { name: "Create account" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(line("Sizing")).toHaveTextContent("1.25% · 10% · 8%"));
    expect(screen.getByRole("button", { name: "Create account" })).toBeEnabled();
  });

});
