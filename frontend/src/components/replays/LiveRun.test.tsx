import { fireEvent, render, screen } from "@testing-library/react";
import LiveRun from "./LiveRun";
import type { ReplayRow } from "../../api";

const base = {
  id: 1, kind: "INVESTING", start: "2026-06-01", end: "2026-11-20", status: "RUNNING", progress: 58, message: "Replaying day 74 of 126",
  started_at: "2026-11-24T10:00:00", step_done: 74, step_total: 126, step_started_at: "2026-11-24T10:01:00", stop_requested: false,
  phase: "REPLAYING", trade_count: 9, end_value_cad: "52400", gain_cad: "2400", return_pct: "4.8", largest_drop_pct: "-2.1",
  series: [
    { date: "2026-06-01", return_pct: "0", value_cad: "50000" },
    { date: "2026-06-02", return_pct: "2", value_cad: "51000" },
    { date: "2026-06-03", return_pct: "4.8", value_cad: "52400" },
  ],
  days: [], trade_marks: [{ date: "2026-06-02", side: "BUY", ticker: "AAPL", shares: "5.5", price: "190", currency: "USD", result_pct: null }],
  recent_trades: [
    { date: "2026-06-03", side: "SELL", ticker: "SHOP", shares: "10", price: "120.5", currency: "CAD", result_pct: "6.2" },
    { date: "2026-06-02", side: "BUY", ticker: "AAPL", shares: "5.5", price: "190", currency: "USD", result_pct: null },
    { date: "2026-06-01", side: "BUY", ticker: "TD", shares: "20", price: "80", currency: "CAD", result_pct: null },
  ],
} as unknown as ReplayRow;

describe("LiveRun", () => {
  it("shows numbers, step line, chart and latest trades", () => {
    render(<LiveRun replay={base} />);
    expect(screen.getByText("Replaying · Jun 3")).toBeInTheDocument();
    expect(screen.getByText("Return so far")).toBeInTheDocument();
    expect(screen.getByText("Largest drop so far")).toBeInTheDocument();
    expect(screen.getByText("9")).toBeInTheDocument();
    expect(screen.getByText("✓ Prices fetched")).toBeInTheDocument();
    expect(screen.getByText(/Replaying day 74 of 126/)).toBeInTheDocument();
    expect(screen.getByText("Still to replay")).toBeInTheDocument();
    expect(screen.getByText(/Jun 3\s+Sell\s+SHOP 10 sh at \$120\.50 · \+6\.2%/)).toBeInTheDocument();
    expect(screen.getByText(/Jun 2\s+Buy\s+AAPL 5\.5 sh at US\$190\.00/)).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
  });

  it("a first point before the start day stays inside the plot", () => {
    const r = { ...base, series: [
      { date: "2026-05-31", return_pct: "0", value_cad: "50000" },
      { date: "2026-06-01", return_pct: "1", value_cad: "50500" },
    ] } as unknown as ReplayRow;
    const { container } = render(<LiveRun replay={r} />);
    const xs = (container.querySelector("polyline")!.getAttribute("points") ?? "").split(" ").map((p) => Number(p.split(",")[0]));
    expect(xs.length).toBe(2);
    for (const v of xs) expect(v).toBeGreaterThanOrEqual(6);
  });

  it("DAY bars skip days without trades", () => {
    const r = { ...base, kind: "DAY", trade_marks: [], days: [
      { date: "2026-06-01", trades: 0 }, { date: "2026-06-02", trades: 3 },
    ] } as unknown as ReplayRow;
    const { container } = render(<LiveRun replay={r} />);
    expect(container.querySelectorAll("[data-bar]")).toHaveLength(1);
  });

  it("PRICES phase shows the empty frame and the message", () => {
    const r = { ...base, phase: "PRICES", message: "Getting prices: daily prices (340 of 580 stocks)", step_done: 340, step_total: 580,
      series: [], trade_count: 0, recent_trades: [], trade_marks: [], end_value_cad: null, gain_cad: null, return_pct: null, largest_drop_pct: null } as unknown as ReplayRow;
    render(<LiveRun replay={r} />);
    expect(screen.getByText("The graph starts when the first day is replayed")).toBeInTheDocument();
    expect(screen.getByText("Getting prices: daily prices (340 of 580 stocks)")).toBeInTheDocument();
    expect(screen.getByText("Getting prices")).toBeInTheDocument();
    expect(screen.queryByText("Latest trades")).not.toBeInTheDocument();
  });

  it("queued and starting say so", () => {
    const { rerender } = render(<LiveRun replay={{ ...base, status: "QUEUED", phase: null, series: [], recent_trades: [] } as unknown as ReplayRow} />);
    expect(screen.getByText("Waiting to start", { selector: "strong" })).toBeInTheDocument();
    expect(document.querySelector(".live-dot")).toBeNull();
    rerender(<LiveRun replay={{ ...base, status: "RUNNING", phase: null, series: [], recent_trades: [] } as unknown as ReplayRow} />);
    expect(screen.getByText("Starting", { selector: "strong" })).toBeInTheDocument();
    expect(document.querySelector(".live-dot")).not.toBeNull();
  });

  it("a sell without a result shows no percent suffix", () => {
    const r = { ...base, recent_trades: [{ date: "2026-06-03", side: "SELL", ticker: "SHOP", shares: "10", price: "120.5", currency: "CAD", result_pct: null }] } as unknown as ReplayRow;
    render(<LiveRun replay={r} />);
    const li = screen.getByText(/SHOP 10 sh at/);
    expect(li.textContent).not.toMatch(/·/);
  });

  it("replaying before any point reads Replaying", () => {
    render(<LiveRun replay={{ ...base, series: [], recent_trades: [] } as unknown as ReplayRow} />);
    expect(screen.getByText("Replaying", { selector: "strong" })).toBeInTheDocument();
  });

  it("day replay draws a bar per day", () => {
    const r = { ...base, kind: "DAY", trade_marks: undefined, days: [{ date: "2026-06-02", trades: 3, pnl_cad: "10" }, { date: "2026-06-03", trades: 1, pnl_cad: "-5" }] } as unknown as ReplayRow;
    const { container } = render(<LiveRun replay={r} />);
    expect(container.querySelectorAll("[data-bar]")).toHaveLength(2);
  });

  it("passes trade details to the chart marks and day bars", () => {
    const { container, unmount } = render(<LiveRun replay={base} />);
    expect(container.querySelector("[data-mark] title")!.textContent).toBe("Buy AAPL 5.5 sh at US$190.00");
    unmount();
    const r = { ...base, kind: "DAY", trade_marks: undefined, days: [{ date: "2026-06-02", trades: 3, pnl_cad: "10" }, { date: "2026-06-03", trades: 1, pnl_cad: "-5" }] } as unknown as ReplayRow;
    const v = render(<LiveRun replay={r} />);
    const svg = v.container.querySelector("svg")!;
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    expect(v.container.querySelector(".lchart-readout")!.textContent).toContain("3 trades");
  });
});
