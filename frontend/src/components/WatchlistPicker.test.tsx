import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import WatchlistPicker, { type WatchlistChoice } from "./WatchlistPicker";
import type { Watchlist } from "../api";

const sym = (id: number, ticker: string) => ({ id, ticker, currency: "USD" as const, exchange: "SMART", con_id: null, name: ticker });
const lists: Watchlist[] = [
  { id: 1, name: "Tech", items: [sym(10, "AAPL"), sym(11, "MSFT")] },
  { id: 2, name: "Banks", items: [sym(11, "MSFT"), sym(12, "RY")] },
  { id: 3, name: "Energy", items: [sym(13, "CNQ")] },
];

function Harness({ start, seen }: { start: WatchlistChoice; seen: WatchlistChoice[] }) {
  const [v, setV] = useState(start);
  return <WatchlistPicker lists={lists} all={v.all} ids={v.ids} onChange={(n) => { seen.push(n); setV(n); }} />;
}

describe("WatchlistPicker", () => {
  it("the button lists the ticked names, All watchlists or None", () => {
    const { unmount } = render(<WatchlistPicker lists={lists} all={false} ids={[1, 3]} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Watchlists" })).toHaveTextContent("Tech, Energy");
    unmount();
    const b = render(<WatchlistPicker lists={lists} all ids={[]} onChange={() => {}} />);
    expect(screen.getByRole("button")).toHaveTextContent("All watchlists");
    b.unmount();
    render(<WatchlistPicker lists={lists} all={false} ids={[]} onChange={() => {}} />);
    expect(screen.getByRole("button")).toHaveTextContent("None");
  });

  it("shows the counts, the select-all count de-duplicated", async () => {
    render(<Harness start={{ all: false, ids: [] }} seen={[]} />);
    await userEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("checkbox", { name: /Select all/ }).closest("label")).toHaveTextContent(/^Select all4$/);
    expect(screen.getByRole("checkbox", { name: /Tech/ }).closest("label")).toHaveTextContent(/^Tech2$/);
    expect(screen.getByRole("checkbox", { name: /Energy/ }).closest("label")).toHaveTextContent(/^Energy1$/);
  });

  it("Select all ticks all; unticking one leaves the rest ticked", async () => {
    const seen: WatchlistChoice[] = [];
    render(<Harness start={{ all: false, ids: [] }} seen={seen} />);
    await userEvent.click(screen.getByRole("button"));
    await userEvent.click(screen.getByRole("checkbox", { name: /Select all/ }));
    expect(seen.at(-1)).toEqual({ all: true, ids: [] });
    expect(screen.getByRole("checkbox", { name: /Banks/ })).toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: /Banks/ }));
    expect(seen.at(-1)).toEqual({ all: false, ids: [1, 3] });
    expect(screen.getByRole("checkbox", { name: /Select all/ })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Tech/ })).toBeChecked();
  });

  it("closes on Escape and on an outside click", async () => {
    render(<div><span>outside</span><Harness start={{ all: true, ids: [] }} seen={[]} /></div>);
    await userEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("group")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button"));
    await userEvent.click(screen.getByText("outside"));
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
  });
});
