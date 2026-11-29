import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { Watchlist } from "../../api";
import { DEFAULT_LIMITS } from "../DayLimitsFields";
import DayLimitsSection from "./DayLimitsSection";
import FeesSection from "./FeesSection";
import GeneralSection from "./GeneralSection";
import { SettingsSection } from "./Section";
import ShortingSection from "./ShortingSection";
import SizingSection from "./SizingSection";
import StocksSection from "./StocksSection";
import StrategiesSection from "./StrategiesSection";
import type { Form } from "./settingsForm";

const base: Form = {
  name: "Main", platform: "Questrade", risk_pct: "1", concentration_pct: "10", stop_pct: "8",
  commission_per_trade: "4.95", fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [1, 2], auto_trade: false,
  short_enabled: false, short_margin_pct: "50", borrow_fee_pct: "3", short_stop_pct: "10", max_short_pct: null,
  watchlists_all: true, watchlist_ids: [], scan_on: true, scan_markets: ["US"], scan_top_n: 10,
};
const wrap = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

describe("SettingsSection", () => {
  it("is a labelled section with title and description", () => {
    render(<SettingsSection id="fees" title="Fees" description="Charged." dirty><p>x</p></SettingsSection>);
    const s = screen.getByRole("region", { name: "Fees" });
    expect(s.id).toBe("fees");
    expect(s.className).toContain("set-sec");
    expect(screen.getByRole("heading", { level: 3, name: "Fees" })).toBeInTheDocument();
    expect(screen.getByText("Charged.")).toBeInTheDocument();
  });
});

describe("GeneralSection", () => {
  it("edits name and platform and shows the name error", async () => {
    const set = vi.fn();
    wrap(<GeneralSection f={base} set={set} errors={{ name: "Name is required" }} />);
    expect(screen.getByText(/The name shows in the account switcher/)).toBeInTheDocument();
    const name = screen.getByLabelText("Name");
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Name is required");
    await userEvent.type(name, "x");
    expect(set).toHaveBeenLastCalledWith({ ...base, name: "Mainx" });
    await userEvent.type(screen.getByLabelText("Platform"), "!");
    expect(set).toHaveBeenLastCalledWith({ ...base, platform: "Questrade!" });
  });
});

describe("StocksSection", () => {
  const lists: Watchlist[] = [];
  it("shows the description, hides the setting's own heading and the scan errors", () => {
    wrap(<StocksSection f={base} set={() => {}} errors={{ scan_markets: "Pick at least one market for the morning scan" }} lists={lists} />);
    expect(screen.getByText(/Strategies on this account only buy stocks from these sources/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 4 })).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("Pick at least one market");
  });
});

describe("StrategiesSection", () => {
  const strategies = [
    { id: 1, name: "Golden", text: "Buy when 50 > 200", direction: "LONG" as const },
    { id: 2, name: "Death", text: "Short on 50 < 200", direction: "SHORT" as const },
    { id: 3, name: "Breakout", text: "Buy 20-day high", direction: "LONG" as const },
  ];
  it("lists assigned strategies, removes one, adds one", async () => {
    const set = vi.fn();
    wrap(<StrategiesSection f={base} set={set} errors={{}} kind="INVESTING" strategies={strategies} />);
    expect(screen.getByText("Signals from these strategies show on Home. With automatic trading on, the daily run places their orders itself.")).toBeInTheDocument();
    expect(screen.getByText("Golden")).toBeInTheDocument();
    expect(screen.getByText("Buy when 50 > 200")).toBeInTheDocument();
    expect(screen.queryByText("Breakout")).toBeNull();
    expect(screen.getByText("Short")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Golden" }));
    expect(set).toHaveBeenLastCalledWith({ ...base, strategy_ids: [2] });
    await userEvent.click(screen.getByRole("button", { name: /Add strategies/ }));
    await userEvent.click(within(screen.getByRole("listbox")).getByText("Breakout"));
    expect(set).toHaveBeenLastCalledWith({ ...base, strategy_ids: [1, 2, 3] });
  });
  it("toggles auto trade with the kind's help line", async () => {
    const set = vi.fn();
    const { unmount } = wrap(<StrategiesSection f={base} set={set} errors={{}} kind="INVESTING" strategies={strategies} />);
    expect(screen.getByText("Each daily run sells, then buys and shorts, as market orders for the next open.")).toBeInTheDocument();
    const sw = screen.getByRole("switch", { name: "Trade signals automatically" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    await userEvent.click(sw);
    expect(set).toHaveBeenLastCalledWith({ ...base, auto_trade: true });
    unmount();
    wrap(<StrategiesSection f={base} set={set} errors={{}} kind="DAY" strategies={strategies} />);
    expect(screen.getByText("Strategies place their own bracket orders during the session.")).toBeInTheDocument();
    expect(screen.getByText(/Only day-trading strategies can run here/)).toBeInTheDocument();
  });
  it("warns about a short strategy only while shorting is off", () => {
    const { unmount } = wrap(<StrategiesSection f={base} set={() => {}} errors={{}} kind="INVESTING" strategies={strategies} />);
    const tag = screen.getByText("Shorting is off");
    expect(tag.closest("a")).toHaveAttribute("href", "#shorting");
    unmount();
    wrap(<StrategiesSection f={{ ...base, short_enabled: true }} set={() => {}} errors={{}} kind="INVESTING" strategies={strategies} />);
    expect(screen.queryByText("Shorting is off")).toBeNull();
  });
  it("shows no warning when the only short strategy is not assigned", () => {
    wrap(<StrategiesSection f={{ ...base, strategy_ids: [1] }} set={() => {}} errors={{}} kind="INVESTING" strategies={strategies} />);
    expect(screen.queryByText("Shorting is off")).toBeNull();
  });
});

describe("SizingSection", () => {
  it("edits fields, shows errors and the example only with the value", async () => {
    const set = vi.fn();
    const { rerender } = wrap(<SizingSection f={base} set={set} errors={{ stop_pct: "Stop % must be between 0 and 100" }} />);
    expect(screen.getByText("How big each new position is. The smaller of the two limits wins.")).toBeInTheDocument();
    expect(screen.getByText("Loss if the stop is hit")).toBeInTheDocument();
    expect(screen.getByText("Concentration")).toBeInTheDocument();
    expect(screen.getByText("For buys without a strategy stop")).toBeInTheDocument();
    expect(screen.getByLabelText("Stop")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Stop %");
    expect(screen.queryByText(/With this account/)).toBeNull();
    await userEvent.type(screen.getByLabelText("Risk per trade"), "5");
    expect(set).toHaveBeenLastCalledWith({ ...base, risk_pct: "15" });
    rerender(<MemoryRouter><SizingSection f={base} set={set} errors={{}} totalCad={52418} /></MemoryRouter>);
    expect(screen.getByText(/With this account's C\$52,418: at most C\$524 lost per trade/)).toBeInTheDocument();
  });
  it("hides the example while a used field is empty", () => {
    wrap(<SizingSection f={{ ...base, risk_pct: "" }} set={() => {}} errors={{}} totalCad={52418} />);
    expect(screen.queryByText(/With this account/)).toBeNull();
  });
});

describe("FeesSection", () => {
  it("edits commission, FX kind and value", async () => {
    const set = vi.fn();
    wrap(<FeesSection f={base} set={set} errors={{ fx_fee_value: "FX fee must be 0 or more" }} />);
    expect(screen.getByText(/Charged on every paper trade and currency conversion/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Commission per trade (CAD)"), "1");
    expect(set).toHaveBeenLastCalledWith({ ...base, commission_per_trade: "4.951" });
    await userEvent.click(screen.getByRole("button", { name: "Fixed amount" }));
    expect(set).toHaveBeenLastCalledWith({ ...base, fx_fee_kind: "FIXED" });
    expect(screen.getByLabelText("FX fee value")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("FX fee must be 0 or more");
  });
});

describe("ShortingSection", () => {
  it("is off by default with its help line and no fields", async () => {
    const set = vi.fn();
    wrap(<ShortingSection f={base} set={set} errors={{}} day={false} />);
    expect(screen.getByText("Off. Short and Cover stay hidden on this account, and short strategies don't trade here.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Extra margin")).toBeNull();
    expect(screen.queryByText(/Shorting C\$10,000/)).toBeNull();
    await userEvent.click(screen.getByRole("switch", { name: "Allow short selling" }));
    expect(set).toHaveBeenLastCalledWith({ ...base, short_enabled: true });
  });
  it("shows four fields and the example when on", async () => {
    const set = vi.fn();
    const on = { ...base, short_enabled: true };
    const { unmount } = wrap(<ShortingSection f={on} set={set} errors={{ borrow_fee_pct: "Borrow fee must be 0 or more" }} day={false} />);
    expect(screen.getByText("You can short by hand, and short strategies trade here.")).toBeInTheDocument();
    for (const l of ["Extra margin", "Borrow fee", "Short stop", "Most in shorts"]) expect(screen.getByLabelText(l)).toBeInTheDocument();
    expect(screen.getByLabelText("Borrow fee")).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByText(/Shorting C\$10,000/)).toBeNull(); // an error hides the example
    await userEvent.type(screen.getByLabelText("Most in shorts"), "3");
    expect(set).toHaveBeenLastCalledWith({ ...on, max_short_pct: "3" });
    unmount();
    const r = wrap(<ShortingSection f={on} set={set} errors={{}} day={false} />);
    expect(screen.getByText(/the daily run buys it back at the next open\.$/)).toBeInTheDocument();
    r.unmount();
    wrap(<ShortingSection f={on} set={set} errors={{}} day />);
    expect(screen.getByText(/it is bought back at the next minute's open\.$/)).toBeInTheDocument();
  });
  it("empties Most in shorts to null", async () => {
    const set = vi.fn();
    wrap(<ShortingSection f={{ ...base, short_enabled: true, max_short_pct: "3" }} set={set} errors={{}} day={false} />);
    await userEvent.clear(screen.getByLabelText("Most in shorts"));
    expect(set).toHaveBeenLastCalledWith({ ...base, short_enabled: true, max_short_pct: null });
  });
});

describe("DayLimitsSection", () => {
  it("shows the three subheadings, the error and the example", async () => {
    const setLimits = vi.fn();
    wrap(<DayLimitsSection limits={DEFAULT_LIMITS} setLimits={setLimits} totalCad={24880} />);
    expect(screen.getByText("Guard rails for each session. When one is hit, no new entries are made that day.")).toBeInTheDocument();
    for (const h of ["Loss", "Size", "Timing and fills"]) expect(screen.getByRole("heading", { name: h })).toBeInTheDocument();
    expect(screen.getByText(/With C\$24,880: at most C\$6,220 per position and 5 at once/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Max trades per day"), "1");
    expect(setLimits).toHaveBeenLastCalledWith({ ...DEFAULT_LIMITS, trades: "101" });
  });
  it("shows the error at the top and hides the example", () => {
    wrap(<DayLimitsSection limits={DEFAULT_LIMITS} setLimits={() => {}} error="Max trades per day must be a whole number of at least 1" totalCad={24880} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Max trades per day");
    expect(screen.queryByText(/With C\$/)).toBeNull();
  });
  it("hides the example without a value", () => {
    wrap(<DayLimitsSection limits={DEFAULT_LIMITS} setLimits={() => {}} />);
    expect(screen.queryByText(/With C\$/)).toBeNull();
  });
});
