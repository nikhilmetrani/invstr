import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import PlanEditor from "./PlanEditor";
import type { HoldingPlan, PositionView } from "../api";

const plan = (over: Partial<HoldingPlan> = {}): HoldingPlan => ({
  id: 3, account_id: 1, symbol_id: 9, ticker: "AAPL", name: "Apple", currency: "USD",
  max_value_cad: null, max_loss_cad: null, exit_price: null, created_at: "2026-11-01T00:00:00",
  shares: "30.0000", avg_cost: "190.0000", value_cad: "7900.00", room_cad: null, loss_cad: "120.00", suggested_exit: null,
  exits: [], steps: [], reviews: [], events: [{ id: 1, date: "2026-11-01", kind: "CREATED", text: "" }], attention: [],
  ...over,
});

function setup(plans: HoldingPlan[], saved?: HoldingPlan) {
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url.endsWith("/plans") && !init?.method) return ok(plans);
    if (init?.method === "PUT") return ok(saved ?? plans[0]);
    if (init?.method === "POST" && url.endsWith("/plans")) return ok(plans[0]);
    return ok(plans[0]);
  }));
  const onClose = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PlanEditor accountId={1} symbolId={9} ticker="AAPL" onClose={onClose} />
    </QueryClientProvider>,
  );
  return { calls, onClose };
}

describe("PlanEditor", () => {
  it("saves a full body: cap, exit price, thesis exit, a RULES step and a review", async () => {
    const { calls } = setup([plan()]);
    await userEvent.type(await screen.findByLabelText("Max value (CAD)"), "5000");
    await userEvent.type(screen.getByLabelText("Max loss (CAD)"), "800");
    await userEvent.type(screen.getByLabelText("Hard exit price"), "80");
    await userEvent.click(screen.getByRole("button", { name: "Add thesis exit" }));
    await userEvent.type(screen.getByLabelText("Thesis exit 1"), "CEO leaves");
    await userEvent.click(screen.getByRole("button", { name: "Add step" }));
    await userEvent.type(screen.getByLabelText("Step 1 amount"), "500");
    await userEvent.selectOptions(screen.getByLabelText("Step 1 amount type"), "CAD");
    await userEvent.selectOptions(screen.getByLabelText("Step 1 trigger"), "RULES");
    await userEvent.click(screen.getByRole("button", { name: "Add review" }));
    await userEvent.type(screen.getByLabelText("Review 1 date"), "2027-01-15");
    await userEvent.type(screen.getByLabelText("Review 1 note"), "Q4 results");
    await userEvent.click(screen.getByRole("button", { name: "Save plan" }));

    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/accounts/1/plans/3");
    expect(put.body).toEqual({
      max_value_cad: "5000", max_loss_cad: "800", exit_price: "80",
      exits: [{ text: "CEO leaves" }],
      steps: [{
        amount_kind: "CAD", amount: "500",
        trigger: { kind: "RULES", conditions: [{
          left: { kind: "indicator", indicator: "rsi", params: { period: 14 } }, op: "below",
          right: { kind: "number", params: {}, value: 30 },
        }] },
      }],
      reviews: [{ on: "2027-01-15", note: "Q4 results" }],
    });
  });

  it("sends ids for kept items and the other trigger kinds", async () => {
    const p = plan({
      exits: [{ id: 5, text: "Fraud", hit_on: null }],
      steps: [{ id: 8, amount_kind: "SHARES", amount: "10.0000", trigger: { kind: "PRICE", op: "below", value: "100" },
        status: "WAITING", ready_on: null, order_id: null }],
    });
    const { calls } = setup([p]);
    await screen.findByLabelText("Step 1 amount");
    await userEvent.click(screen.getByRole("button", { name: "Save plan" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const body = calls.find((c) => c.method === "PUT")!.body;
    expect(body.exits).toEqual([{ id: 5, text: "Fraud" }]);
    expect(body.steps).toEqual([{ id: 8, amount_kind: "SHARES", amount: "10.0000", trigger: { kind: "PRICE", op: "below", value: "100" } }]);
  });

  it("locks the fields of ordered steps and closed reviews", async () => {
    const p = plan({
      steps: [{ id: 8, amount_kind: "SHARES", amount: "10.0000", trigger: { kind: "DATE", on: "2026-12-01" },
        status: "ORDERED", ready_on: "2026-12-01", order_id: 4 }],
      reviews: [{ id: 2, on: "2026-11-10", note: "check", done_on: "2026-11-11", outcome: "fine" }],
    });
    setup([p]);
    expect(await screen.findByLabelText("Step 1 amount")).toBeDisabled();
    expect(screen.getByLabelText("Step 1 amount type")).toBeDisabled();
    expect(screen.getByLabelText("Step 1 trigger")).toBeDisabled();
    expect(screen.getByLabelText("Review 1 note")).toBeDisabled();
    expect(screen.getByLabelText("Review 1 date")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Remove step 1" })).not.toBeInTheDocument();
  });

  it("shows live figures and the history", async () => {
    setup([plan({ max_value_cad: "9000", room_cad: "1100.00", suggested_exit: "164.50" })]);
    const figs = await screen.findByTestId("plan-figures");
    expect(within(figs).getByText(/Room/)).toBeInTheDocument();
    expect(within(figs).getByText("$1,100.00", { exact: false })).toBeInTheDocument();
    expect(within(figs).getByText("164.50", { exact: false })).toBeInTheDocument();
    expect(screen.getByText(/CREATED/)).toBeInTheDocument();
  });

  it("ticks a thesis exit", async () => {
    const p = plan({ exits: [{ id: 5, text: "Fraud", hit_on: null }] });
    const { calls } = setup([p], p);
    await userEvent.click(await screen.findByRole("button", { name: "Mark thesis exit 1 hit" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/exits/5/hit") && c.body?.hit === true)).toBe(true));
  });

  it("deletes the plan after a second click", async () => {
    const { calls, onClose } = setup([plan()]);
    await userEvent.click(await screen.findByRole("button", { name: "Delete plan" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Yes, delete the plan" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/plans/3"))).toBe(true));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("creates the plan on first save when none exists", async () => {
    const created = plan();
    const calls: { url: string; method?: string; body?: any }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
      if (url.endsWith("/plans") && !init?.method) return ok([]);
      return ok(created);
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><PlanEditor accountId={1} symbolId={9} ticker="AAPL" onClose={() => {}} /></QueryClientProvider>);
    await userEvent.type(await screen.findByLabelText("Hard exit price"), "80");
    await userEvent.click(screen.getByRole("button", { name: "Save plan" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({ symbol_id: 9 });
    expect(calls.find((c) => c.method === "PUT")!.url).toBe("/api/accounts/1/plans/3");
  });

  it("retries a failed first save with a PUT to the created plan, not a second POST", async () => {
    const created = plan();
    const calls: { url: string; method?: string }[] = [];
    let puts = 0;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, method: init?.method });
      const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
      if (url.endsWith("/plans") && !init?.method) return ok([]);
      if (init?.method === "PUT") return ++puts === 1 ? ok({ detail: "bad plan" }, 422) : ok(created);
      return ok(created);
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><PlanEditor accountId={1} symbolId={9} ticker="AAPL" onClose={() => {}} /></QueryClientProvider>);
    await userEvent.type(await screen.findByLabelText("Hard exit price"), "80");
    await userEvent.click(screen.getByRole("button", { name: "Save plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("bad plan");
    await userEvent.click(screen.getByRole("button", { name: "Save plan" }));
    await waitFor(() => expect(puts).toBe(2));
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("shows the holding stops and an Exit now button when a thesis exit is ticked", async () => {
    const p = plan({ exits: [{ id: 5, text: "Fraud", hit_on: "2026-11-20" }] });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([p]), { status: 200 })));
    const onExit = vi.fn();
    const pos = { id: 5, symbol_id: 9, currency: "USD", stop_price: "171.00" } as PositionView;
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><PlanEditor accountId={1} symbolId={9} ticker="AAPL" onClose={() => {}}
      positions={[pos]} onExit={onExit} /></QueryClientProvider>);
    expect(await screen.findByTestId("plan-stops")).toHaveTextContent("171.00");
    await userEvent.click(screen.getByRole("button", { name: "Exit now" }));
    expect(onExit).toHaveBeenCalled();
  });

  it("fills the form from a template and saves it as new items", async () => {
    const body = {
      max_value_cad: "18750.00", max_loss_cad: "3800.00", exit_price: "100.0000",
      exits: [{ text: "Restatement, or the auditor resigns" }],
      steps: [{ amount_kind: "SHARES" as const, amount: "25.0000",
        trigger: { kind: "EVENT" as const, text: "Risk resolved" } }],
      reviews: [{ on: "2027-02-19", note: "Re-test the thesis" }],
    };
    const p = plan({ exits: [{ id: 7, text: "Old exit", hit_on: null }] });
    const calls: { url: string; method?: string; body?: any }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
      if (url.includes("/plans/templates")) return ok([
        { key: "events", name: "Add after the news", description: "Add only once questions are answered.", body }]);
      if (url.endsWith("/plans") && !init?.method) return ok([p]);
      return ok(p);
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}>
      <PlanEditor accountId={1} symbolId={9} ticker="AAPL" onClose={() => {}} /></QueryClientProvider>);
    await userEvent.selectOptions(await screen.findByLabelText("Template"), "events");
    expect(screen.getByText("Add only once questions are answered.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use this template" }));
    expect(screen.getByLabelText("Hard exit price")).toHaveValue(100);
    await userEvent.click(screen.getByRole("button", { name: "Save plan" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!.body;
    expect(put.max_value_cad).toBe("18750.00");
    expect(put.exits).toEqual([{ text: "Restatement, or the auditor resigns" }]);  // old exit 7 replaced
    expect(put.steps).toEqual([{ amount_kind: "SHARES", amount: "25.0000",
      trigger: { kind: "EVENT", text: "Risk resolved" } }]);
    expect(put.reviews).toEqual([{ on: "2027-02-19", note: "Re-test the thesis" }]);
  });

  it("tags a plan change Claude made in the history, with its reason", async () => {
    setup([plan({ events: [
      { id: 2, date: "2026-11-05", kind: "CLAUDE", text: "Raise the exit" },
      { id: 1, date: "2026-11-01", kind: "CREATED", text: "" }] })]);
    const tag = await screen.findByText("by Claude");
    expect(tag).toHaveAttribute("title", "Raise the exit");
    expect(screen.getAllByText("by Claude")).toHaveLength(1);
  });
});
