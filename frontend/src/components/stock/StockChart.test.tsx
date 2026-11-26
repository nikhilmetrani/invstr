import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, vi } from "vitest";
import StockChart from "./StockChart";
import type { StockBars, StockRange } from "../../api";

const bar = (t: string, o: number, c: number, session?: "PRE" | "REGULAR" | "POST") =>
  ({ t, open: String(o), high: String(Math.max(o, c) + 1), low: String(Math.min(o, c) - 1), close: String(c), volume: 5000, ...(session ? { session } : {}) });
const daily = [bar("2026-11-23", 10, 11), bar("2026-11-24", 11, 9), bar("2026-11-25", 9, 12)];
const ALL: StockRange[] = ["1D", "1W", "1M", "3M", "1Y", "5Y", "ALL"];

let responses: Record<string, StockBars>;
const calls: string[] = [];
beforeEach(() => {
  localStorage.clear(); calls.length = 0;
  responses = {};
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    calls.push(url);
    const r = new URL(url, "http://x").searchParams.get("range") as StockRange;
    const body = responses[r] ?? { range: r, bars: daily, marks: [], available: ["1W", "1M", "1Y"] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  }));
});
afterEach(() => vi.unstubAllGlobals());

function renderChart() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><StockChart symbolId={7} currency="USD" /></QueryClientProvider>);
}

describe("StockChart", () => {
  it("disables ranges that are not available", async () => {
    responses["1Y"] = { range: "1Y", bars: daily, marks: [], available: ["1W", "1M", "1Y"] };
    renderChart();
    await screen.findByRole("img", { name: /price/ });
    const group = screen.getByRole("group", { name: "Chart range" });
    expect(group.querySelector("button:nth-child(1)")!.textContent).toBe("1D");
    for (const name of ["1D", "3M", "5Y", "All"]) expect(screen.getByRole("button", { name })).toBeDisabled();
    for (const name of ["1W", "1M", "1Y"]) expect(screen.getByRole("button", { name })).toBeEnabled();
  });

  it("remembers style and range and restores them", async () => {
    renderChart();
    await screen.findByRole("img", { name: /price/ });
    await userEvent.click(screen.getByRole("button", { name: "Candles" }));
    await userEvent.click(screen.getByRole("button", { name: "1M" }));
    await waitFor(() => expect(JSON.parse(localStorage.getItem("invstr.stockChart")!)).toEqual({ style: "candles", range: "1M" }));
    document.body.innerHTML = "";
    renderChart();
    await waitFor(() => expect(document.querySelector("[data-candle]")).not.toBeNull());
    expect(screen.getByRole("button", { name: "Candles" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "1M" })).toHaveAttribute("aria-pressed", "true");
    expect(calls.at(-1)).toContain("range=1M");
  });

  it("shows O, H, L, C in the readout and says adjusted", async () => {
    renderChart();
    const svg = await screen.findByRole("img", { name: /price/ });
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    const live = document.querySelector("[aria-live]")!.textContent!;
    expect(live).toMatch(/Close .* O .* H .* L .*adjusted/);
    await userEvent.click(screen.getByRole("button", { name: "Candles" }));
    const c = await screen.findByRole("img", { name: /price/ });
    fireEvent.keyDown(c, { key: "ArrowRight" });
    expect(document.querySelector("[aria-live]")!.textContent).toMatch(/O .* H .* L .* C .* adjusted/);
  });

  it("shades pre and post sessions on 1D", async () => {
    localStorage.setItem("invstr.stockChart", JSON.stringify({ style: "line", range: "1D" }));
    responses["1D"] = { range: "1D", marks: [], available: ALL,
      bars: [bar("2026-11-26T13:00:00+00:00", 10, 10, "PRE"), bar("2026-11-26T14:30:00+00:00", 10, 11, "REGULAR"),
        bar("2026-11-26T15:30:00+00:00", 11, 12, "REGULAR"), bar("2026-11-26T21:00:00+00:00", 12, 12, "POST")] };
    renderChart();
    await screen.findByRole("img", { name: /price/ });
    expect(document.querySelectorAll("[data-shade]").length).toBe(2);
  });

  it("falls back to the next range when 1D has no data", async () => {
    localStorage.setItem("invstr.stockChart", JSON.stringify({ style: "line", range: "1D" }));
    responses["1D"] = { range: "1D", bars: [], marks: [], available: ["1W", "1M"] };
    responses["1W"] = { range: "1W", bars: daily, marks: [], available: ["1W", "1M"] };
    renderChart();
    await screen.findByRole("img", { name: /1W price/ });
    expect(screen.getByRole("button", { name: "1D" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "1W" })).toHaveAttribute("aria-pressed", "true");
  });

  it("says it is getting price history when there are no bars", async () => {
    responses["1Y"] = { range: "1Y", bars: [], marks: [], available: [] };
    renderChart();
    expect(await screen.findByText("Getting price history…")).toBeInTheDocument();
  });

  it("draws the owner's trades as marks", async () => {
    responses["1Y"] = { range: "1Y", bars: daily, marks: [{ t: "2026-11-24", kind: "up", label: "Buy 5 sh" }], available: ["1W", "1Y"] };
    renderChart();
    await screen.findByRole("img", { name: /price/ });
    expect(document.querySelector('[data-mark="up"]')).not.toBeNull();
  });
});

describe("StockChart fallback", () => {
  it("keeps the saved 1D choice while showing 1W", async () => {
    localStorage.setItem("invstr.stockChart", JSON.stringify({ style: "line", range: "1D" }));
    responses["1D"] = { range: "1D", bars: [], marks: [], available: ["1W", "1M"] };
    renderChart();
    await screen.findByRole("img", { name: /1W price/ });
    expect(JSON.parse(localStorage.getItem("invstr.stockChart")!).range).toBe("1D");
  });
  it("shows 1Y when a saved 5Y has only two years", async () => {
    localStorage.setItem("invstr.stockChart", JSON.stringify({ style: "line", range: "5Y" }));
    responses["5Y"] = { range: "5Y", bars: daily, marks: [], available: ["1W", "1M", "3M", "1Y"] };
    renderChart();
    await screen.findByRole("img", { name: /1Y price/ });
  });
});

describe("StockChart style toggle in fallback", () => {
  it("keeps the saved 1D when toggling Candles", async () => {
    localStorage.setItem("invstr.stockChart", JSON.stringify({ style: "line", range: "1D" }));
    responses["1D"] = { range: "1D", bars: [], marks: [], available: ["1W", "1M"] };
    renderChart();
    await screen.findByRole("img", { name: /1W price/ });
    await userEvent.click(screen.getByRole("button", { name: "Candles" }));
    expect(JSON.parse(localStorage.getItem("invstr.stockChart")!)).toEqual({ style: "candles", range: "1D" });
  });

  it("does not poll for a stock that has history but an empty range", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      responses["1Y"] = { range: "1Y", bars: [], marks: [], available: ["1W"] };
      renderChart();
      await screen.findByRole("img", { name: /price/ }).catch(() => undefined);
      const n = calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
      expect(calls.length).toBe(n);
    } finally { vi.useRealTimers(); }
  });

  it("waits for history of an unstored stock: asks every 5 s for 2 minutes, then says it isn't available", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      responses["1Y"] = { range: "1Y", bars: [], marks: [], available: [] };
      renderChart();
      expect(await screen.findByText("Getting price history…")).toBeInTheDocument();
      const n0 = calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(16_000); });
      expect(calls.length).toBeGreaterThanOrEqual(n0 + 3);
      await act(async () => { await vi.advanceTimersByTimeAsync(110_000); });
      expect(screen.getByText("Price history isn't available yet.")).toBeInTheDocument();
      const n1 = calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
      expect(calls.length).toBe(n1);
    } finally { vi.useRealTimers(); }
  });
});
