import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LineChart, { niceTicks, type ChartLine } from "./LineChart";

const d = (iso: string) => Date.parse(`${iso}T00:00:00Z`);
const A: ChartLine = { id: "a", label: "A", color: "var(--series-1)", points: [
  { x: d("2026-09-01"), y: 0 }, { x: d("2026-09-22"), y: 5 }, { x: d("2026-10-30"), y: 12 }] };
const B: ChartLine = { id: "b", label: "B", color: "var(--series-2)", dashed: true, points: [
  { x: d("2026-09-01"), y: 1, note: "bought" }, { x: d("2026-09-22"), y: 3 }, { x: d("2026-10-30"), y: 4 }] };
const fmt = (v: number) => `${v.toFixed(1)}%`;

describe("LineChart", () => {
  it("draws one path per line, dashed lines dashed", () => {
    const { container } = render(<LineChart lines={[A, B]} xKind="date" yFormat={fmt} label="chart" />);
    const lines = container.querySelectorAll("svg polyline");
    expect(lines).toHaveLength(2);
    expect(container.querySelectorAll('polyline[stroke-dasharray="6 4"]')).toHaveLength(1);
  });

  it("never stretches text", () => {
    const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" />);
    expect(container.querySelector("svg")!.getAttribute("preserveAspectRatio")).not.toBe("none");
  });

  it("legend toggles a line", async () => {
    const { container } = render(<LineChart lines={[A, B]} xKind="date" yFormat={fmt} label="chart" />);
    await userEvent.click(screen.getByRole("button", { name: "B" }));
    expect(screen.getByRole("button", { name: "B" })).toHaveAttribute("aria-pressed", "false");
    expect(container.querySelectorAll("svg polyline")).toHaveLength(1);
  });

  it("keyboard readout", () => {
    const { container } = render(<LineChart lines={[A, B]} xKind="date" yFormat={fmt} label="chart" />);
    const svg = container.querySelector("svg")!;
    svg.focus();
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    const live = container.querySelector('[aria-live="polite"]')!;
    expect(live.textContent).toContain("Sep 1");
    expect(live.textContent).toContain("0.0%");
    expect(live.textContent).toContain("1.0%");
    expect(live.textContent).toContain("bought");
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    expect(live.textContent).toContain("Sep 22");
    fireEvent.keyDown(svg, { key: "Escape" });
    expect(live.textContent).toBe("");
  });

  it("index axis labels", () => {
    const line: ChartLine = { id: "i", label: "I", color: "var(--series-1)",
      points: [0, 25, 50, 75, 100].map((x) => ({ x, y: x / 10 })) };
    render(<LineChart lines={[line]} xKind="index" yFormat={fmt} label="chart" />);
    expect(screen.getByText("Day 0")).toBeInTheDocument();
  });

  it("two one-point lines are still an empty graph", () => {
    const a: ChartLine = { ...A, points: [A.points[0]] };
    const b: ChartLine = { ...A, id: "b", points: [A.points[0]] };
    render(<LineChart lines={[a, b]} xKind="date" yFormat={fmt} label="chart" />);
    expect(screen.getByText("Not enough days to draw a graph.")).toBeInTheDocument();
  });

  it("empty state", () => {
    const one: ChartLine = { ...A, points: [A.points[0]] };
    const { container } = render(<LineChart lines={[one]} xKind="date" yFormat={fmt} label="chart" />);
    expect(screen.getByText("Not enough days to draw a graph.")).toBeInTheDocument();
    expect(container.querySelector("svg")).toBeNull();
  });
});

describe("LineChart y axis and end dot", () => {
  const line: ChartLine = { id: "a", label: "A", color: "var(--up)", points: [{ x: 1, y: 1 }, { x: 2, y: 5 }] };
  const fmt = (v: number) => `${v}`;
  it("puts y labels left of the plot, right aligned", () => {
    const { container } = render(<LineChart lines={[line]} xKind="index" yFormat={fmt} label="g" />);
    const t = [...container.querySelectorAll("text")].filter((n) => n.getAttribute("text-anchor") === "end" && Number(n.getAttribute("x")) < 56);
    expect(t.length).toBeGreaterThan(2);
  });
  it("draws the end dot only when asked", () => {
    const { container, rerender } = render(<LineChart lines={[line]} xKind="index" yFormat={fmt} label="g" />);
    expect(container.querySelector("circle[data-end]")).toBeNull();
    rerender(<LineChart lines={[line]} xKind="index" yFormat={fmt} label="g" endDot />);
    expect(container.querySelector("circle[data-end]")).not.toBeNull();
  });
});

describe("niceTicks", () => {
  it("returns round steps covering the range", () => {
    const t = niceTicks(0, 13);
    const step = t[1] - t[0];
    expect(t.every((v) => Math.abs(v / step - Math.round(v / step)) < 1e-9)).toBe(true);
    expect(t[0]).toBeLessThanOrEqual(0);
    expect(t.at(-1)!).toBeGreaterThanOrEqual(13);
    expect(t).toEqual([0, 5, 10, 15]);
  });
  it("handles a flat range", () => {
    expect(niceTicks(3, 3).length).toBeGreaterThan(1);
  });

  it("short date ranges never repeat an x label", () => {
    const pts = ["2026-11-20", "2026-11-23", "2026-11-24"].map((iso, i) => ({ x: d(iso), y: i }));
    const { container } = render(<LineChart lines={[{ id: "s", label: "S", color: "var(--series-1)", points: pts }]} xKind="date" yFormat={fmt} label="chart" />);
    const texts = [...container.querySelectorAll("svg > text")].map((t) => t.textContent).filter((t) => /^[A-Z][a-z]{2} \d+$/.test(t ?? ""));
    expect(new Set(texts).size).toBe(texts.length);
    expect(texts).toEqual(["Nov 20", "Nov 23", "Nov 24"]);
  });

  it("two points show exactly their two dates", () => {
    const pts = [{ x: d("2026-11-23"), y: 1 }, { x: d("2026-11-24"), y: 2 }];
    const { container } = render(<LineChart lines={[{ id: "s", label: "S", color: "var(--series-1)", points: pts }]} xKind="date" yFormat={fmt} label="chart" />);
    const texts = [...container.querySelectorAll("svg > text")].map((t) => t.textContent).filter((t) => /^[A-Z][a-z]{2} \d+$/.test(t ?? ""));
    expect(texts).toEqual(["Nov 23", "Nov 24"]);
  });

  describe("growing line options", () => {
    const dom: [number, number] = [d("2026-09-01"), d("2026-12-01")];
    const grow = (extra = {}) => (
      <LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" xDomain={dom} {...extra} />);

    it("scales into xDomain so the last point is left of the right edge", () => {
      const { container } = render(grow({ pendingFrom: d("2026-10-30") }));
      const dot = container.querySelector("circle[data-dot]")!;
      expect(Number(dot.getAttribute("cx"))).toBeLessThan(548 - 20);
    });

    it("shows Still to replay with pendingFrom only", () => {
      const { rerender } = render(grow());
      expect(screen.queryByText("Still to replay")).toBeNull();
      rerender(grow({ pendingFrom: d("2026-10-30") }));
      expect(screen.getByText("Still to replay")).toBeInTheDocument();
    });

    it("draws marks, at most 200 newest", () => {
      const marks = Array.from({ length: 300 }, (_, i) => ({ x: d("2026-09-01") + i * 3600_000, kind: (i % 2 ? "up" : "down") as "up" | "down" }));
      const { container } = render(grow({ marks }));
      expect(container.querySelectorAll("[data-mark]")).toHaveLength(200);
      expect(container.querySelectorAll('[data-mark="up"]').length).toBeGreaterThan(0);
      expect(container.querySelectorAll('[data-mark="down"]').length).toBeGreaterThan(0);
    });

    it("draws bars", () => {
      const { container } = render(grow({ bars: [{ x: d("2026-09-22"), n: 2 }, { x: d("2026-10-30"), n: 5 }] }));
      expect(container.querySelectorAll("[data-bar]")).toHaveLength(2);
    });

    it("draws the empty frame with emptyText and no points", () => {
      const { container } = render(
        <LineChart lines={[{ ...A, points: [] }]} xKind="date" yFormat={fmt} label="chart" xDomain={dom} emptyText="Starting" />);
      expect(screen.getByText("Starting")).toBeInTheDocument();
      expect(container.querySelector("svg")).not.toBeNull();
    });

    it("draws the dot for a single point", () => {
      const { container } = render(
        <LineChart lines={[{ ...A, points: [A.points[0]] }]} xKind="date" yFormat={fmt} label="chart" xDomain={dom} emptyText="Starting" pendingFrom={A.points[0].x} />);
      expect(container.querySelector("circle[data-dot]")).not.toBeNull();
    });

    it("a single point with emptyText shows only the empty text, not the pending shade", () => {
      render(<LineChart lines={[{ ...A, points: [A.points[0]] }]} xKind="date" yFormat={fmt} label="chart" xDomain={dom} emptyText="Starting" pendingFrom={A.points[0].x} />);
      expect(screen.getByText("Starting")).toBeInTheDocument();
      expect(screen.queryByText("Still to replay")).toBeNull();
    });

    it("without the new props nothing extra renders", () => {
      const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" />);
      expect(container.querySelector("[data-dot],[data-mark],[data-bar]")).toBeNull();
    });

    it("mark fills use the --up and --down tokens", () => {
      const { container } = render(grow({ marks: [{ x: d("2026-09-22"), kind: "up" }, { x: d("2026-10-30"), kind: "down" }] }));
      expect(container.querySelector('[data-mark="up"]')!.getAttribute("fill")).toBe("var(--up)");
      expect(container.querySelector('[data-mark="down"]')!.getAttribute("fill")).toBe("var(--down)");
    });

    it("hides the Still to replay label when the shade is narrow", () => {
      render(grow({ pendingFrom: d("2026-11-29") }));
      expect(screen.queryByText("Still to replay")).toBeNull();
    });

    it("does not repeat x labels on a short sparse domain", () => {
      const short: [number, number] = [d("2026-09-01"), d("2026-09-03")];
      const { container } = render(
        <LineChart lines={[{ ...A, points: [{ x: d("2026-09-01"), y: 1 }, { x: d("2026-09-02"), y: 2 }] }]} xKind="date" yFormat={fmt} label="chart" xDomain={short} />);
      const texts = [...container.querySelectorAll("svg text")].map((t) => t.textContent).filter((t) => /^[A-Z][a-z]{2} \d+$/.test(t ?? ""));
      expect(texts.length).toBeGreaterThan(0);
      expect(new Set(texts).size).toBe(texts.length);
    });
  });

  describe("trade details", () => {
    const m = (label: string, kind: "up" | "down" = "up", day = "2026-09-22") => ({ x: d(day), kind, label });
    const readout = (c: HTMLElement) => c.querySelector(".lchart-readout")!;

    it("readout lists the labels of the marks on the cursor date, even past the drawn ones", () => {
      const marks = [m("Buy NVDA 12 sh at US$118.40"), m("Sell SHOP 30 sh at C$96.10 · +6.2%", "down"), m("Buy TD 1 sh at C$80.00", "up", "2026-10-30")];
      const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" marks={marks} />);
      const svg = container.querySelector("svg")!;
      fireEvent.keyDown(svg, { key: "ArrowRight" });
      expect(readout(container).textContent).not.toContain("NVDA");
      fireEvent.keyDown(svg, { key: "ArrowRight" });
      expect(readout(container).textContent).toContain("Buy NVDA 12 sh at US$118.40");
      expect(readout(container).textContent).toContain("Sell SHOP 30 sh at C$96.10 · +6.2%");
      expect(readout(container).textContent).not.toContain("TD");
      expect(container.querySelector('[aria-live="polite"]')!.textContent).toContain("Buy NVDA 12 sh at US$118.40");
    });

    it("shows at most 6 labels then how many more", () => {
      const marks = Array.from({ length: 9 }, (_, i) => m(`Buy T${i} 1 sh at C$1.00`));
      const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" marks={marks} />);
      const svg = container.querySelector("svg")!;
      fireEvent.keyDown(svg, { key: "ArrowRight" });
      fireEvent.keyDown(svg, { key: "ArrowRight" });
      const text = readout(container).textContent!;
      expect(text).toContain("Buy T5 ");
      expect(text).not.toContain("Buy T6 ");
      expect(text).toContain("+3 more");
      expect(container.querySelector('[aria-live="polite"]')!.textContent).toContain("and 3 more");
    });

    it("drawn marks carry their label as a title", () => {
      const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" marks={[m("Buy NVDA 12 sh at US$118.40")]} />);
      expect(container.querySelector("[data-mark] title")!.textContent).toBe("Buy NVDA 12 sh at US$118.40");
    });

    it("a bar's label shows in the readout", () => {
      const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" bars={[{ x: d("2026-09-22"), n: 3, label: "3 trades" }]} />);
      const svg = container.querySelector("svg")!;
      fireEvent.keyDown(svg, { key: "ArrowRight" });
      fireEvent.keyDown(svg, { key: "ArrowRight" });
      expect(readout(container).textContent).toContain("3 trades");
    });

    it("without labels the readout is unchanged", () => {
      const { container } = render(<LineChart lines={[A]} xKind="date" yFormat={fmt} label="chart" marks={[{ x: d("2026-09-22"), kind: "up" }]} />);
      fireEvent.keyDown(container.querySelector("svg")!, { key: "ArrowRight" });
      fireEvent.keyDown(container.querySelector("svg")!, { key: "ArrowRight" });
      expect(readout(container).querySelectorAll(".lchart-readout-label")).toHaveLength(0);
      expect(container.querySelector("[data-mark] title")).toBeNull();
    });
  });
});

describe("LineChart long axes", () => {
  const series = (days: number): ChartLine => ({ id: "s", label: "S", color: "var(--up)",
    points: Array.from({ length: 30 }, (_, i) => ({ x: d("2021-01-01") + (i * days * 86_400_000) / 29, y: i })) });
  const texts = (c: HTMLElement) => [...c.querySelectorAll("svg text")].map((t) => t.textContent!);
  it("adds the year to month labels over more than 400 days", () => {
    const { container } = render(<LineChart lines={[series(1500)]} xKind="date" yFormat={fmt} label="c" />);
    expect(texts(container).some((t) => /^[A-Z][a-z]{2} ’\d\d$/.test(t))).toBe(true);
  });
  it("keeps bare month names for a year or less", () => {
    const { container } = render(<LineChart lines={[series(360)]} xKind="date" yFormat={fmt} label="c" />);
    const t = texts(container);
    expect(t.some((x) => /^[A-Z][a-z]{2}$/.test(x))).toBe(true);
    expect(t.some((x) => x.includes("’"))).toBe(false);
  });
});
