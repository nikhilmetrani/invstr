import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import CompareChart, { cutAndRebase } from "./CompareChart";
import type { CompareRow } from "../api";

const stats = { closed: 0, win_rate: null, avg_gain_pct: null, avg_loss_pct: null, realized_cad: null };
const row = (id: number, name: string, series: [string, string][]): CompareRow => ({
  account_id: id, name, strategies: [], auto_trade: true, stats, return_pct: null, max_drawdown_pct: null,
  invested_pct: null, series: series.map(([date, return_pct]) => ({ date, return_pct })),
});
const A = row(1, "Alpha", [["2026-09-01", "0.00"], ["2026-11-19", "10.00"], ["2026-11-20", "-1.00"]]);
const B = row(2, "Beta", [["2026-11-18", "0.00"], ["2026-11-20", "2.00"]]);

describe("cutAndRebase", () => {
  it("cuts by date and rebases to 0% at the first point in range", () => {
    const got = cutAndRebase(A.series, "2026-11-19");
    expect(got.map((p) => p.return_pct)).toEqual(["0.00", "-10.00"]);
  });
  it("keeps everything when the cut is before the first point", () => {
    expect(cutAndRebase(A.series, "2020-01-01").map((p) => p.return_pct)).toEqual(["0.00", "10.00", "-1.00"]);
  });
});

describe("CompareChart", () => {
  it("draws a line per account with a legend that hides and shows lines", async () => {
    const { container } = render(<CompareChart rows={[A, B]} range="ALL" />);
    expect(container.querySelectorAll("polyline")).toHaveLength(2);
    const legend = screen.getByRole("button", { name: "Alpha" });
    await userEvent.click(legend);
    expect(container.querySelectorAll("polyline")).toHaveLength(1);
    expect(legend).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(legend);
    expect(container.querySelectorAll("polyline")).toHaveLength(2);
  });

  it("a range tab shortens the lines", () => {
    const all = render(<CompareChart rows={[A]} range="ALL" />).container.querySelector("polyline")!.getAttribute("points")!;
    const month = render(<CompareChart rows={[A]} range="1M" />).container.querySelector("polyline")!.getAttribute("points")!;
    expect(all.split(" ")).toHaveLength(3);
    expect(month.split(" ")).toHaveLength(2);
  });

  it("draws no line for an account without a series", () => {
    const { container } = render(<CompareChart rows={[row(3, "Empty", [])]} range="ALL" />);
    expect(container.querySelectorAll("polyline")).toHaveLength(0);
  });
});
