import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReplayRow } from "../../api";
import RunHeadline, { SideSwitch } from "./RunHeadline";
import { loadRunPrefs, saveRunPrefs, type Side } from "./replayText";
import { useState } from "react";

const side = (ccy: "CAD" | "USD", over = {}) => ({
  used: true, currency: ccy, start_value: "25000.00", end_value: "26000.00", flows: "0.00", gain: "1000.00", pct: "4.0",
  series: [], buy_and_hold: { gain: "500.00", pct: "2.0", series: [] }, ...over,
});
const base = {
  kind: "INVESTING", status: "DONE", return_pct: "1.9", end_value_cad: "61066.00", start_value_cad: "59928.00", gain_cad: "1138.00",
  buy_and_hold: { return_pct: "1.0", largest_drop_pct: "-2", gain_cad: "599.00", end_value_cad: "60527.00" }, sides: { CAD: side("CAD"), USD: side("USD", { start_value: "20000.00", end_value: "19000.00", gain: "-1000.00", pct: "-5.0" }) },
} as unknown as ReplayRow;

function Harness({ replay }: { replay: ReplayRow }) {
  const [s, setS] = useState<Side>(loadRunPrefs().side);
  return (
    <>
      <SideSwitch replay={replay} side={s} onSide={(v) => { setS(v); saveRunPrefs({ ...loadRunPrefs(), side: v }); }} />
      <RunHeadline replay={replay} side={s} />
    </>
  );
}

beforeEach(() => localStorage.clear());

describe("RunHeadline", () => {
  it("shows dollars big and % with start → end under it", () => {
    render(<Harness replay={base} />);
    expect(screen.getByText("+$1,138")).toHaveClass("stat-value", "up");
    expect(screen.getByText("+1.9% · $59,928 → $61,066 CAD")).toBeInTheDocument();
    expect(screen.getByText("+$599")).toHaveClass("stat-value", "up");
    expect(screen.getByText("+1.0% · $59,928 → $60,527 CAD")).toBeInTheDocument();
    for (const l of ["Replay", "Buy-and-hold", "Largest drop", "Win rate"]) expect(screen.getByText(l)).toHaveClass("stat-label");
  });

  it("largest drop and win rate come from the replay", () => {
    render(<Harness replay={{ ...base, largest_drop_pct: "-3.8", win_rate: "60", closed_trades: 5 } as ReplayRow} />);
    expect(screen.getByText("-3.8%")).toBeInTheDocument();
    expect(screen.getByText("60%")).toBeInTheDocument();
    expect(screen.getByText("5 closed trades")).toBeInTheDocument();
  });

  it("buy-and-hold says n/a with the reason when there is none", () => {
    render(<Harness replay={{ ...base, buy_and_hold: null } as ReplayRow} />);
    expect(screen.getByText("n/a")).toBeInTheDocument();
    expect(screen.getByText("No comparison for this run")).toBeInTheDocument();
  });

  it("a small loss rounds to $0 without a minus", () => {
    render(<Harness replay={{ ...base, gain_cad: "-0.40" }} />);
    expect(screen.getByText("+$0")).toBeInTheDocument();
  });

  it("USD switch shows US$ figures", async () => {
    render(<Harness replay={base} />);
    await userEvent.click(screen.getByRole("button", { name: "USD" }));
    expect(screen.getByText("-US$1,000")).toHaveClass("stat-value", "down");
    expect(screen.getByText("-5.0% · US$20,000 → US$19,000")).toBeInTheDocument();
    expect(screen.getByText("Buy-and-hold · USD stocks")).toBeInTheDocument();
  });

  it("money converted into a side shows what was put in", async () => {
    const usd = side("USD", { start_value: "25000.00", moved_in: "17269.00", moved_out: "0.00", end_value: "45711.00", gain: "3442.00", pct: "8.1" });
    render(<Harness replay={{ ...base, sides: { ...base.sides!, USD: usd } }} />);
    await userEvent.click(screen.getByRole("button", { name: "USD" }));
    expect(screen.getByText("+8.1% of US$42,269 put in · US$25,000 + US$17,269 converted in → US$45,711")).toBeInTheDocument();
  });

  it("money moved out of a side is named; no flow part without flows", async () => {
    const cad = side("CAD", { start_value: "25000.00", moved_in: "0.00", moved_out: "17269.00", end_value: "8100.00", gain: "369.00", pct: "1.5" });
    render(<Harness replay={{ ...base, sides: { CAD: cad, USD: side("USD", { moved_in: "0.00", moved_out: "0.00" }) } }} />);
    await userEvent.click(screen.getByRole("button", { name: "CAD" }));
    expect(screen.getByText("+1.5% · $25,000 · $17,269 moved to USD → $8,100 CAD")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "USD" }));
    expect(screen.getByText("+4.0% · US$25,000 → US$26,000")).toBeInTheDocument();
  });

  it("unused side is disabled", () => {
    render(<Harness replay={{ ...base, sides: { ...base.sides!, USD: side("USD", { used: false }) } }} />);
    const b = screen.getByRole("button", { name: "USD" });
    expect(b).toBeDisabled();
    expect(b).toHaveAttribute("title", "Not used in this replay");
    expect(screen.getByRole("button", { name: "Combined C$" })).toBeEnabled();
  });

  it("choice is remembered", async () => {
    const { unmount } = render(<Harness replay={base} />);
    await userEvent.click(screen.getByRole("button", { name: "USD" }));
    unmount();
    render(<Harness replay={base} />);
    expect(screen.getByRole("button", { name: "USD" })).toHaveAttribute("aria-pressed", "true");
  });

  it("no switch while running", () => {
    render(<Harness replay={{ ...base, status: "RUNNING", sides: null }} />);
    expect(screen.queryByRole("button", { name: "USD" })).not.toBeInTheDocument();
  });
});
