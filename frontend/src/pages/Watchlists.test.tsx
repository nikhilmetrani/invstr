import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Watchlists from "./Watchlists";
import { MemoryRouter } from "react-router-dom";

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

const sym = (id: number, ticker: string) => ({ id, ticker, currency: "CAD", exchange: "TSX", con_id: null, name: ticker });
const lists = [
  { id: 1, name: "Core", items: [sym(1, "CNQ"), sym(2, "NVDA")] },
  { id: 2, name: "Spare", items: [] },
];
const stocks = {
  id: 1, name: "Core", used_by: ["Main", "RRSP"],
  stocks: [
    { symbol_id: 1, ticker: "CNQ", exchange: "TSE", currency: "CAD", price: "64.74", change_pct: 0.8, buy_signals: 2, held_in: ["Main"] },
    { symbol_id: 2, ticker: "NVDA", exchange: "NASDAQ", currency: "USD", price: "149.3", change_pct: -3.9, buy_signals: 1, held_in: [] },
    { symbol_id: 3, ticker: "NEW", exchange: "", currency: "CAD", price: null, change_pct: null, buy_signals: 0, held_in: [] },
  ],
};

function mockFetch(importBody: unknown = { added: 1, skipped: [{ row: 3, reason: "unsupported currency 'EUR'" }] }) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url.startsWith("/api/symbols/search")) {
      return url.includes("AMD") ? ok([{ ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1 }])
        : ok({ detail: "IBKR gateway not connected" }, 503);
    }
    if (url === "/api/watchlists/1/import" && init?.method === "POST") return ok(importBody);
    if (url === "/api/watchlists/1/items" && init?.method === "POST") return ok(lists[0], 201);
    if (url === "/api/watchlists/1/items/2" && init?.method === "DELETE") return ok(lists[0]);
    if (url === "/api/watchlists/1" && init?.method === "DELETE") return new Response(null, { status: 204 });
    if (url === "/api/watchlists/1/stocks") return ok(stocks);
    if (url === "/api/watchlists/2/stocks") return ok({ id: 2, name: "Spare", used_by: [], stocks: [] });
    if (url === "/api/watchlists") return ok(lists);
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderWl() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderR(<QueryClientProvider client={qc}><Watchlists /></QueryClientProvider>);
}

describe("Watchlists", () => {
  it("lists the watchlists with their stock counts and the corrected subtitle", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    expect(screen.queryByRole("heading", { name: "Lists" })).not.toBeInTheDocument();
    const pane = within(document.querySelector(".wl-lists") as HTMLElement);
    expect(pane.getByText("2 stocks")).toBeInTheDocument();
    expect(pane.getByText("0 stocks")).toBeInTheDocument();
    expect(screen.getByText("Accounts choose which lists their strategies may buy from.")).toBeInTheDocument();
  });

  it("shows the chosen list's stocks with price, move, signals and held", async () => {
    mockFetch();
    renderWl();
    const table = await screen.findByRole("table");
    for (const h of ["Stock", "Price", "Today", "Signals", "Held"]) {
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    }
    const cnq = within(table).getByText("CNQ").closest("tr")!;
    expect(within(cnq).getByText("$64.74")).toBeInTheDocument();
    expect(within(cnq).getByText("+0.8%")).toBeInTheDocument();
    expect(within(cnq).getByText("Buy · 2")).toBeInTheDocument();
    expect(within(cnq).getByText("Held")).toBeInTheDocument();
    const nvda = within(table).getByText("NVDA").closest("tr")!;
    expect(within(nvda).getByText("US$149.30")).toBeInTheDocument();
    expect(within(nvda).getByText("-3.9%")).toBeInTheDocument();
    expect(within(nvda).getByText("Buy")).toBeInTheDocument();
    expect(within(nvda).queryByText("Held")).not.toBeInTheDocument();
    expect(screen.getByText("3 stocks · Used by Main and RRSP.")).toBeInTheDocument();
    expect(screen.queryByText(/Main · /)).not.toBeInTheDocument();
  });

  it("removes a stock with its own button", async () => {
    const fn = mockFetch();
    renderWl();
    await userEvent.click(await screen.findByRole("button", { name: "Remove NVDA" }));
    expect(fn.mock.calls.some(([u, i]) => u === "/api/watchlists/1/items/2" && (i as RequestInit).method === "DELETE")).toBe(true);
  });

  it("adds a stock from the combobox: results float, add clears, refocuses and closes", async () => {
    const fn = mockFetch();
    renderWl();
    await screen.findByRole("table");
    const box = screen.getByRole("combobox", { name: "Add a stock" });
    expect(box).toHaveAttribute("aria-expanded", "false");
    await userEvent.type(box, "AMD");
    const opt = await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 });
    expect(box).toHaveAttribute("aria-expanded", "true");
    expect(box).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
    expect(opt.closest(".ss-pop")).not.toBeNull();
    expect(opt.closest(".tbl-wrap")).toBeNull();
    await userEvent.click(within(opt).getByRole("button", { name: "Add AMD" }));
    const call = fn.mock.calls.find(([u, i]) => u === "/api/watchlists/1/items" && (i as RequestInit).method === "POST")!;
    expect(String((call[1] as RequestInit).body)).toContain("AMD");
    await vi.waitFor(() => expect(box).toHaveValue(""));
    expect(box).toHaveFocus();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("Enter searches at once and Enter on the active option adds it", async () => {
    const fn = mockFetch();
    renderWl();
    await screen.findByRole("table");
    const box = screen.getByRole("combobox", { name: "Add a stock" });
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("option", { name: /AMD/ });
    await userEvent.keyboard("{ArrowDown}{Enter}");
    await vi.waitFor(() => expect(fn.mock.calls.some(([u, i]) => u === "/api/watchlists/1/items" && (i as RequestInit).method === "POST")).toBe(true));
  });

  it("links each stock's ticker to its page", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    expect(screen.getByRole("link", { name: "CNQ" })).toHaveAttribute("href", "/stocks/CNQ.TO");
  });

  it("View stores the stock without adding it to the list", async () => {
    const fn = mockFetch();
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "AMD");
    await userEvent.click(within(await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 })).getByRole("button", { name: "View AMD" }));
    await vi.waitFor(() => expect(fn.mock.calls.some(([u, i]) => u === "/api/symbols" && (i as RequestInit).method === "POST")).toBe(true));
    expect(fn.mock.calls.some(([u, i]) => u === "/api/watchlists/1/items" && (i as RequestInit).method === "POST")).toBe(false);
    expect(document.querySelector("button a")).toBeNull();
  });

  it("closes the results on Escape, on an outside click and when the input is cleared", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    const box = screen.getByRole("combobox", { name: "Add a stock" });
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.type(box, "{Enter}");
    await screen.findByRole("listbox");
    await userEvent.click(document.body);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.type(box, "{Enter}");
    await screen.findByRole("listbox");
    await userEvent.clear(box);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("marks stocks already in the list as Added", async () => {
    const fn = mockFetch();
    const inner = fn.getMockImplementation()!;
    fn.mockImplementation(async (url: string, init?: RequestInit) => url.startsWith("/api/symbols/search")
      ? new Response(JSON.stringify([{ ticker: "CNQ", currency: "CAD", exchange: "TSE", con_id: 1 }]), { status: 200 })
      : inner(url, init));
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "CNQ{Enter}");
    const opt = await screen.findByRole("option", { name: /CNQ/ });
    expect(opt).toHaveAttribute("aria-disabled", "true");
    expect(opt).toHaveTextContent("Added");
  });

  it("shows the 503 message inside the popover; Escape closes it", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "XYZ{Enter}");
    const msg = await screen.findByText("IBKR not connected, search unavailable");
    expect(msg.closest(".ss-pop")).not.toBeNull();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText("IBKR not connected, search unavailable")).not.toBeInTheDocument();
  });

  it("shows No matches for an empty result", async () => {
    const fn = mockFetch();
    const inner = fn.getMockImplementation()!;
    fn.mockImplementation(async (url: string, init?: RequestInit) => url.startsWith("/api/symbols/search")
      ? new Response("[]", { status: 200 }) : inner(url, init));
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "QQQQ{Enter}");
    expect(await screen.findByText('No matches for "QQQQ"')).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("does not search twice when Enter already searched the same text", async () => {
    const fn = mockFetch();
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "AMD{Enter}");
    await screen.findByRole("option", { name: /AMD/ });
    await new Promise((r) => setTimeout(r, 450));
    expect(fn.mock.calls.filter(([u]) => String(u).startsWith("/api/symbols/search"))).toHaveLength(1);
  });

  it("marks Added on a ticker+currency match even on another exchange", async () => {
    const fn = mockFetch();
    const inner = fn.getMockImplementation()!;
    fn.mockImplementation(async (url: string, init?: RequestInit) => url.startsWith("/api/symbols/search")
      ? new Response(JSON.stringify([{ ticker: "CNQ", currency: "CAD", exchange: "VENTURE", con_id: 9 }]), { status: 200 })
      : inner(url, init));
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "CNQ{Enter}");
    expect(await screen.findByRole("option", { name: /CNQ/ })).toHaveAttribute("aria-disabled", "true");
  });

  it("clears a pending delete confirm when another list is picked", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "More for Core" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    expect(screen.getByRole("button", { name: "Delete Core" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Spare" }));
    expect(screen.queryByRole("button", { name: "Delete Core" })).not.toBeInTheDocument();
  });

  it("puts the list menu on each list row, not in the toolbar", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    const lists = within(document.querySelector(".wl-lists") as HTMLElement);
    expect(lists.getByRole("button", { name: "More for Core" })).toBeInTheDocument();
    expect(lists.getByRole("button", { name: "More for Spare" })).toBeInTheDocument();
    expect(document.querySelector(".wl-toolbar")!.querySelector("[aria-haspopup]")).toBeNull();
    await userEvent.click(lists.getByRole("button", { name: "More for Spare" }));
    expect(screen.getByRole("menuitem", { name: "Import CSV" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Delete…" })).toBeInTheDocument();
  });

  it("New watchlist opens a panel at the top, not a form under the list", async () => {
    mockFetch();
    renderWl();
    await userEvent.click(await screen.findByRole("button", { name: "New watchlist" }));
    expect(screen.getByRole("dialog", { name: "New watchlist" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("shows the unavailable message when search returns 503", async () => {
    mockFetch();
    renderWl();
    await screen.findByRole("table");
    await userEvent.type(screen.getByRole("combobox", { name: "Add a stock" }), "XYZ{Enter}");
    expect(await screen.findByText("IBKR not connected, search unavailable")).toBeInTheDocument();
  });

  it("imports a CSV from the menu and shows skipped rows with reasons", async () => {
    const fn = mockFetch();
    renderWl();
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "More for Core" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Import CSV" }));
    await userEvent.click(screen.getByLabelText("CSV text"));
    await userEvent.paste("ticker,currency\nAMD,USD\nXX,EUR\n");
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText(/Row 3: unsupported currency 'EUR'/)).toBeInTheDocument();
    expect(screen.getByText(/Added 1/)).toBeInTheDocument();
    const call = fn.mock.calls.find(([u]) => u === "/api/watchlists/1/import")!;
    expect((call[1] as RequestInit).body).toContain("AMD,USD");
  });

  it("deletes after an inline confirmation, without confirm()", async () => {
    const fn = mockFetch();
    const confirmSpy = vi.spyOn(window, "confirm");
    renderWl();
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "More for Core" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    expect(fn.mock.calls.some(([, i]) => (i as RequestInit | undefined)?.method === "DELETE")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Delete Core" }));
    expect(fn.mock.calls.some(([u, i]) => u === "/api/watchlists/1" && (i as RequestInit).method === "DELETE")).toBe(true);
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it("drops a deleted list from the lists at once, before the refetch answers", async () => {
    const fn = mockFetch();
    const inner = fn.getMockImplementation()!;
    let deleted = false;
    fn.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === "/api/watchlists/1" && init?.method === "DELETE") deleted = true;
      if (deleted && url === "/api/watchlists") return new Promise<Response>(() => {});
      return inner(url, init);
    });
    renderWl();
    await screen.findByRole("table");
    const pane = () => within(document.querySelector(".wl-lists") as HTMLElement);
    expect(pane().getByText("Core")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More for Core" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Core" }));
    await vi.waitFor(() => expect(pane().queryByText("Core")).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Delete Core" })).not.toBeInTheDocument();
  });
});
