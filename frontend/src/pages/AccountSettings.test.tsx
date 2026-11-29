import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import { renderRoutes } from "../testing/router";
import { RootRedirect } from "../App";
import AccountSettings from "./AccountSettings";

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof api>()),
  getAccounts: vi.fn(), getAccountSettings: vi.fn(), getDaySettings: vi.fn(), getDashboard: vi.fn(),
  getWatchlists: vi.fn(), getStrategiesFull: vi.fn(), getDayStrategies: vi.fn(), getDayScans: vi.fn(),
  patchAccount: vi.fn(), patchDaySettings: vi.fn(), deleteAccount: vi.fn(),
}));
const m = vi.mocked(api);

const settings = (over: Partial<api.AccountSettings> = {}): api.AccountSettings => ({
  name: "TFSA growth", platform: "Wealthsimple", risk_pct: "1", concentration_pct: "10", stop_pct: "8",
  commission_per_trade: "0", fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [], auto_trade: false,
  short_enabled: false, short_margin_pct: "50", borrow_fee_pct: "3", short_stop_pct: "10", max_short_pct: null,
  watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US"], scan_top_n: 10, ...over,
});
const day: api.DaySettings = {
  max_daily_loss_kind: "CAD", max_daily_loss_value: "500", also_sell_on_loss_limit: false, max_trades_per_day: 10,
  max_open_positions: 3, max_position_pct: "25", no_buys_after: "15:30", slippage_pct: "0.05", sell_at_close: true,
};
const dash = (total: string) => ({
  account: { total_cad: total, cad_cash: "8240.12", usd_cash: "100", buying_power: { CAD: "8000", USD: "100" } },
}) as unknown as api.Dashboard;

beforeEach(() => {
  vi.clearAllMocks();
  m.getAccounts.mockResolvedValue([
    { id: 1, name: "TFSA growth", platform: "Wealthsimple", total_cad: "52418", change_pct: null, kind: "INVESTING" },
    { id: 2, name: "Margin", platform: "", total_cad: "1000", change_pct: null, kind: "INVESTING" },
    { id: 3, name: "Day desk", platform: "", total_cad: "24880", change_pct: null, kind: "DAY" },
  ]);
  m.getAccountSettings.mockImplementation(async (id) =>
    id === 1 ? settings() : id === 2 ? settings({ name: "Margin", platform: "", risk_pct: "2" }) : settings({ name: "Day desk", platform: "" }));
  m.getDaySettings.mockResolvedValue(day);
  m.getDashboard.mockImplementation(async (id) => dash(id === 3 ? "24880" : "52418"));
  m.getWatchlists.mockResolvedValue([]);
  m.getStrategiesFull.mockResolvedValue([]);
  m.getDayStrategies.mockResolvedValue([]);
  m.getDayScans.mockResolvedValue([]);
  m.patchAccount.mockImplementation(async (_id, body) => ({ ...settings(), ...body }) as api.AccountSettings);
  m.patchDaySettings.mockResolvedValue(day);
  m.deleteAccount.mockResolvedValue(undefined);
});

function Away() {
  return <div><p>account home</p><Link to="/a/2/settings">to 2</Link></div>;
}
const routes = [
  { path: "/a/:accountId/settings", element: <AccountSettings /> },
  { path: "/a/:accountId", element: <Away /> },
  { path: "/", element: <p>root page</p> },
];
const open = async (path: string) => {
  const r = renderRoutes(routes, path);
  await screen.findByRole("region", { name: "General" });
  return r;
};
const sectionIds = () => [...document.querySelectorAll("section.set-sec")].map((s) => s.id);
const nav = () => within(screen.getByRole("navigation", { name: "Sections" }));

describe("AccountSettings page", () => {
  it("shows the investing header and sections in order, without Day limits", async () => {
    await open("/a/1/settings");
    expect(screen.getByRole("heading", { level: 2, name: "Account settings" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "‹ TFSA growth" })).toHaveAttribute("href", "/a/1");
    expect(screen.getByText("Investing account · Wealthsimple")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Import holdings/ })).toHaveAttribute("href", "/accounts/1/import");
    expect(sectionIds()).toEqual(["general", "stocks", "strategies", "sizing", "fees", "shorting", "cash", "delete"]);
  });

  it("shows Day limits and no Sizing or Import on a day account", async () => {
    await open("/a/3/settings");
    expect(screen.getByText("Day-trading account")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Import holdings/ })).toBeNull();
    expect(sectionIds()).toEqual(["general", "stocks", "strategies", "limits", "fees", "shorting", "cash", "delete"]);
    expect(nav().getByRole("link", { name: /Day limits/ })).toHaveTextContent("−C$500 · 10");
  });

  it("shows each section's value in the list", async () => {
    await open("/a/1/settings");
    expect(nav().getByRole("link", { name: /Sizing/ })).toHaveTextContent("1% · 10% · 8%");
    expect(nav().getByRole("link", { name: /Shorting/ })).toHaveTextContent("Off");
    expect(nav().getByRole("link", { name: /Stocks/ })).toHaveTextContent("All lists · no scan");
    expect(nav().getByRole("link", { name: /Fees/ })).toHaveTextContent("C$0 · 1.5%");
    await waitFor(() => expect(nav().getByRole("link", { name: /Cash/ })).toHaveTextContent("C$8,240"));
  });

  it("shows the save bar and a dot for an edit, and Discard restores", async () => {
    await open("/a/1/settings");
    expect(screen.queryByText(/unsaved change/)).toBeNull();
    const risk = screen.getByLabelText("Risk per trade");
    await userEvent.clear(risk);
    await userEvent.type(risk, "1.5");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Save" })).toHaveTextContent("1 unsaved change · Sizing");
    expect(nav().getByRole("link", { name: /Sizing/ })).toHaveAttribute("data-dirty", "true");
    expect(screen.getByRole("region", { name: "Sizing" })).toHaveAttribute("data-dirty", "true");
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.getByLabelText("Risk per trade")).toHaveValue(1);
    expect(screen.queryByText(/unsaved change/)).toBeNull();
  });

  it("saves the form, shows Saved. and hides the bar", async () => {
    await open("/a/1/settings");
    const risk = screen.getByLabelText("Risk per trade");
    await userEvent.clear(risk);
    await userEvent.type(risk, "1.5");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.patchAccount).toHaveBeenCalledWith(1, expect.objectContaining({ risk_pct: "1.5", name: "TFSA growth" })));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(screen.queryByText(/unsaved change/)).toBeNull();
    expect(m.patchDaySettings).not.toHaveBeenCalled();
  });

  it("saves day limits too on a day account", async () => {
    await open("/a/3/settings");
    await userEvent.clear(screen.getByLabelText("Platform"));
    await userEvent.type(screen.getByLabelText("Platform"), "IBKR");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.patchDaySettings).toHaveBeenCalledWith(3, expect.objectContaining({ max_daily_loss_value: "500" })));
    expect(m.patchAccount).toHaveBeenCalledWith(3, expect.objectContaining({ platform: "IBKR" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("blocks Save with an invalid field and shows the message under it", async () => {
    await open("/a/1/settings");
    await userEvent.clear(screen.getByLabelText("Risk per trade"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(within(screen.getByRole("region", { name: "Sizing" })).getByRole("alert")).toHaveTextContent("Risk % must be between 0 and 100");
    expect(m.patchAccount).not.toHaveBeenCalled();
  });

  it("never blocks a day account's Save on the hidden sizing fields", async () => {
    m.getAccountSettings.mockResolvedValue(settings({ name: "Day desk", risk_pct: "0" }));
    await open("/a/3/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.patchAccount).toHaveBeenCalled());
  });

  it("asks before leaving with changes; Leave without saving proceeds", async () => {
    const { router } = await open("/a/1/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    await act(() => router.navigate("/a/1"));
    const dlg = screen.getByRole("alertdialog", { name: "Save your changes?" });
    expect(dlg).toHaveTextContent("You changed General on TFSA growth.");
    expect(within(dlg).getByRole("button", { name: "Save and leave" })).toHaveFocus();
    await userEvent.click(within(dlg).getByRole("button", { name: "Leave without saving" }));
    expect(await screen.findByText("account home")).toBeInTheDocument();
    expect(m.patchAccount).not.toHaveBeenCalled();
  });

  it("Escape stays on the page", async () => {
    const { router } = await open("/a/1/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    await act(() => router.navigate("/a/1"));
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("heading", { name: "Account settings" })).toBeInTheDocument();
  });

  it("Save and leave saves, then proceeds", async () => {
    const { router } = await open("/a/1/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    await act(() => router.navigate("/a/1"));
    await userEvent.click(screen.getByRole("button", { name: "Save and leave" }));
    expect(await screen.findByText("account home")).toBeInTheDocument();
    expect(m.patchAccount).toHaveBeenCalledWith(1, expect.objectContaining({ platform: "Wealthsimple!" }));
  });

  it("does not ask for a hash change", async () => {
    const { router } = await open("/a/1/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    await userEvent.click(nav().getByRole("link", { name: /Fees/ }));
    expect(router.state.location.hash).toBe("#fees");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("flashes the card named in the hash", async () => {
    await open("/a/1/settings#shorting");
    await waitFor(() => expect(screen.getByRole("region", { name: "Shorting" })).toHaveClass("flash"));
  });

  it("goes to / after deleting", async () => {
    await open("/a/1/settings");
    await userEvent.click(screen.getByRole("button", { name: "Delete account" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete TFSA growth" }));
    expect(await screen.findByText("root page")).toBeInTheDocument();
  });

  it("after deleting, the real / redirect lands on another account, never the deleted one", async () => {
    localStorage.setItem("invstr.account", "1"); // the Shell's route effect stored the settings page's account
    const rs = [
      { path: "/a/:accountId/settings", element: <AccountSettings /> },
      { path: "/a/:accountId", element: <Away /> },
      { path: "/accounts", element: <p>accounts page</p> },
      { path: "/", element: <RootRedirect /> },
    ];
    const r = renderRoutes(rs, "/a/1/settings");
    await screen.findByRole("region", { name: "General" });
    // The refetch after the delete never answers, so only the cache decides where "/" goes.
    m.getAccounts.mockReturnValue(new Promise(() => {}));
    await userEvent.click(screen.getByRole("button", { name: "Delete account" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete TFSA growth" }));
    await screen.findByText("account home");
    expect(r.router.state.location.pathname).toBe("/a/2");
    expect(localStorage.getItem("invstr.account")).not.toBe("1");
  });

  it("loads the other account's values when the id changes", async () => {
    const { router } = await open("/a/1/settings");
    expect(screen.getByLabelText("Risk per trade")).toHaveValue(1);
    await act(() => router.navigate("/a/2/settings"));
    await waitFor(() => expect(screen.getByLabelText("Name")).toHaveValue("Margin"));
    expect(screen.getByLabelText("Risk per trade")).toHaveValue(2);
  });

  it("asks before switching to another account's settings with changes", async () => {
    const { router } = await open("/a/1/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    await act(() => router.navigate("/a/2/settings"));
    expect(screen.getByRole("alertdialog", { name: "Save your changes?" })).toBeInTheDocument();
  });

  it("does not ask after a plain save", async () => {
    const { router } = await open("/a/1/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    await act(() => router.navigate("/a/1"));
    expect(await screen.findByText("account home")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("a day-limit error blocks both saves and shows at the top of Day limits", async () => {
    await open("/a/3/settings");
    await userEvent.type(screen.getByLabelText("Platform"), "x");
    await userEvent.clear(screen.getByLabelText("Max daily loss value"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(within(screen.getByRole("region", { name: "Day limits" })).getByRole("alert")).toHaveTextContent("Max daily loss must be above 0");
    expect(m.patchAccount).not.toHaveBeenCalled();
    expect(m.patchDaySettings).not.toHaveBeenCalled();
  });

  it("flashes the live Stocks card once the watchlists arrive", async () => {
    let done: (v: api.Watchlist[]) => void = () => {};
    m.getWatchlists.mockReturnValue(new Promise((r) => { done = r; }));
    renderRoutes(routes, "/a/1/settings#stocks");
    await screen.findByRole("region", { name: "General" });
    const card = document.getElementById("stocks")!;
    expect(card).not.toHaveClass("flash");
    await act(async () => done([]));
    expect(document.getElementById("stocks")).toBe(card);
    await waitFor(() => expect(card).toHaveClass("flash"));
  });

  it("scrolls to #delete only once the content above has loaded", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    let done: (v: api.Dashboard) => void = () => {};
    m.getDashboard.mockReturnValue(new Promise((r) => { done = r; }));
    renderRoutes(routes, "/a/1/settings#delete");
    await screen.findByRole("region", { name: "General" });
    await act(async () => {});
    expect(scroll).not.toHaveBeenCalled();
    await act(async () => done(dash("52418")));
    await waitFor(() => expect(scroll).toHaveBeenCalled());
    expect(scroll.mock.contexts[0]).toBe(screen.getByRole("region", { name: "Delete account" }));
    expect(screen.getByRole("region", { name: "Delete account" })).toHaveClass("flash");
    delete (Element.prototype as Partial<Element>).scrollIntoView;
  });

  it("keeps an assigned archived strategy on save and does not list it", async () => {
    m.getAccountSettings.mockImplementation(async () => settings({ strategy_ids: [1, 9] }));
    m.getStrategiesFull.mockResolvedValue([
      { id: 1, name: "RSI", definition: null }, { id: 2, name: "SMA", definition: null },
    ] as unknown as api.StrategyRow[]);
    await open("/a/1/settings");
    const sec = within(screen.getByRole("region", { name: "Strategies" }));
    expect(await sec.findByText("RSI")).toBeInTheDocument();
    expect(sec.getAllByRole("button", { name: /^Remove / })).toHaveLength(1);
    await userEvent.click(sec.getByRole("button", { name: /Add strategies/ }));
    const picker = within(screen.getByRole("listbox"));
    await userEvent.click(picker.getByText("SMA"));
    await userEvent.keyboard("{Escape}");
    expect(sec.getAllByRole("button", { name: /^Remove / }).map((b) => b.getAttribute("aria-label"))).toEqual(["Remove RSI", "Remove SMA"]);
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(m.patchAccount).toHaveBeenCalled());
    const ids = m.patchAccount.mock.calls[0][1].strategy_ids as number[];
    expect([...ids].sort()).toEqual([1, 2, 9]);
  });

  it("lists day strategies on a day account and investing ones on an investing account", async () => {
    m.getStrategiesFull.mockResolvedValue([{ id: 1, name: "RSI", definition: null }] as unknown as api.StrategyRow[]);
    m.getDayStrategies.mockResolvedValue([
      { id: 7, name: "ORB + VWAP", rules_text: "1-min bars", definition: {} },
    ] as unknown as api.DayStrategyRow[]);
    const r = await open("/a/3/settings");
    await userEvent.click(within(screen.getByRole("region", { name: "Strategies" })).getByRole("button", { name: /Add strategies/ }));
    expect(within(screen.getByRole("listbox")).getByText("ORB + VWAP")).toBeInTheDocument();
    expect(m.getDayStrategies).toHaveBeenCalled();
    expect(m.getStrategiesFull).not.toHaveBeenCalled();
    r.unmount();
    vi.clearAllMocks();
    m.getDaySettings.mockResolvedValue(day);
    await open("/a/1/settings");
    await userEvent.click(within(screen.getByRole("region", { name: "Strategies" })).getByRole("button", { name: /Add strategies/ }));
    expect(within(screen.getByRole("listbox")).getByText("RSI")).toBeInTheDocument();
    expect(m.getStrategiesFull).toHaveBeenCalled();
    expect(m.getDayStrategies).not.toHaveBeenCalled();
    expect(m.getDaySettings).not.toHaveBeenCalled();
  });
});
