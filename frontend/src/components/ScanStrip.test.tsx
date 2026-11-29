import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as api from "../api";
import type { AccountScan, ScanPick } from "../api";
import ScanStrip from "./ScanStrip";
import ScanPicks, { marketHours } from "./ScanPicks";
import { MemoryRouter } from "react-router-dom";

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()), getScan: vi.fn(), retryScan: vi.fn(), getLatestResearch: vi.fn().mockResolvedValue({}),
  getAccountSettings: vi.fn().mockResolvedValue({ short_enabled: false }),
}));

const pick = (o: Partial<ScanPick>): ScanPick => ({
  market: "US", rank: 1, symbol_id: 1, ticker: "AAA", gap_pct: 4.2, rel_volume: 3.8, today: "NONE", strategies: [], held: false, ...o,
});
const scan = (o: Partial<AccountScan> = {}): AccountScan => ({
  date: "2026-11-25", state: "WAITING", scanned_at: null, sources: [], markets: ["US", "CA"], top_n: 10,
  retrying: false, failed: [], pending: [], picks: [], buy_signals: 0, ...o,
});
let lastQc: QueryClient;
const qcOf = () => lastQc;
function wrap(ui: React.ReactNode, s: AccountScan) {
  vi.mocked(api.getScan).mockResolvedValue(s);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  lastQc = qc;
  return renderR(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}
afterEach(() => vi.clearAllMocks());

describe("ScanStrip states", () => {
  it("OFF offers Settings", async () => {
    const onSettings = vi.fn();
    wrap(<ScanStrip accountId={1} onSettings={onSettings} />, scan({ state: "OFF" }));
    expect(await screen.findByText("Morning scan is off")).toBeInTheDocument();
    expect(screen.getByText("This account buys only from its watchlists.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(onSettings).toHaveBeenCalled();
  });
  it("IDLE", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({ state: "IDLE" }));
    expect(await screen.findByText("Morning scan is on, but no active strategy uses it")).toBeInTheDocument();
  });
  it("CLOSED", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({ state: "CLOSED" }));
    expect(await screen.findByText("No scan today · markets closed")).toBeInTheDocument();
  });
  it("WAITING", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan());
    expect(await screen.findByText("runs after the open, about 9:50 · US and Canada, 10 picks each")).toBeInTheDocument();
  });
  it("FAILED and NOT_RUN give the reason and Try again", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({
      state: "NOT_RUN", failed: [{ market: "US", reason: "It hadn't run by 10:30 (the app may have been off)", open: true }] }));
    expect(await screen.findByText("Today's morning scan (25 Nov) didn't run")).toBeInTheDocument();
    expect(screen.getByText(/It hadn't run by 10:30 \(the app may have been off\)\. This account buys from its watchlists only today\./)).toBeInTheDocument();
    vi.mocked(api.retryScan).mockResolvedValue({});
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(api.retryScan).toHaveBeenCalled();
  });
  it("Try again shows an error", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({
      state: "FAILED", failed: [{ market: "CA", reason: "No data source could scan Canada stocks", open: true }] }));
    vi.mocked(api.retryScan).mockRejectedValue(new api.ApiError(500, "scan failed"));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("scan failed");
  });
});

describe("LATE and busy", () => {
  const late = scan({ state: "LATE", pending: ["US", "CA"], late: ["US", "CA"] });
  it("LATE says the scan is running late and offers Try again", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, late);
    expect(await screen.findByText("Today's morning scan (25 Nov) is running late")).toBeInTheDocument();
    expect(screen.getByText("The app was off this morning; it scans as soon as it catches up.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(screen.queryByText(/didn't run/)).not.toBeInTheDocument();
  });
  it("a busy answer shows a calm status note, not an error", async () => {
    vi.mocked(api.retryScan).mockResolvedValue({ busy: true, message: "The app is catching up and will scan as soon as it's free." });
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, late);
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    const note = await screen.findByText("The app is catching up and will scan as soon as it's free.");
    expect(note).toHaveAttribute("role", "status");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
  it("the busy note goes away once the state is no longer late", async () => {
    vi.mocked(api.retryScan).mockResolvedValue({ busy: true, message: "The app is catching up and will scan as soon as it's free." });
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, late);
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect((await screen.findAllByRole("status")).some((e) => /catching up/.test(e.textContent ?? ""))).toBe(true);
    vi.mocked(api.getScan).mockResolvedValue(scan({ state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"], picks: [pick({})] }));
    await act(async () => { await qcOf().invalidateQueries({ queryKey: ["scan"] }); });
    expect(await screen.findByText(/Today's morning scan \(25 Nov\) · 9:51/)).toBeInTheDocument();
    expect(screen.queryAllByRole("status").some((e) => /catching up/.test(e.textContent ?? ""))).toBe(false);
  });
  it("RAN with another market late says so", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({
      state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"], picks: [pick({})],
      pending: ["CA"], late: ["CA"] }));
    expect(await screen.findByText("Canada: running late")).toBeInTheDocument();
  });
  it("WAITING names the day", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan());
    expect(await screen.findByText("Today's morning scan (25 Nov)")).toBeInTheDocument();
  });
});

describe("RAN", () => {
  const picks = [
    ...Array.from({ length: 9 }, (_, i) => pick({ symbol_id: i + 1, ticker: `T${i + 1}`, rank: i + 1 })),
    pick({ symbol_id: 20, ticker: "BUYME", market: "CA", rank: 3, today: "BUY", strategies: ["Golden cross"] }),
    pick({ symbol_id: 21, ticker: "HELD", rank: 4, today: "HOLDING", held: true }),
  ];
  const ran = scan({ state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"], picks, buy_signals: 1 });
  it("summary, chips order, +N more", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, ran);
    expect(await screen.findByText("Today's morning scan (25 Nov) · 9:51")).toBeInTheDocument();
    expect(screen.getByText("11 picks (US 10, Canada 1) from IBKR · 1 gave buy signals today")).toBeInTheDocument();
    const chips = document.querySelectorAll(".chips .tag");
    expect(chips).toHaveLength(8);
    expect(chips[0]).toHaveTextContent("BUYME");
    expect(chips[0]).toHaveClass("tag-up");
    expect(chips[1]).toHaveTextContent("HELD");
    expect(chips[1]).toHaveClass("tag-line");
    expect(chips[2]).not.toHaveClass("tag-up");
    expect(screen.getByText("+3 more")).toBeInTheDocument();
  });
  it("says how many picks are falling", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({ state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"],
      picks: [...picks, pick({ symbol_id: 30, ticker: "DROP", side: "DOWN" })], buy_signals: 1 }));
    expect(await screen.findByText("12 picks (US 11, Canada 1; 1 falling) from IBKR · 1 gave buy signals today")).toBeInTheDocument();
  });
  it("falling picks sit in their own Falling chip group", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({ state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"],
      picks: [pick({ ticker: "UPP" }), pick({ symbol_id: 30, ticker: "DROP", side: "DOWN" })], buy_signals: 0 }));
    const falling = await screen.findByRole("group", { name: "Falling" });
    expect(within(falling).getByRole("link", { name: "DROP" })).toBeInTheDocument();
    const rising = screen.getByRole("group", { name: "Rising" });
    expect(within(rising).getByRole("link", { name: "UPP" })).toBeInTheDocument();
    expect(within(rising).queryByRole("link", { name: "DROP" })).toBeNull();
  });
  it("a scan after 10:30 reads as late", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, { ...ran, scanned_at: "2026-11-25T18:53:00Z" });
    expect(await screen.findByText("Today's morning scan (25 Nov) · ran late at 13:53")).toBeInTheDocument();
  });
  it("a not-retryable failure shows its hint and no Try again", async () => {
    const f = { market: "CA" as const, reason: "IBKR returned no stocks, and Yahoo can't scan Canadian stocks.", open: true, retryable: false, hint: "Check the Canadian subscription." };
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, { ...ran, failed: [f] });
    expect(await screen.findByText("Check the Canadian subscription.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });
  it("a not-retryable FAILED strip hides Try again and shows the hint", async () => {
    const f = { market: "CA" as const, reason: "Yahoo can't scan Canadian stocks.", open: true, retryable: false, hint: "Turn Canada off." };
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({ state: "FAILED", failed: [f] }));
    expect(await screen.findByText("Turn Canada off.")).toBeInTheDocument();
    expect(screen.getByText(/Yahoo can't scan Canadian stocks\. This account buys/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });
  it("partial shows a warning line", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />,
      { ...ran, failed: [{ market: "CA", reason: "No data source could scan Canada stocks", open: true }] });
    expect(await screen.findByText("Canada didn't run: No data source could scan Canada stocks")).toBeInTheDocument();
  });
  it("chips link to the stock page", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, ran);
    expect(await screen.findByRole("link", { name: "BUYME" })).toHaveAttribute("href", "/stocks/20");
    expect(document.querySelector("button a")).toBeNull();
  });
  it("See all picks opens the drawer", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, ran);
    await userEvent.click(await screen.findByRole("button", { name: "See all picks" }));
    expect(await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" })).toBeInTheDocument();
  });
});

describe("ScanPicks", () => {
  const picks = [
    pick({ ticker: "NVDA", name: "Nvidia", today: "BUY", strategies: ["RSI 2 pullback", "Golden cross"], price: "120.5000", price_kind: "minute",
      price_at: "2026-11-25T19:59:00Z", currency: "USD", rel_volume: 4 }),
    pick({ symbol_id: 2, rank: 2, ticker: "AMD", today: "HOLDING", held: true, gap_pct: -2.6, rel_volume: 2, price: "99", price_kind: "close", currency: "USD" }),
    pick({ symbol_id: 3, rank: 3, ticker: "PLTR", gap_pct: null, rel_volume: null }),
    pick({ symbol_id: 4, market: "CA", ticker: "SHOP", today: "PENDING", price: "150", price_kind: "minute", currency: "CAD" }),
  ];
  const ran = (o: Partial<AccountScan> = {}) => scan({
    state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["yahoo"], prices_as_of: "2026-11-25T19:59:00Z", picks, ...o });
  it("scan picks falling group", async () => {
    const both = [...picks, pick({ symbol_id: 9, rank: 1, side: "DOWN", ticker: "RIVN", currency: "USD", price: "12", price_kind: "close" })];
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({ picks: both.map((p) => ({ side: "UP" as const, ...p })),
      groups: [{ side: "UP", label: "Rising", count: 4 }, { side: "DOWN", label: "Falling", count: 1 }] }));
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    const rising = within(dlg).getByRole("group", { name: "Rising" });
    const falling = within(dlg).getByRole("group", { name: "Falling" });
    expect(within(falling).getByText("Falling")).toBeInTheDocument();
    expect(within(falling).getByRole("link", { name: "RIVN" })).toBeInTheDocument();
    expect(within(rising).queryByRole("link", { name: "RIVN" })).toBeNull();
    expect(within(rising).getByRole("link", { name: "NVDA" })).toBeInTheDocument();
  });
  it("a falling pick opens a Short ticket when shorting is on, a Buy one when off", async () => {
    const both = [pick({ ticker: "NVDA", side: "UP" }), pick({ symbol_id: 9, ticker: "RIVN", side: "DOWN" })];
    const onPick = vi.fn();
    vi.mocked(api.getAccountSettings).mockResolvedValueOnce({ short_enabled: true } as api.AccountSettings);
    wrap(<ScanPicks accountId={1} onClose={() => {}} onPick={onPick} />, ran({ picks: both }));
    await userEvent.click(await screen.findByRole("button", { name: "Short RIVN" }));
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ ticker: "RIVN" }), "SHORT");
    await userEvent.click(screen.getByRole("button", { name: "Buy NVDA" }));
    expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ ticker: "NVDA" }), "BUY");
  });
  it("a falling pick stays a Buy while shorting is off", async () => {
    const onPick = vi.fn();
    wrap(<ScanPicks accountId={1} onClose={() => {}} onPick={onPick} />, ran({ picks: [pick({ symbol_id: 9, ticker: "RIVN", side: "DOWN" })] }));
    await userEvent.click(await screen.findByRole("button", { name: "Buy RIVN" }));
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ ticker: "RIVN" }), "BUY");
  });
  it("no group headings without falling picks", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran());
    await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    expect(screen.queryByText("Rising")).toBeNull();
  });
  it("links each pick's ticker to the stock page without nesting it in a button", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} onPick={() => {}} />, ran());
    expect(await screen.findByRole("link", { name: "NVDA" })).toHaveAttribute("href", "/stocks/NVDA");
    expect(document.querySelector("button a")).toBeNull();
  });
  it("leaves out 'behind' when the price is under 2 minutes old", async () => {
    const at = new Date(Date.now() - 30_000).toISOString();
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({ prices_as_of: at }));
    expect(await screen.findByText(/^Prices as of \d+:\d\d(?! · about)/)).toBeInTheDocument();
  });
  it("says 'Last closing prices' when no minute price is shown", async () => {
    const closed = picks.map((p) => ({ ...p, price_kind: p.price ? ("close" as const) : null, price_at: null }));
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({ prices_as_of: null, picks: closed }));
    expect(await screen.findByText("Last closing prices")).toBeInTheDocument();
    expect(screen.queryByText(/Prices as of/)).toBeNull();
  });
  it("lists rows, not a table, with the header lines", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran());
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    expect(within(dlg).getByText(/Scanned 9:51 from Yahoo · ranked by relative volume/)).toBeInTheDocument();
    expect(within(dlg).getByText(/^Prices as of 14:59 · about \d+ min behind/)).toBeInTheDocument();
    expect(within(dlg).queryByRole("table")).toBeNull();
    expect(dlg.querySelectorAll(".pick")).toHaveLength(3); // US only, the first market with picks
    expect(within(dlg).getByText("Nvidia")).toBeInTheDocument();
    expect(within(dlg).getByText("US$120.50")).toBeInTheDocument();
    expect(within(dlg).getByText("Buy signal · RSI 2 pullback, Golden cross")).toBeInTheDocument();
    expect(within(dlg).getByText("Holding")).toBeInTheDocument();
    expect(within(dlg).getByText("No signal")).toBeInTheDocument();
    expect(within(dlg).getAllByText("—")).toHaveLength(5); // PLTR: price, change, rel volume; NVDA and AMD: no change yet
  });
  it("labels a daily close and colours the gap", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran());
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    const amd = within(dlg).getByText("US$99.00").closest(".pick") as HTMLElement;
    expect(within(amd).getByText("close")).toBeInTheDocument();
    expect(within(amd).getByText("opened −2.6%")).toBeInTheDocument();
    const nv = within(dlg).getByText("US$120.50").closest(".pick") as HTMLElement;
    expect(within(nv).queryByText("close")).toBeNull();
    expect(within(nv).getByText("opened +4.2%")).toBeInTheDocument();
  });
  it("shows today's change as the main figure, coloured, with the gap small underneath", async () => {
    const withChange = [
      pick({ ticker: "UP", price: "30.75", price_kind: "minute", price_at: "2026-11-25T19:59:00Z", currency: "USD", change_pct: 7.18, gap_pct: 7.1 }),
      pick({ symbol_id: 2, rank: 2, ticker: "DN", price: "641.6", price_kind: "minute", price_at: "2026-11-25T19:59:00Z", currency: "USD", change_pct: -4.2, gap_pct: null }),
    ];
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({ picks: withChange }));
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    expect(within(dlg).getByText("+7.18%")).toHaveClass("up");
    expect(within(dlg).getByText("opened +7.1%")).toBeInTheDocument();
    expect(within(dlg).getByText("−4.20%")).toHaveClass("dn");
    expect(within(dlg).getAllByText(/^opened/)).toHaveLength(1);
  });
  it("flashes a price that changes between fetches", async () => {
    const mk = (price: string) => ran({ picks: [pick({ ticker: "UP", price, price_kind: "minute", price_at: "2026-11-25T19:59:00Z", currency: "USD", change_pct: 1 })] });
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, mk("10.00"));
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    const px = await within(dlg).findByText("US$10.00");
    expect(px).not.toHaveClass("flash-up");
    vi.mocked(api.getScan).mockResolvedValue(mk("10.50"));
    await act(async () => { await lastQc.invalidateQueries({ queryKey: ["scan"] }); });
    expect(await within(dlg).findByText("US$10.50")).toHaveClass("flash-up");
  });
  it("scales the relative-volume bar to the market's highest", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran());
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    const bars = [...dlg.querySelectorAll<HTMLElement>(".pk-bar i")].map((i) => i.style.width);
    expect(bars).toEqual(["100%", "50%"]);
    expect(within(dlg).getByText("4.0×")).toBeInTheDocument();
  });
  it("switches markets", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran());
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    await userEvent.click(within(dlg).getByRole("button", { name: "Canada · 1" }));
    expect(within(dlg).getByText("SHOP")).toBeInTheDocument();
    expect(within(dlg).queryByText("NVDA")).toBeNull();
    expect(within(dlg).getByText("$150.00")).toBeInTheDocument();
  });
  it("greys a failed market and shows its reason at the bottom", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({
      picks: picks.slice(0, 3), failed: [{ market: "CA", reason: "IBKR didn't answer in time", open: true }] }));
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    expect(within(dlg).getByRole("button", { name: "Canada · didn't run" })).toBeDisabled();
    expect(within(dlg).getByRole("button", { name: "US · 3" })).toBeEnabled();
    expect(within(dlg).getByText("Canada: IBKR didn't answer in time")).toBeInTheDocument();
  });
  it("says running late for a late market and has no switch for one market", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({ picks: picks.slice(0, 3), late: ["CA"] }));
    expect(await screen.findByRole("button", { name: "Canada · running late" })).toBeDisabled();
  });
  it("no switch when the account scans one market", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran({ markets: ["US"], picks: picks.slice(0, 3) }));
    await screen.findByText("NVDA");
    expect(screen.queryByRole("group", { name: "Market" })).toBeNull();
  });
  it("shows a late scan in the warning colour and no prices line for a past date", async () => {
    wrap(<ScanPicks accountId={1} date="2026-11-24" onClose={() => {}} />, ran({ date: "2026-11-24", scanned_at: "2026-11-24T18:53:00Z" }));
    const late = await screen.findByText("Scanned late at 13:53");
    expect(late).toHaveClass("warn");
    expect(screen.getByRole("dialog", { name: "Picks · 24 Nov" })).toBeInTheDocument();
    expect(screen.queryByText(/Prices as of/)).toBeNull();
  });
  it("rows open the ticket on click and Enter, but not from the icon", async () => {
    const onPick = vi.fn();
    wrap(<ScanPicks accountId={1} withResearch onClose={() => {}} onPick={onPick} />, ran());
    const row = await screen.findByRole("button", { name: "Buy NVDA" });
    await userEvent.click(row);
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 1, ticker: "NVDA", currency: "USD" }), "BUY");
    onPick.mockClear();
    row.focus();
    await userEvent.keyboard("{Enter}");
    expect(onPick).toHaveBeenCalledTimes(1);
    onPick.mockClear();
    await userEvent.keyboard(" ");
    expect(onPick).toHaveBeenCalledTimes(1);
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ last_close: "120.5000", price_label: "price at 14:59" }), "BUY");
    onPick.mockClear();
    await userEvent.click(screen.getAllByRole("button", { name: "Copy research request" })[0]);
    expect(onPick).not.toHaveBeenCalled();
  });
  it("rows are not clickable without onPick", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, ran());
    await screen.findByText("NVDA");
    expect(screen.queryByRole("button", { name: "Buy NVDA" })).toBeNull();
    expect(document.querySelector(".pick.clickable")).toBeNull();
  });
});

describe("ScanStrip picks", () => {
  it("clicking a pick closes the drawer and hands the stock to onPick", async () => {
    const onPick = vi.fn();
    wrap(<ScanStrip accountId={1} onSettings={() => {}} onPick={onPick} />, scan({
      state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"], picks: [pick({ ticker: "NVDA", currency: "USD" })] }));
    await userEvent.click(await screen.findByRole("button", { name: "See all picks" }));
    await userEvent.click(await screen.findByRole("button", { name: /NVDA/ }));
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ ticker: "NVDA" }), "BUY");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("marketHours is true on a weekday session only", () => {
    expect(marketHours(new Date("2026-11-25T19:00:00Z"))).toBe(true); // Wed 14:00
    expect(marketHours(new Date("2026-11-25T14:00:00Z"))).toBe(false); // 9:00
    expect(marketHours(new Date("2026-11-28T19:00:00Z"))).toBe(false); // Sat
  });
});

describe("ScanPicks research", () => {
  const picks = [pick({ ticker: "NVDA" })];
  it("shows copy links when research is on", async () => {
    wrap(<ScanPicks accountId={1} withResearch onClose={() => {}} />, scan({ state: "RAN", picks }));
    const icon = await screen.findByRole("button", { name: "Copy research request" });
    expect(icon).toHaveAttribute("title", "Copy research request");
  });
  it("shows none for accounts that are not investing", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, scan({ state: "RAN", picks }));
    expect(await screen.findByText("NVDA")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Copy research request/ })).toBeNull();
    expect(api.getLatestResearch).not.toHaveBeenCalled();
  });
});

describe("review fixes", () => {
  const failedUs = (open: boolean) => scan({
    state: "FAILED", failed: [{ market: "US", reason: "no data", open }] });
  it("offers Try again only while a failed market is open", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, failedUs(false));
    expect(await screen.findByText("Today's morning scan (25 Nov) didn't run")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });
  it("disables Try again and says Scanning while a retry runs", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, { ...failedUs(true), retrying: true });
    expect(await screen.findByRole("button", { name: "Scanning…" })).toBeDisabled();
  });
  it("outlines a held pick before the daily run and says checks come at the close", async () => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, scan({
      state: "RAN", scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"],
      picks: [pick({ ticker: "HELD", today: "PENDING", held: true }), pick({ symbol_id: 2, ticker: "OTHER", today: "PENDING" })] }));
    expect(await screen.findByText(/buy signals are checked at the close/)).toBeInTheDocument();
    expect(screen.queryByText(/gave buy signals today/)).not.toBeInTheDocument();
    const chips = document.querySelectorAll(".chips .tag");
    expect(chips[0]).toHaveTextContent("HELD");
    expect(chips[0]).toHaveClass("tag-line");
    expect(chips[1]).not.toHaveClass("tag-line");
  });
  it("drawer says Holding for a held pick before and after the run", async () => {
    wrap(<ScanPicks accountId={1} onClose={() => {}} />, scan({
      state: "RAN", picks: [
        pick({ ticker: "AAA", today: "PENDING", held: true }),
        pick({ symbol_id: 2, rank: 2, ticker: "BBB", today: "NONE", held: true })] }));
    const dlg = await screen.findByRole("dialog", { name: "Today's picks · 25 Nov" });
    expect(within(dlg).getByText("Holding · checked at the close")).toBeInTheDocument();
    expect(within(dlg).getByText("Holding")).toBeInTheDocument();
  });
});

describe("refetching", () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
  afterEach(() => { vi.useRealTimers(); });
  const calls = async (s: AccountScan, ms: number) => {
    wrap(<ScanStrip accountId={1} onSettings={() => {}} />, s);
    await screen.findByRole("region", { name: "Morning scan" });
    const before = vi.mocked(api.getScan).mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    return vi.mocked(api.getScan).mock.calls.length - before;
  };
  const ran = { state: "RAN" as const, scanned_at: "2026-11-25T14:51:00Z", sources: ["ibkr"], picks: [pick({ today: "NONE" })] };
  it("polls every minute while waiting", async () => {
    expect(await calls(scan(), 60_000)).toBeGreaterThan(0);
  });
  it("polls every minute while a market is pending, even with RAN", async () => {
    expect(await calls(scan({ ...ran, pending: ["CA"] }), 60_000)).toBeGreaterThan(0);
  });
  it("does not poll a complete run, or just because a market failed", async () => {
    expect(await calls(scan(ran), 120_000)).toBe(0);
    vi.clearAllMocks();
    expect(await calls(scan({ ...ran, failed: [{ market: "CA", reason: "x", open: true }] }), 120_000)).toBe(0);
  });
  it("polls every 5 seconds while a retry runs, even from FAILED", async () => {
    const s = scan({ state: "FAILED", retrying: true, failed: [{ market: "US", reason: "x", open: true }] });
    expect(await calls(s, 5_000)).toBeGreaterThan(0);
  });
  it("refreshes every 5 minutes while tags wait for the close", async () => {
    const s = scan({ ...ran, picks: [pick({ today: "PENDING" })] });
    expect(await calls(s, 120_000)).toBe(0);
    expect(await calls(s, 200_000)).toBeGreaterThan(0);
  });
});

describe("useRetryScan", () => {
  it("invalidates the scans history after a retry", async () => {
    const { useRetryScan } = await import("./useRetryScan");
    const { renderHook, waitFor } = await import("@testing-library/react");
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    vi.mocked(api.retryScan).mockResolvedValue({});
    const { result } = renderHook(() => useRetryScan(), {
      wrapper: ({ children }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider> });
    result.current.mutate();
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["scans"] }));
  });
});
