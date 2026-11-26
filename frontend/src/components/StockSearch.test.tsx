import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import StockSearch from "./StockSearch";
import ledgerCss from "../ledger.css?raw";
import type { SymbolRef } from "../api";

const amd: SymbolRef = { ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1 };

function mockSearch(result: unknown = [amd], status = 200) {
  const fn = vi.fn(async (url: string) => {
    if (url.startsWith("/api/symbols/search")) return new Response(JSON.stringify(status === 200 ? result : { detail: "down" }), { status });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}
const searches = (fn: ReturnType<typeof mockSearch>) => fn.mock.calls.filter(([u]) => String(u).startsWith("/api/symbols/search"));

function setup(props: Partial<Parameters<typeof StockSearch>[0]> = {}) {
  const onPick = vi.fn<(r: SymbolRef) => void | Promise<unknown>>();
  render(<div><StockSearch label="Find" actionLabel="Use" onPick={onPick} {...props} /><button type="button">outside</button></div>);
  return { onPick, box: screen.getByRole("combobox", { name: "Find" }) };
}

describe("StockSearch", () => {
  it("searches as you type; results float in a popover with the action label", async () => {
    mockSearch();
    const { box } = setup();
    expect(box).toHaveAttribute("aria-expanded", "false");
    await userEvent.type(box, "AMD");
    const opt = await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 });
    expect(box).toHaveAttribute("aria-expanded", "true");
    expect(box).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
    expect(opt.closest(".ss-pop")).not.toBeNull();
    expect(opt).toHaveTextContent("Use");
  });

  it("picking calls onPick, clears, refocuses and closes", async () => {
    mockSearch();
    const { box, onPick } = setup();
    await userEvent.type(box, "AMD{Enter}");
    await userEvent.click(await screen.findByRole("option", { name: /AMD/ }));
    expect(onPick).toHaveBeenCalledWith(amd);
    await vi.waitFor(() => expect(box).toHaveValue(""));
    expect(box).toHaveFocus();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("clearOnPick false keeps the text", async () => {
    mockSearch();
    const { box } = setup({ clearOnPick: false });
    await userEvent.type(box, "AMD{Enter}");
    await userEvent.click(await screen.findByRole("option", { name: /AMD/ }));
    await new Promise((r) => setTimeout(r, 20));
    expect(box).toHaveValue("AMD");
  });

  it("Enter searches at once; arrow keys and Enter pick the active option", async () => {
    const fn = mockSearch();
    const { box, onPick } = setup();
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("option", { name: /AMD/ });
    expect(searches(fn)).toHaveLength(1);
    await userEvent.keyboard("{ArrowDown}");
    expect(box).toHaveAttribute("aria-activedescendant", screen.getByRole("option").id);
    await userEvent.keyboard("{Enter}");
    expect(onPick).toHaveBeenCalledWith(amd);
  });

  it("does not search twice when Enter already searched the same text", async () => {
    const fn = mockSearch();
    const { box } = setup();
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("option", { name: /AMD/ });
    await new Promise((r) => setTimeout(r, 450));
    expect(searches(fn)).toHaveLength(1);
  });

  it("closes on Escape, an outside click and when cleared", async () => {
    mockSearch();
    const { box } = setup();
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.type(box, "{Enter}");
    await screen.findByRole("listbox");
    await userEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await userEvent.type(box, "{Enter}");
    await screen.findByRole("listbox");
    await userEvent.clear(box);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("shows No matches and the 503 message in the popover", async () => {
    mockSearch([]);
    const a = setup();
    await userEvent.type(a.box, "QQQQ{Enter}");
    expect(await screen.findByText('No matches for "QQQQ"')).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("shows the 503 message", async () => {
    mockSearch(null, 503);
    const { box } = setup();
    await userEvent.type(box, "XYZ{Enter}");
    const msg = await screen.findByText("IBKR not connected, search unavailable");
    expect(msg.closest(".ss-pop")).not.toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText("IBKR not connected, search unavailable")).not.toBeInTheDocument();
  });

  it("a picked result shows the picked label and cannot be picked", async () => {
    mockSearch();
    const { box, onPick } = setup({ picked: (r) => r.ticker === "AMD", pickedLabel: "Added", actionLabel: "Add" });
    await userEvent.type(box, "AMD{Enter}");
    const opt = await screen.findByRole("option", { name: /AMD/ });
    expect(opt).toHaveAttribute("aria-disabled", "true");
    expect(opt).toHaveTextContent("Added");
    await userEvent.click(opt);
    expect(onPick).not.toHaveBeenCalled();
  });

  it("is busy while onPick runs, then shows its error in the popover", async () => {
    mockSearch([amd, { ...amd, ticker: "AMDL" }]);
    let fail!: (e: Error) => void;
    const onPick = vi.fn(() => new Promise<void>((_, rej) => { fail = rej; }));
    const { box } = setup({ onPick });
    await userEvent.type(box, "AMD{Enter}");
    const opts = await screen.findAllByRole("option");
    await userEvent.click(opts[0]);
    expect(screen.getAllByRole("option")[1]).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(screen.getAllByRole("option")[1]);
    expect(onPick).toHaveBeenCalledTimes(1);
    fail(new Error("Could not add"));
    expect(await screen.findByText("Could not add")).toBeInTheDocument();
    expect(box).toHaveValue("AMD");
    expect(screen.getAllByRole("option")[1]).not.toHaveAttribute("aria-disabled");
  });

  it("a stale response is ignored", async () => {
    let release!: () => void;
    const fn = vi.fn(async (url: string) => {
      if (url.includes("slow")) await new Promise<void>((r) => { release = r; });
      return new Response(JSON.stringify(url.includes("slow") ? [{ ...amd, ticker: "SLOW" }] : [amd]), { status: 200 });
    });
    vi.stubGlobal("fetch", fn);
    const { box } = setup();
    await userEvent.type(box, "slow{Enter}");
    await userEvent.clear(box);
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("option", { name: /AMD/ });
    release();
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("option", { name: /SLOW/ })).not.toBeInTheDocument();
  });

  it("renders the popover in a portal on document.body, fixed under the input", async () => {
    mockSearch();
    const { box } = setup();
    await userEvent.type(box, "AMD{Enter}");
    const opt = await screen.findByRole("option", { name: /AMD/ });
    const pop = opt.closest(".ss-pop") as HTMLElement;
    expect(pop.parentElement).toBe(document.body);
    expect(box.closest(".stock-search")!.contains(pop)).toBe(false);
    expect(pop.style.left).not.toBe("");
    expect(box).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
  });

  it("a click inside the portaled popover is not outside; one elsewhere closes it", async () => {
    mockSearch([amd, { ...amd, ticker: "AMDL" }]);
    const { box, onPick } = setup({ clearOnPick: false });
    await userEvent.type(box, "AMD{Enter}");
    await userEvent.click((await screen.findAllByRole("option"))[1]);
    expect(onPick).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("repositions on scroll and removes its listeners on close and unmount", async () => {
    mockSearch();
    const add = vi.spyOn(window, "addEventListener");
    const remove = vi.spyOn(window, "removeEventListener");
    const { box } = setup();
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("listbox");
    expect(add.mock.calls.some(([t, , c]) => t === "scroll" && c === true)).toBe(true);
    await userEvent.keyboard("{Escape}");
    expect(remove.mock.calls.some(([t, , c]) => t === "scroll" && c === true)).toBe(true);
    await userEvent.type(box, "{Enter}");
    await screen.findByRole("listbox");
    remove.mockClear();
    cleanup();
    expect(remove.mock.calls.some(([t, , c]) => t === "scroll" && c === true)).toBe(true);
    expect(document.querySelector(".ss-pop")).toBeNull();
    add.mockRestore(); remove.mockRestore();
  });

  it("the input rule beats .fld and drawer rules: full width, left-aligned", () => {
    const rule = /\.stock-search input\.ss-input\.ss-input\[role="combobox"\] \{([^}]*)\}/.exec(ledgerCss)![1];
    expect(rule).toMatch(/width: 100%/);
    expect(rule).toMatch(/max-width: none/);
    expect(rule).toMatch(/text-align: left/);
  });

  it("with a secondary action: Enter keeps the primary, Cmd/Ctrl+Enter and the name view, with a hint", async () => {
    mockSearch();
    const secondary = vi.fn();
    const { box, onPick } = setup({ secondary: { label: "View", onPick: secondary }, actionLabel: "Add" });
    await userEvent.type(box, "AMD{Enter}");
    const opt = await screen.findByRole("option", { name: /AMD/ });
    expect(within(opt).getByRole("button", { name: "View AMD" })).toBeInTheDocument();
    expect(screen.getByText("Enter to add · ⌘/Ctrl+Enter to view")).toBeInTheDocument();
    await userEvent.keyboard("{ArrowDown}{Control>}{Enter}{/Control}");
    expect(secondary).toHaveBeenCalledTimes(1);
    expect(onPick).not.toHaveBeenCalled();
    await userEvent.type(box, "AMD{Enter}");
    await screen.findByRole("option", { name: /AMD/ });
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(onPick).toHaveBeenCalledWith(amd);
    await userEvent.type(box, "AMD{Enter}");
    await userEvent.click(within(await screen.findByRole("option", { name: /AMD/ })).getByText("AMD"));
    expect(secondary).toHaveBeenCalledTimes(2);
  });

  it("an already added option ignores row clicks", async () => {
    mockSearch();
    const secondary = vi.fn();
    const { box } = setup({ secondary: { label: "View", onPick: secondary }, picked: () => true });
    await userEvent.type(box, "AMD{Enter}");
    await userEvent.click(within(await screen.findByRole("option", { name: /AMD/ })).getByText("AMD"));
    expect(secondary).not.toHaveBeenCalled();
  });
});
