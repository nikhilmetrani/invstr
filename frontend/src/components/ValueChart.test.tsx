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
});
