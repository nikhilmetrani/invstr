import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import SinglePick, { type PickOption } from "./SinglePick";
import { pick, picked } from "../testing/pick";

const short: PickOption<string>[] = [
  { value: "DAY", label: "Day" }, { value: "GTC", label: "Until cancelled" },
];
const long: PickOption<number>[] = [
  { value: 1, label: "RSI 30/70", group: "Investing", tag: "Investing", detail: "Buy when RSI 14 < 30" },
  { value: 2, label: "Golden cross", group: "Investing", detail: "Buy when SMA 50 crosses above SMA 200" },
  { value: 3, label: "RSI 2 pullback", group: "Investing", detail: "Buy when RSI 2 < 10" },
  { value: 4, label: "Breakout", group: "Investing" },
  { value: 5, label: "EMA crossover", group: "Investing" },
  { value: 6, label: "Stabilized", group: "Investing" },
  { value: 7, label: "ORB + VWAP", group: "Day trading", tag: "Day" },
  { value: 8, label: "VWAP pullback", group: "Day trading", meta: "1 account" },
];

function Harness<V extends string | number>({ options, start }: { options: PickOption<V>[]; start: V | null }) {
  const [v, setV] = useState<V | null>(start);
  return (
    <>
      <button type="button">outside</button>
      <SinglePick label="Choice" noun="strategies" value={v} options={options} onChange={setV} placeholder="Choose a strategy" />
      <output data-testid="v">{String(v)}</output>
    </>
  );
}

describe("SinglePick", () => {
  it("shows the placeholder, then the chosen label and tag", async () => {
    render(<Harness options={long} start={null} />);
    expect(screen.getByRole("combobox", { name: "Choice" })).toHaveTextContent("Choose a strategy");
    await pick("Choice", 1);
    expect(screen.getByTestId("v")).toHaveTextContent("1");
    expect(picked("Choice")).toBe("RSI 30/70");
    expect(screen.getByRole("combobox", { name: "Choice" })).toHaveTextContent("Investing");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("groups options under headings, with detail lines, and ticks the current one", async () => {
    render(<Harness options={long} start={3} />);
    await userEvent.click(screen.getByRole("combobox", { name: "Choice" }));
    const box = within(screen.getByRole("listbox", { name: "Choice" }));
    expect(box.getByText("Investing", { selector: ".mp-grp" })).toBeInTheDocument();
    expect(box.getByText("Day trading", { selector: ".mp-grp" })).toBeInTheDocument();
    expect(box.getByText("Buy when RSI 2 < 10")).toBeInTheDocument();
    expect(box.getByRole("option", { selected: true })).toHaveTextContent("RSI 2 pullback");
  });

  it("searches long lists over label and detail; short lists have no search", async () => {
    const { unmount } = render(<Harness options={long} start={null} />);
    await userEvent.click(screen.getByRole("combobox", { name: "Choice" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search strategies" }), "sma");
    expect(screen.getAllByRole("option").map((o) => o.dataset.value)).toEqual(["2"]);
    await userEvent.keyboard("{Enter}");
    expect(screen.getByTestId("v")).toHaveTextContent("2");
    unmount();
    render(<Harness options={short} start="DAY" />);
    await userEvent.click(screen.getByRole("combobox", { name: "Choice" }));
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("works from the keyboard: arrows open and move, Enter picks, Escape closes back on the field", async () => {
    render(<Harness options={short} start="DAY" />);
    const trig = screen.getByRole("combobox", { name: "Choice" });
    trig.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(trig).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(screen.getByTestId("v")).toHaveTextContent("GTC");
    expect(trig).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(trig).toHaveFocus();
  });

  it("jumps to an option by typing its first letter while closed", async () => {
    render(<Harness options={short} start="DAY" />);
    screen.getByRole("combobox", { name: "Choice" }).focus();
    await userEvent.keyboard("u");
    expect(screen.getByTestId("v")).toHaveTextContent("GTC");
  });

  it("closes on a click outside without changing the value", async () => {
    render(<Harness options={short} start="DAY" />);
    await userEvent.click(screen.getByRole("combobox", { name: "Choice" }));
    await userEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByTestId("v")).toHaveTextContent("DAY");
  });

  it("does not open when disabled", async () => {
    render(<SinglePick label="Locked" value="DAY" options={short} onChange={() => {}} disabled />);
    await userEvent.click(screen.getByRole("combobox", { name: "Locked" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
});
