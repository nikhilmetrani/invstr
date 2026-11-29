import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReplayPosition, ReplayRow } from "../../../api";
import Timeline, { spanOf } from "./Timeline";

let n = 0;
const pos = (o: Partial<ReplayPosition>): ReplayPosition => ({
  position_id: ++n, symbol_id: 1, ticker: "AAA", currency: "CAD", open: false,
  bought_at: "2026-10-02T14:00:00Z", bought_date: "2026-10-02", sold_at: "2026-11-14T14:00:00Z", sold_date: "2026-11-14",
  group: "2026-10", held_days: 43, held_minutes: null, shares: "10", buy_price: "142.1000", sell_price: "171.5000",
  cost_cad: "1421", result_cad: "612", result_pct: "20.7", exit: "SIGNAL", ...o,
});
const replay = { id: 1, kind: "INVESTING", status: "DONE", start: "2026-06-01", end: "2026-11-20" } as ReplayRow;
const bars = (c: HTMLElement) => c.querySelectorAll("rect.tl-bar");

describe("Timeline", () => {
  it("one lane per stock and one bar per position", () => {
    const rows = [pos({}), pos({ bought_date: "2026-07-01", bought_at: "2026-07-01T14:00:00Z" }), pos({ symbol_id: 2, ticker: "BBB" })];
    const { container } = render(<Timeline rows={rows} span={spanOf(replay)} />);
    expect(container.querySelectorAll(".tl-lane")).toHaveLength(2);
    expect(bars(container)).toHaveLength(3);
  });

  it("open position is hatched", () => {
    const { container } = render(<Timeline rows={[pos({ open: true, sold_at: null, sold_date: null, sell_price: null, result_cad: null, result_pct: null, exit: "OPEN" })]} span={spanOf(replay)} />);
    const id = container.querySelector("pattern")?.getAttribute("id");
    expect(id).toBeTruthy();
    expect(bars(container)[0].getAttribute("fill")).toBe(`url(#${id})`);
  });

  it("focus shows the readout", async () => {
    const { container } = render(<Timeline rows={[pos({})]} span={spanOf(replay)} />);
    await userEvent.tab();
    expect(document.activeElement).toBe(bars(container)[0]);
    const live = container.querySelector("[aria-live]") as HTMLElement;
    expect(live).toHaveTextContent("AAA · 2 Oct → 14 Nov · 43 days");
    expect(live).toHaveTextContent("Bought $142.10 · sold $171.50");
    expect(live).toHaveTextContent("+$612 · +20.7% · Signal");
  });

  it("more than 20 stocks shows 20 lanes and Show all N", async () => {
    const rows = Array.from({ length: 25 }, (_, i) => pos({ symbol_id: i + 1, ticker: `S${i + 1}`, result_cad: String(100 - i) }));
    const { container } = render(<Timeline rows={rows} span={spanOf(replay)} />);
    expect(container.querySelectorAll(".tl-lane")).toHaveLength(20);
    await userEvent.click(screen.getByRole("button", { name: "Show all 25" }));
    expect(container.querySelectorAll(".tl-lane")).toHaveLength(25);
  });

  it("open bar runs to the last replayed day, not the replay end", () => {
    const open = pos({ open: true, sold_at: null, sold_date: null, sell_price: null, result_cad: null, result_pct: null, exit: "OPEN" });
    const w = (r: ReplayRow) => Number(bars(render(<Timeline rows={[open]} span={spanOf(r)} />).container)[0].getAttribute("width"));
    const full = w(replay);
    const stopped = w({ ...replay, status: "STOPPED", series: [{ date: "2026-08-01", return_pct: "1" }] } as ReplayRow);
    expect(stopped).toBeLessThan(full);
  });

  it("a USD position's prices show US$", async () => {
    const { container } = render(<Timeline rows={[pos({ currency: "USD" })]} span={spanOf(replay)} />);
    await userEvent.tab();
    expect(container.querySelector("[aria-live]")).toHaveTextContent("Bought US$142.10 · sold US$171.50");
  });

  it("day replay axis labels match the local dates of the bars", () => {
    const day = { id: 2, kind: "DAY", status: "DONE", start: "2026-11-23", end: "2026-11-24" } as ReplayRow;
    const { container } = render(<Timeline rows={[pos({ bought_at: "2026-11-23T09:45:00", sold_at: "2026-11-23T10:15:00", sold_date: "2026-11-23" })]} span={spanOf(day)} />);
    const labels = [...container.querySelectorAll("svg text")].map((t) => t.textContent);
    expect(labels).toContain("23 Nov");
    expect(labels).toContain("24 Nov");
  });

  it("no stretched text", () => {
    const { container } = render(<Timeline rows={[pos({})]} span={spanOf(replay)} />);
    expect(container.querySelector('[preserveAspectRatio="none"]')).toBeNull();
  });

  it("a short reads Shorted … · covered", async () => {
    const { container } = render(<Timeline rows={[pos({ direction: "SHORT", buy_price: "171.5000", sell_price: "142.1000" })]} span={spanOf(replay)} />);
    await userEvent.tab();
    expect(container.querySelector("[aria-live]")).toHaveTextContent("Shorted $171.50 · covered $142.10");
  });
});

