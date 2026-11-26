import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as api from "../api";
import type { ResearchNote as Note } from "../api";
import { badgeText } from "./ResearchBadge";
import { copyResearchRequest } from "./copyRequest";
import ResearchNote from "./ResearchNote";
import HoldingsList from "./HoldingsList";
import SignalList from "./SignalList";
import { useCopyRequest } from "./useResearch";
import { MemoryRouter } from "react-router-dom";

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  getSymbolResearch: vi.fn(), deleteResearch: vi.fn(), getResearchRequest: vi.fn(), getLatestResearch: vi.fn(),
}));

const note = (o: Partial<Note> = {}): Note => ({
  id: 1, symbol_id: 7, ticker: "SHOP", created_at: new Date().toISOString(), stance: "BULLISH",
  summary: "Strong quarter. More to come.", key_dates: [{ date: "2026-12-03", text: "quarterly earnings" }],
  risks: ["Valuation"], sources: [{ title: "Report", url: "https://example.com/r" }], context: "a long hold",
  created_by: "claude", reason: null, ...o,
});
const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();
afterEach(() => vi.clearAllMocks());

describe("badgeText", () => {
  it("says today, yesterday, N days ago", () => {
    expect(badgeText(note()).text).toBe("✦ Research · bullish · today");
    expect(badgeText(note({ created_at: daysAgo(1), stance: "BEARISH" })).text).toBe("✦ Research · bearish · yesterday");
    expect(badgeText(note({ created_at: daysAgo(2), stance: "NEUTRAL" })).text).toBe("✦ Research · neutral · 2 days ago");
  });
  it("goes grey without a stance after 14 days", () => {
    expect(badgeText(note({ created_at: daysAgo(21) }))).toEqual({ text: "Research · 21 days old", old: true });
  });
});

describe("copyResearchRequest", () => {
  it("writes the text to the clipboard", async () => {
    vi.mocked(api.getResearchRequest).mockResolvedValue({ text: "Please research" });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    expect(await copyResearchRequest(7, 1)).toEqual({ copied: true, text: "Please research" });
    expect(writeText).toHaveBeenCalledWith("Please research");
  });
  it("hands back the text when the clipboard fails", async () => {
    vi.mocked(api.getResearchRequest).mockResolvedValue({ text: "Please research" });
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("no")) } });
    expect(await copyResearchRequest(7, 1)).toEqual({ copied: false, text: "Please research" });
  });
});

function Copier() {
  const { copy, ui } = useCopyRequest(1);
  return <><button onClick={() => copy(7)}>go</button>{ui}</>;
}
describe("copy toast and fallback", () => {
  it("shows the error when the request can't be fetched", async () => {
    vi.mocked(api.getResearchRequest).mockRejectedValue(new Error("Research is for investing accounts"));
    renderR(<Copier />);
    await userEvent.click(screen.getByText("go"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Research is for investing accounts");
  });
  it("shows a status toast, then fades after 3 s", async () => {
    vi.mocked(api.getResearchRequest).mockResolvedValue({ text: "T" });
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
    renderR(<Copier />);
    await userEvent.click(screen.getByText("go"));
    expect(await screen.findByRole("status")).toHaveTextContent("Copied. Paste it into Claude Desktop.");
    await waitFor(() => expect(screen.queryByRole("status")).toBeNull(), { timeout: 4000 });
  }, 8000);
  it("shows a read-only textarea when the clipboard is unavailable", async () => {
    vi.mocked(api.getResearchRequest).mockResolvedValue({ text: "T" });
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("no")) } });
    renderR(<Copier />);
    await userEvent.click(screen.getByText("go"));
    const ta = await screen.findByRole("textbox");
    expect(ta).toHaveValue("T"); expect(ta).toHaveAttribute("readonly");
  });
});

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderR(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("note drawer", () => {
  it("shows the note with header, sections and safe links", async () => {
    vi.mocked(api.getSymbolResearch).mockResolvedValue([note({ summary: "<b>x</b> Strong." })]);
    wrap(<ResearchNote symbolId={7} ticker="SHOP" onCopy={() => {}} onClose={() => {}} />);
    expect(await screen.findByRole("dialog", { name: "SHOP research" })).toBeInTheDocument();
    expect(await screen.findByText(/Research by Claude ·/)).toHaveTextContent("· for a long hold");
    expect(screen.getByText("<b>x</b> Strong.")).toBeInTheDocument();
    expect(screen.getByText("3 Dec · quarterly earnings")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Report" });
    expect(link).toHaveAttribute("target", "_blank"); expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });
  it("omits 'for' when context is empty and toggles earlier notes", async () => {
    vi.mocked(api.getSymbolResearch).mockResolvedValue([note({ context: "" }), note({ id: 2, summary: "Old view.", stance: "BEARISH" })]);
    wrap(<ResearchNote symbolId={7} ticker="SHOP" onCopy={() => {}} onClose={() => {}} />);
    expect(await screen.findByText(/Research by Claude ·/)).not.toHaveTextContent("for");
    expect(screen.queryByText("Old view.")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Earlier notes (1)" }));
    expect(screen.getByText("Old view.")).toBeInTheDocument();
  });
  it("deletes after a confirm and closes when none remain", async () => {
    vi.mocked(api.getSymbolResearch).mockResolvedValueOnce([note()]).mockResolvedValue([]);
    vi.mocked(api.deleteResearch).mockResolvedValue(undefined);
    const onClose = vi.fn();
    wrap(<ResearchNote symbolId={7} ticker="SHOP" onCopy={() => {}} onClose={onClose} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete note" }));
    expect(screen.getByText("Delete this note? It can't be undone.")).toBeInTheDocument();
    expect(api.deleteResearch).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteResearch).toHaveBeenCalledWith(1));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
  it("with no notes left says so and still offers the copy button", async () => {
    vi.mocked(api.getSymbolResearch).mockResolvedValue([]);
    const onCopy = vi.fn();
    wrap(<ResearchNote symbolId={7} ticker="SHOP" onCopy={onCopy} onClose={() => {}} />);
    expect(await screen.findByText("No research notes for this stock.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Copy research request" }));
    expect(onCopy).toHaveBeenCalled();
  });
  it("Cancel keeps the note", async () => {
    vi.mocked(api.getSymbolResearch).mockResolvedValue([note()]);
    wrap(<ResearchNote symbolId={7} ticker="SHOP" onCopy={() => {}} onClose={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete note" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(api.deleteResearch).not.toHaveBeenCalled();
  });
});

describe("lists", () => {
  const research = (latest: Record<string, Note>) => ({ latest, open: vi.fn(), copy: vi.fn() });
  const pos = { id: 1, source: "APP", strategy_id: null, strategy_name: null, symbol_id: 7, ticker: "SHOP", currency: "CAD",
    exchange: "TSX", shares: "1", avg_cost: "10", stop_price: null, opened_on: "2026-11-20", last_price: "10",
    market_value: "10", unrealized_pnl: "0" } as unknown as api.PositionView;
  const holdings = (r: ReturnType<typeof research>) => renderR(
    <HoldingsList positions={[pos, { ...pos, id: 2, symbol_id: 8, ticker: "RY" }]} selectedId={null} research={r}
      onSell={() => {}} onPlan={() => {}} onSaveStop={async () => {}} />);
  it("holdings: badge where a note exists, Copy research request in the row menu", async () => {
    const r = research({ "7": note() });
    holdings(r);
    await userEvent.click(screen.getByRole("button", { name: /SHOP: ✦ Research · bullish · today/ }));
    expect(r.open).toHaveBeenCalledWith(7, "SHOP");
    expect(screen.queryByRole("button", { name: /Copy research request/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Menu for RY" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Copy research request" }));
    expect(r.copy).toHaveBeenCalledWith(8);
  });
  it("signals: badge where a note exists, Copy research request in the menu only where it doesn't", async () => {
    const s = (id: number, symbol_id: number, ticker: string) => ({ id, symbol_id, ticker, side: "BUY", indicator_label: "rsi",
      indicator_value: null, fundable: true, suggested_shares: "1" }) as unknown as api.SignalRow;
    const r = research({ "7": note() });
    renderR(<SignalList signals={[s(1, 7, "SHOP"), s(2, 8, "RY")]} selectedId={null} busy={false}
      research={r} onOpen={() => {}} onSkip={() => {}} />);
    expect(screen.getAllByText(/✦ Research/)).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "More for SHOP" }));
    expect(screen.queryByRole("menuitem", { name: "Copy research request" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "More for RY" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Copy research request" }));
    expect(r.copy).toHaveBeenCalledWith(8);
  });
  it("signals: empty text names the run's date, or keeps the old text with no run", () => {
    const { rerender } = renderR(<SignalList signals={[]} runDate="2026-11-24" selectedId={null} busy={false} onOpen={() => {}} onSkip={() => {}} />);
    expect(screen.getByText("No signals from the 24 Nov update. New ones appear after each daily price update.")).toBeInTheDocument();
    rerender(<SignalList signals={[]} selectedId={null} busy={false} onOpen={() => {}} onSkip={() => {}} />);
    expect(screen.getByText("No signals today. They appear after each daily price update.")).toBeInTheDocument();
  });
  it("signals: no research prop, no research UI", () => {
    const s = { id: 1, symbol_id: 7, ticker: "SHOP", side: "BUY", indicator_label: "rsi",
      indicator_value: null, fundable: true, suggested_shares: "1" } as unknown as api.SignalRow;
    renderR(<SignalList signals={[s]} selectedId={null} busy={false} onOpen={() => {}} onSkip={() => {}} />);
    expect(screen.queryByRole("button", { name: /Copy research request/ })).toBeNull();
  });
});
