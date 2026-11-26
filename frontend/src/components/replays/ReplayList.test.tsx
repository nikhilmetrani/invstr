import { render, screen } from "@testing-library/react";
import ReplayList from "./ReplayList";
import type { ReplayRow } from "../../api";

const row = (o: object) => ({
  id: 1, kind: "INVESTING", strategy: "Golden cross", start: "2026-06-01", end: "2026-11-20", status: "RUNNING", progress: 58,
  message: "Replaying day 74 of 126", started_at: null, step_done: 74, step_total: 126, step_started_at: null, stop_requested: false,
  phase: "REPLAYING", trade_count: 9, watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: [], scan_top_n: 20, broader: false, months: 6, days_requested: 126, return_pct: "4.8", spark: ["0", "2", "4.8"], buy_and_hold: null, ...o,
}) as unknown as ReplayRow;

const props = { openId: null, ticked: [], onOpen: () => {}, onTick: () => {}, onStop: () => {}, stopping: false };

describe("ReplayList growing rows", () => {
  it("replaying row shows day, spark with shaded rest, return so far and Stop", () => {
    const { container } = render(<ReplayList rows={[row({})]} {...props} />);
    expect(screen.getByText(/day 74 of 126/)).toBeInTheDocument();
    expect(container.querySelector(".live-dot")).not.toBeNull();
    expect(container.querySelector("svg.rp-spark polyline")).not.toBeNull();
    const pending = container.querySelector("svg.rp-spark [data-pending]");
    expect(pending).not.toBeNull();
    expect(Number(pending!.getAttribute("width"))).toBeCloseTo(56 * (1 - 74 / 126), 1);
    expect(screen.getByText("+4.8%")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
  });

  it("spark grows: points stop where the shade starts", () => {
    const last = (c: HTMLElement) => Number(c.querySelector("svg.rp-spark polyline")!.getAttribute("points")!.trim().split(" ").at(-1)!.split(",")[0]);
    const a = render(<ReplayList rows={[row({})]} {...props} />);
    expect(last(a.container)).toBeLessThanOrEqual(56 * (74 / 126) + 0.1);
    a.unmount();
    const b = render(<ReplayList rows={[row({ status: "DONE", phase: null })]} {...props} />);
    expect(last(b.container)).toBe(56);
  });

  it("prices row stays as it was", () => {
    const { container } = render(<ReplayList rows={[row({ phase: "PRICES", message: "Getting prices", return_pct: null, spark: [] })]} {...props} />);
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
    expect(container.querySelector(".rp-spark")).toBeNull();
    expect(container.querySelector(".live-dot")).toBeNull();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
  });
});

describe("ReplayList busy row lines", () => {
  it("status and timing are separate elements", () => {
    render(<ReplayList rows={[row({ started_at: "2026-11-24T10:00:00" })]} {...props} />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent(/^Replaying · day 74 of 126$/);
    const line = status.parentElement!;
    expect(line).toHaveClass("row-meta");
    expect(line).toHaveTextContent(/^Replaying · day 74 of 126$/);
    expect(line.nextElementSibling).toHaveClass("row-meta");
    expect(line.nextElementSibling).toHaveTextContent(/^Running for/);
  });
});
