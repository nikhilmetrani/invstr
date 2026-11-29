import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Drawer from "./Drawer";
import DayStrategyForm from "./DayStrategyForm";
import { pick } from "../testing/pick";

function setup() {
  const posts: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    posts.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    return new Response(JSON.stringify({ id: 9 }), { status: 201 });
  }));
  const onDone = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Drawer title="New strategy" onClose={() => {}}><DayStrategyForm row={null} onDone={onDone} /></Drawer>
    </QueryClientProvider>,
  );
  return { posts, onDone, dlg: screen.getByRole("dialog", { name: "New strategy" }) };
}

describe("DayStrategyForm", () => {
  it("day form offers or_high for a short stop", async () => {
    const { posts, dlg } = setup();
    await userEvent.type(within(dlg).getByLabelText("Name"), "Fade");
    await userEvent.click(within(dlg).getByRole("button", { name: "Short" }));
    expect(within(dlg).getByRole("heading", { name: "Stop (above)" })).toBeInTheDocument();
    expect(within(dlg).getByRole("heading", { name: "Target (below)" })).toBeInTheDocument();
    expect(within(dlg).getByRole("group", { name: "Short when all of" })).toBeInTheDocument();
    await pick(within(dlg).getByLabelText("Stop type"), "LEVEL");
    await userEvent.click(within(dlg).getByLabelText("Stop level"));
    const stops = within(screen.getByRole("listbox", { name: "Stop level" })).getAllByRole("option").map((o) => o.dataset.value);
    expect(stops).toEqual(["or_high", "vwap", "day_high"]);
    await userEvent.keyboard("{Escape}");
    await pick(within(dlg).getByLabelText("Stop level"), "or_high");
    await pick(within(dlg).getByLabelText("Target type"), "LEVEL");
    await userEvent.click(within(dlg).getByLabelText("Target level"));
    const targets = within(screen.getByRole("listbox", { name: "Target level" })).getAllByRole("option").map((o) => o.dataset.value);
    expect(targets).toEqual(["vwap", "day_low", "or_low"]);
    await userEvent.keyboard("{Escape}");
    await pick(within(dlg).getByLabelText("Target level"), "day_low");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body.definition).toMatchObject({
      direction: "SHORT", stop: { kind: "LEVEL", level: "or_high" }, target: { kind: "LEVEL", level: "day_low" },
    });
  });

  it("direction locked with rules (day)", async () => {
    vi.stubGlobal("fetch", vi.fn());
    const row: any = { id: 3, name: "Fade", locked: true, definition: {
      markets: ["US"], bar_minutes: 1, entry_from: "09:35", entry_until: "11:30", buy_all: [], sell_any: [],
      stop: { kind: "PCT", pct: 1 }, target: { kind: "NONE" }, direction: "SHORT" } };
    render(<QueryClientProvider client={new QueryClient()}><DayStrategyForm row={row} onDone={() => {}} /></QueryClientProvider>);
    const short = screen.getByRole("button", { name: "Short" });
    expect(short).toHaveAttribute("aria-pressed", "true");
    expect(short).toBeDisabled();
    expect(screen.getByRole("button", { name: "Long" })).toBeDisabled();
  });

  it("rejects an entry window that ends before it starts, or opens before 09:30", async () => {
    const { posts, dlg } = setup();
    await userEvent.type(within(dlg).getByLabelText("Name"), "X");
    await userEvent.clear(within(dlg).getByLabelText("Entry until"));
    await userEvent.type(within(dlg).getByLabelText("Entry until"), "09:30");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    expect(await within(dlg).findByText(/must end after it starts/)).toBeInTheDocument();
    await userEvent.clear(within(dlg).getByLabelText("Entry from"));
    await userEvent.type(within(dlg).getByLabelText("Entry from"), "09:00");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    expect(await within(dlg).findByText(/09:30 at the earliest/)).toBeInTheDocument();
    expect(posts).toHaveLength(0);
  });

  it("needs a level for a level stop", async () => {
    const { posts, dlg } = setup();
    await userEvent.type(within(dlg).getByLabelText("Name"), "X");
    await pick(within(dlg).getByLabelText("Stop type"), "LEVEL");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    expect(await within(dlg).findByText(/Choose the level for the stop/)).toBeInTheDocument();
    expect(posts).toHaveLength(0);
    await pick(within(dlg).getByLabelText("Stop level"), "or_low");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body.definition.stop).toEqual({ kind: "LEVEL", level: "or_low", buffer_pct: 0 });
  });

  it("builds a rising rule with a scaled operand and posts a DAY strategy", async () => {
    const { posts, dlg } = setup();
    await userEvent.type(within(dlg).getByLabelText("Name"), "Trend");
    await pick(within(dlg).getByLabelText("Buy 1 operator"), "rising");
    await pick(within(dlg).getByLabelText("Buy 1 left"), "ema");
    await pick(within(dlg).getByLabelText("Target type"), "R");
    expect(within(dlg).queryByLabelText("Buy 1 right")).not.toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("button", { name: "Add buy rule" }));
    await userEvent.clear(within(dlg).getByLabelText("Buy 2 right scale"));
    await userEvent.type(within(dlg).getByLabelText("Buy 2 right scale"), "1.002");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(posts).toHaveLength(1));
    const p = posts[0];
    expect(p.url).toBe("/api/strategies");
    expect(p.body.kind).toBe("DAY");
    expect(p.body.definition.buy_all[0]).toEqual({
      left: { kind: "indicator", indicator: "ema", params: { period: 20 }, scale: 1, bars_ago: 0 }, op: "rising", bars: 3,
    });
    expect(p.body.definition.buy_all[1].right).toMatchObject({ indicator: "vwap", scale: 1.002 });
    expect(p.body.definition).toMatchObject({ markets: ["US", "CA"], bar_minutes: 1, entry_from: "09:35", target: { kind: "R", r: 2 } });
  });
});
