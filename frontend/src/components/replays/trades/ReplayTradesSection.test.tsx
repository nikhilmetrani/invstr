import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReplayPosition, ReplayRow } from "../../../api";
import ReplayTradesSection from "./ReplayTradesSection";
import { MemoryRouter } from "react-router-dom";
import { pick } from "../../../testing/pick";

/** Tick (or untick) stocks in the Table's Stocks filter, then close it. */
async function tick(...tickers: string[]) {
  await userEvent.click(screen.getByRole("button", { name: "Stocks" }));
  const box = within(screen.getByRole("listbox", { name: "Stocks" }));
  for (const x of tickers) await userEvent.click(box.getByText(x));
  await userEvent.keyboard("{Escape}");
}

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

let n = 0;
const pos = (o: Partial<ReplayPosition>): ReplayPosition => ({
  position_id: ++n, symbol_id: 1, ticker: "AAA", currency: "CAD", open: false,
  bought_at: "2026-05-04T14:00:00Z", bought_date: "2026-05-04", sold_at: "2026-05-10T14:00:00Z", sold_date: "2026-05-10",
  group: "2026-05", held_days: 6, held_minutes: null, shares: "10", buy_price: "10.0000", sell_price: "11.0000",
  cost_cad: "100", result_cad: "10", result_pct: "10", exit: "SIGNAL", ...o,
});
const base = [
  pos({ symbol_id: 1, ticker: "AAA", result_cad: "50" }),
  pos({ symbol_id: 1, ticker: "AAA", result_cad: "-20", exit: "STOP", group: "2026-06", bought_at: "2026-06-02T14:00:00Z", bought_date: "2026-06-02" }),
  pos({ symbol_id: 2, ticker: "BBB", currency: "USD", result_cad: "30", group: "2026-06", bought_at: "2026-06-03T14:00:00Z", bought_date: "2026-06-03" }),
  pos({ symbol_id: 2, ticker: "BBB", currency: "USD", result_cad: "-5", group: "2026-06", bought_at: "2026-06-04T14:00:00Z", bought_date: "2026-06-04" }),
];
const replay = { id: 1, kind: "INVESTING", status: "DONE", start: "2026-05-01", end: "2026-07-01" } as ReplayRow;

function setup(rows: ReplayPosition[], r: ReplayRow = replay) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => { calls.push(url); return new Response(JSON.stringify(rows), { status: 200 }); }));
  renderR(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ReplayTradesSection replay={r} settings={<p>Settings text</p>} />
    </QueryClientProvider>,
  );
  return calls;
}
const openTable = async () => userEvent.click(await screen.findByRole("tab", { name: "All trades" }));

describe("ReplayTradesSection", () => {
  it("Summary is the first tab and shows the figures", async () => {
    setup(base);
    expect(screen.getByRole("heading", { name: "Trades" })).toBeInTheDocument();
    expect(await screen.findByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
    for (const k of ["Closed trades", "Winners", "Losers", "Average hold", "Ended by stop", "Open"]) expect(screen.getByText(k)).toBeInTheDocument();
    expect(screen.getByText("Closed trades").previousSibling).toHaveTextContent("4");
    expect(screen.getByText("Average hold").previousSibling).toHaveTextContent("6 d");
    expect(screen.getByText("Ended by stop").previousSibling).toHaveTextContent("1");
    expect(screen.getByText("Result by stock")).toBeInTheDocument();
    expect(screen.getByText("Best trades")).toBeInTheDocument();
    expect(screen.getByText("Worst trades")).toBeInTheDocument();
    expect(screen.getAllByText("Stop")).not.toHaveLength(0);
  });

  it("links tickers in the Table to the stock page", async () => {
    setup(base);
    await openTable();
    expect(screen.getAllByRole("link", { name: "AAA" })[0]).toHaveAttribute("href", "/stocks/AAA.TO");
    expect(document.querySelector("button a")).toBeNull();
  });

  it("clicking a stock in Summary opens Table filtered to it", async () => {
    setup(base);
    const list = await screen.findByRole("list", { name: "Result by stock" });
    await userEvent.click(within(list).getByRole("button", { name: "BBB" }));
    expect(screen.getByRole("tab", { name: "All trades" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("button", { name: "Stocks" })).toHaveTextContent("Stocks:BBB");
    const t = screen.getByRole("table", { name: "Trades" });
    expect(within(t).getAllByText("BBB")).toHaveLength(2);
    expect(within(t).queryByText("AAA")).not.toBeInTheDocument();
  });

  it("month heading equals the sum of its rows", async () => {
    setup(base);
    await openTable();
    expect(screen.getByText("May 2026")).toBeInTheDocument();
    const june = screen.getByText("June 2026").closest("tr") as HTMLElement;
    expect(june).toHaveTextContent("3 positions");
    expect(june).toHaveTextContent("+$5 CAD");
  });

  it("Winners segment shows only winners", async () => {
    setup(base);
    await openTable();
    await pick("Result", "WIN");
    expect(screen.getByRole("status")).toHaveTextContent("2 of 4 trades");
    const t = screen.getByRole("table", { name: "Trades" });
    expect(within(t).getAllByRole("row")).toHaveLength(1 + 2 + 2); // header, two group rows, two winners
    expect(within(t).queryByText("-$20 CAD")).not.toBeInTheDocument();
  });

  it("sorting by Result hides group rows", async () => {
    setup(base);
    await openTable();
    expect(screen.getByText("May 2026")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Result" }));
    expect(screen.queryByText("May 2026")).not.toBeInTheDocument();
    const rows = within(screen.getByRole("table", { name: "Trades" })).getAllByRole("row");
    expect(rows).toHaveLength(5);
    expect(rows[1]).toHaveTextContent("-$20 CAD");
    await userEvent.click(screen.getByRole("button", { name: /Result/ }));
    expect(within(screen.getByRole("table", { name: "Trades" })).getAllByRole("row")[1]).toHaveTextContent("+$50 CAD");
  });

  it("open position without a price shows a dash", async () => {
    setup([pos({ open: true, sold_at: null, sold_date: null, sell_price: null, result_cad: null, result_pct: null, exit: "OPEN" })]);
    await openTable();
    const row = screen.getByText("still open", { selector: "td span" }).closest("tr") as HTMLElement;
    expect(within(row).getAllByText("—").length).toBeGreaterThanOrEqual(2);
  });

  it("more than 10 stocks shows top 5, bottom 5 and Show all N", async () => {
    const rows = Array.from({ length: 12 }, (_, i) => pos({ symbol_id: i + 1, ticker: `S${String(i + 1).padStart(2, "0")}`, result_cad: String(100 - i * 20) }));
    setup(rows);
    const list = await screen.findByRole("list", { name: "Result by stock" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(10);
    expect(within(list).queryByText("S06")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show all 12" }));
    expect(within(screen.getByRole("list", { name: "Result by stock" })).getAllByRole("listitem")).toHaveLength(12);
  });

  it("empty replay shows the empty text", async () => {
    setup([]);
    expect(await screen.findByText("No trades in this replay.")).toBeInTheDocument();
  });

  it("no positions request while running", async () => {
    const calls = setup(base, { ...replay, status: "RUNNING" });
    await new Promise((r) => setTimeout(r, 20));
    expect(calls).toHaveLength(0);
  });

  it("table bars sit either side of the centre and keep their scale when filtered", async () => {
    setup(base);
    await openTable();
    const bars = () => [...document.querySelectorAll(".tr-table .tr-bar")] as HTMLElement[];
    const win = bars().find((b) => b.style.width === "50%");
    expect(win).toHaveClass("pos");
    const loss = bars().find((b) => b.classList.contains("neg"));
    expect(loss?.style.width).toBe("20%");
    await pick("Result", "LOSS");
    expect(bars().find((b) => b.classList.contains("neg"))?.style.width).toBe("20%");
  });

  it("table shows US$ for USD stocks, an Open tag and a block-level bar axis", async () => {
    setup([...base, pos({ symbol_id: 3, ticker: "OOO", open: true, sold_at: null, sold_date: null, sell_price: null, result_cad: null, result_pct: null, exit: "OPEN" })]);
    await openTable();
    const t = screen.getByRole("table", { name: "Trades" });
    const usd = within(t).getAllByText("BBB")[0].closest("tr") as HTMLElement;
    expect(usd).toHaveTextContent("US$10.00");
    const open = within(t).getByText("OOO").closest("tr") as HTMLElement;
    expect(within(open).getByText("Open")).toHaveClass("tag");
    expect(open.querySelector("td.tr-barcell > .tr-axis")).not.toBeNull();
  });

  it("Timeline shows the active filter, Clear resets it, and an empty match says so", async () => {
    setup(base);
    await openTable();
    await tick("BBB");
    await userEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(screen.getByText(/Filtered: BBB/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByText(/Filtered:/)).not.toBeInTheDocument();
    expect(document.querySelectorAll(".tl-lane")).toHaveLength(2);
    await userEvent.click(screen.getByRole("tab", { name: "All trades" }));
    await pick("Result", "OPEN");
    await userEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(screen.getByText("No trades match.")).toBeInTheDocument();
    expect(screen.getByText(/Filtered: Open/)).toBeInTheDocument();
  });

  it("best trade shows bought and sold dates", async () => {
    setup(base);
    const list = await screen.findByRole("list", { name: "Best trades" });
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent("Mon 4 May → Sun 10 May");
  });

  it("the stock filter takes several stocks; Clear in the list drops them", async () => {
    setup(base);
    await openTable();
    await tick("AAA", "BBB");
    expect(screen.getByRole("button", { name: "Stocks" })).toHaveTextContent("Stocks:2 stocks");
    await userEvent.click(screen.getByRole("button", { name: "Clear Stocks" }));
    expect(screen.getByRole("button", { name: "Stocks" })).toHaveTextContent("Stocks:All");
    await tick("AAA", "BBB");
    const t = screen.getByRole("table", { name: "Trades" });
    expect(within(t).getAllByText("BBB")).toHaveLength(2);
    expect(within(t).getAllByText("AAA").length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(screen.getByText(/Filtered: AAA, BBB/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "All trades" }));
    await tick("BBB");
    expect(within(screen.getByRole("table", { name: "Trades" })).queryByText("BBB")).not.toBeInTheDocument();
  });

  it("stock filter applies to Timeline", async () => {
    setup(base);
    await openTable();
    await tick("BBB");
    await userEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(document.querySelectorAll(".tl-lane")).toHaveLength(1);
    expect(document.querySelectorAll("rect.tl-bar")).toHaveLength(2);
  });

  it("trades table entry exit columns", async () => {
    setup([pos({ ticker: "AMD", direction: "SHORT", buy_price: "142.1800", sell_price: "139.3400" }), pos({ symbol_id: 2, ticker: "BBB", direction: "LONG" })]);
    await openTable();
    const table = screen.getByRole("table", { name: "Trades" });
    const heads = within(table).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(expect.arrayContaining(["Entry", "Exit", "Entry price", "Exit price"]));
    expect(heads).not.toContain("Bought");
    expect(heads).not.toContain("Sold");
    const short = within(table).getByRole("link", { name: "AMD" }).closest("tr") as HTMLElement;
    expect(within(short).getByText("Short")).toBeInTheDocument();
    const long = within(table).getByRole("link", { name: "BBB" }).closest("tr") as HTMLElement;
    expect(within(long).queryByText("Short")).toBeNull();
  });
});

