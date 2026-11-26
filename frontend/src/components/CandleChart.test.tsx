import { fireEvent, render, screen } from "@testing-library/react";
import CandleChart, { type CandleBar } from "./CandleChart";

const day = (d: number) => Date.UTC(2026, 10, d);
const bars: CandleBar[] = [
  { x: day(2), open: 10, high: 12, low: 9, close: 11, volume: 1000 },
  { x: day(3), open: 11, high: 12, low: 8, close: 9, volume: 2500000 },
  { x: day(4), open: 9, high: 10, low: 9, close: 9, volume: 10 },
];
const fmt = (v: number) => v.toFixed(2);

describe("CandleChart", () => {
  it("colours candles by open and close", () => {
    const { container } = render(<CandleChart bars={bars} yFormat={fmt} label="Candles" />);
    const c = [...container.querySelectorAll("[data-candle]")].map((e) => e.getAttribute("data-candle"));
    expect(c).toEqual(["up", "down", "up"]);   // flat day counts as up
    expect(container.querySelector('[data-candle="up"]')!.getAttribute("fill")).toBe("var(--up)");
    expect(container.querySelector('[data-candle="down"]')!.getAttribute("fill")).toBe("var(--down)");
  });

  it("reads O, H, L, C and volume with the keyboard", () => {
    render(<CandleChart bars={bars} yFormat={fmt} label="Candles" />);
    const svg = screen.getByRole("img", { name: "Candles" });
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    const live = document.querySelector("[aria-live]")!.textContent!;
    expect(live).toMatch(/O 11\.00 H 12\.00 L 8\.00 C 9\.00 adjusted/);
    expect(live).toMatch(/Volume 2\.5M/);
  });

  it("shades pre and post sessions", () => {
    const withSessions = bars.map((b, i) => ({ ...b, session: i === 1 ? "REGULAR" as const : "PRE" as const }));
    const { container } = render(<CandleChart bars={withSessions} yFormat={fmt} label="Candles" />);
    expect(container.querySelectorAll("[data-shade]").length).toBe(2);
  });
});
