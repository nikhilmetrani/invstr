import { render, screen } from "@testing-library/react";
import ValueChart from "./ValueChart";
import type { HistoryPoint } from "../api";

describe("ValueChart", () => {
  it("renders account value with C$ labels", () => {
    const points = [
      { date: "2026-11-01", total_cad: "50000.00" },
      { date: "2026-11-20", total_cad: "52000.00" },
    ] as HistoryPoint[];
    const { container } = render(<ValueChart points={points} />);
    const svg = screen.getByLabelText("Account value over time");
    expect(svg.tagName.toLowerCase()).toBe("svg");
    expect(container.textContent).toContain("C$");
  });

  const draw = (a: string, b: string) => render(<ValueChart points={[
    { date: "2026-11-01", total_cad: a }, { date: "2026-11-20", total_cad: b },
  ] as HistoryPoint[]} />).container;

  it("draws a falling period in the down colour", () => {
    expect(draw("100", "90").querySelector("polyline")?.getAttribute("stroke")).toBe("var(--down)");
  });
  it("draws a flat period in the up colour with an end dot", () => {
    const c = draw("100", "100");
    expect(c.querySelector("polyline")?.getAttribute("stroke")).toBe("var(--up)");
    expect(c.querySelector("circle[data-end]")).not.toBeNull();
  });

  it("shows the empty message and no chart for a single point", () => {
    const { container } = render(<ValueChart points={[{ date: "2026-11-01", total_cad: "100" }] as HistoryPoint[]} />);
    expect(container.querySelector("svg")).toBeNull();
    expect(container).toHaveTextContent("Not enough days to draw a graph.");
  });
});
