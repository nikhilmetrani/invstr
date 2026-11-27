import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import MultiPick, { type PickItem } from "./MultiPick";

const items: PickItem[] = [
  { id: 1, label: "RSI 30/70", detail: "Buy when RSI 14 < 30" },
  { id: 2, label: "Golden cross", detail: "Buy when SMA 50 crosses above SMA 200" },
  { id: 3, label: "RSI 2 pullback", detail: "Buy when RSI 2 < 10" },
  { id: 4, label: "Breakout", detail: "Buy when Close > Highest high 20" },
];

function Harness({ start = [1], onCreate }: { start?: number[]; onCreate?: (n: string) => void }) {
  const [sel, setSel] = useState(start);
  const [list, setList] = useState(items);
  return (
    <>
      <span>outside</span>
      <MultiPick label="Strategies" noun="strategies" items={list} selected={sel}
        onToggle={(id, on) => setSel((s) => (on ? [...s, id] : s.filter((x) => x !== id)))} onClear={() => setSel([])}
        onCreate={onCreate ? (n) => { onCreate(n); const id = list.length + 1; setList([...list, { id, label: n }]); setSel((s) => [...s, id]); } : undefined} />
      <output data-testid="sel">{sel.join(",")}</output>
    </>
  );
}

const open = () => userEvent.click(screen.getByRole("button", { name: "Strategies" }));
const box = () => within(screen.getByRole("listbox", { name: "Strategies" }));

describe("MultiPick", () => {
  it("shows the chosen items as chips; × removes one without opening", async () => {
    render(<Harness start={[1, 2]} />);
    expect(screen.getByText("RSI 30/70")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Golden cross" }));
    expect(screen.getByTestId("sel")).toHaveTextContent(/^1$/);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("collapses to two chips and +N more past three", () => {
    render(<Harness start={[1, 2, 3, 4]} />);
    expect(screen.getByText("+2 more")).toBeInTheDocument();
  });

  it("opens with the search focused, chosen first under headings", async () => {
    render(<Harness start={[3]} />);
    await open();
    expect(screen.getByRole("combobox", { name: "Search strategies" })).toHaveFocus();
    const opts = box().getAllByRole("option").map((o) => o.textContent);
    expect(opts[0]).toMatch(/^RSI 2 pullback/);
    expect(box().getByText("Chosen")).toBeInTheDocument();
    expect(box().getByText("Others")).toBeInTheDocument();
  });

  it("search matches the name and the rules line", async () => {
    render(<Harness />);
    await open();
    await userEvent.type(screen.getByRole("combobox"), "sma");
    expect(box().getAllByRole("option").map((o) => o.textContent)).toEqual([expect.stringMatching(/^Golden cross/)]);
    await userEvent.clear(screen.getByRole("combobox"));
    await userEvent.type(screen.getByRole("combobox"), "zzz");
    expect(box().getByRole("status")).toHaveTextContent("No strategies match “zzz”");
  });

  it("ticks by click and by arrow keys + Enter; order stays put while open", async () => {
    render(<Harness start={[]} />);
    await open();
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(screen.getByTestId("sel")).toHaveTextContent(/^2$/);
    await userEvent.click(box().getByRole("option", { name: /^Breakout/ }));
    expect(screen.getByTestId("sel")).toHaveTextContent("2,4");
    expect(box().getAllByRole("option").at(-1)).toHaveTextContent(/^Breakout/);
    expect(screen.getByText("2 of 4 chosen")).toBeInTheDocument();
  });

  it("closes on Escape (focus back on the trigger) and on an outside click", async () => {
    render(<Harness />);
    await open();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Strategies" })).toHaveFocus();
    await open();
    await userEvent.click(screen.getByText("outside"));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("Clear unticks everything", async () => {
    render(<Harness start={[1, 2]} />);
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.getByTestId("sel")).toBeEmptyDOMElement();
  });

  it("offers to create a list when nothing has that name", async () => {
    const made: string[] = [];
    render(<Harness onCreate={(n) => made.push(n)} />);
    await open();
    await userEvent.type(screen.getByRole("combobox"), "rsi 30/70");
    expect(screen.queryByRole("button", { name: /Create/ })).not.toBeInTheDocument();
    await userEvent.clear(screen.getByRole("combobox"));
    await userEvent.type(screen.getByRole("combobox"), "AI infra{Enter}");
    expect(made).toEqual(["AI infra"]);
    expect(screen.getByTestId("sel")).toHaveTextContent("1,5");
  });

  it("an All row ticks everything and shows as one chip", async () => {
    function AllHarness() {
      const [all, setAll] = useState(false);
      return <MultiPick label="Watchlists" noun="watchlists" items={items} selected={[]} onToggle={() => {}}
        all={{ on: all, label: "All watchlists", count: 9, onChange: setAll }} />;
    }
    render(<AllHarness />);
    await userEvent.click(screen.getByRole("button", { name: "Watchlists" }));
    const lb = within(screen.getByRole("listbox", { name: "Watchlists" }));
    await userEvent.click(lb.getByRole("option", { name: /^All watchlists/ }));
    expect(lb.getAllByRole("option").every((o) => o.getAttribute("aria-selected") === "true")).toBe(true);
    expect(screen.getByText("All watchlists · 9 stocks")).toBeInTheDocument();
  });

  it("the button trigger shows a count", () => {
    render(<MultiPick trigger="button" label="Watchlists" noun="watchlists" items={items} selected={[1, 2]} onToggle={() => {}} />);
    expect(screen.getByRole("button", { name: /^Watchlists/ })).toHaveTextContent("Watchlists · 2");
  });
});
