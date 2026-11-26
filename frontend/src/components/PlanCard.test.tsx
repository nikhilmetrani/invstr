import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import PlanCard from "./PlanCard";
import type { HoldingPlan, PlanAttention } from "../api";
import { MemoryRouter } from "react-router-dom";

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

const plan: HoldingPlan = {
  id: 3, account_id: 1, symbol_id: 7, ticker: "AMD", name: "AMD", currency: "CAD",
  max_value_cad: "1000", max_loss_cad: null, exit_price: "8.00", created_at: "2026-11-01T00:00:00",
  shares: "30.0000", avg_cost: "10.0000", value_cad: "900.00", room_cad: "100.00", loss_cad: "0", suggested_exit: null,
  exits: [], steps: [], reviews: [], events: [], attention: [],
};
const items: PlanAttention[] = [
  { kind: "EXIT", plan_id: 3, symbol_id: 7, ticker: "AMD", exit_id: 5, text: "CEO leaves", hit_on: "2026-11-20" },
  { kind: "STEP", plan_id: 3, symbol_id: 7, ticker: "AMD", step_id: 8, position: 0, amount_kind: "SHARES", amount: "20.0000", ready_on: "2026-11-20" },
  { kind: "STEP", plan_id: 3, symbol_id: 7, ticker: "AMD", step_id: 9, position: 1, amount_kind: "CAD", amount: "50.00", ready_on: "2026-11-20" },
  { kind: "REVIEW", plan_id: 3, symbol_id: 7, ticker: "AMD", review_id: 2, on: "2026-11-15", note: "Q3 check" },
];

function setup(list: PlanAttention[] = items) {
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url.endsWith("/plans")) return ok([plan]);
    if (url.endsWith("/orders/preview")) return ok({ price_basis: "10.0000", currency: "CAD" });
    return ok(plan);
  }));
  const onBuy = vi.fn(); const onSell = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = renderR(
    <QueryClientProvider client={qc}>
      <PlanCard accountId={1} items={list} usdCad="1.37" onBuy={onBuy} onSell={onSell} />
    </QueryClientProvider>,
  );
  return { calls, onBuy, onSell, view };
}

describe("PlanCard", () => {
  it("renders nothing without items", () => {
    const { view } = setup([]);
    expect(view.container).toBeEmptyDOMElement();
  });

  it("links the ticker of each item to the stock page", async () => {
    setup();
    const links = await screen.findAllByRole("link", { name: "AMD" });
    expect(links).toHaveLength(4);
    for (const l of links) expect(l).toHaveAttribute("href", "/stocks/7");
  });

  it("Exit now opens a sell for the stock", async () => {
    const { onSell } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Exit now AMD" }));
    expect(onSell).toHaveBeenCalledWith(7);
  });

  it("Buy opens the ticket with the shares cut to the cap room and the plan's exit price as stop", async () => {
    const { onBuy } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Buy AMD step 1" }));
    await waitFor(() => expect(onBuy).toHaveBeenCalled());
    // room C$100 at 10.00 = 10 shares (the step asked for 20)
    expect(onBuy).toHaveBeenCalledWith({ symbolId: 7, ticker: "AMD", currency: "CAD", shares: "10", stop: "8.00", stepId: 8 });
  });

  it("converts a CAD step at the last close, rounded down", async () => {
    const { onBuy } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Buy AMD step 2" }));
    await waitFor(() => expect(onBuy).toHaveBeenCalled());
    expect(onBuy.mock.calls[0][0]).toMatchObject({ shares: "5", stepId: 9 });
  });

  it("Skip calls the skip endpoint", async () => {
    const { calls } = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Skip AMD step 1" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/plans/3/steps/8/skip") && c.method === "POST")).toBe(true));
  });

  it("Close review sends the outcome", async () => {
    const { calls } = setup();
    await userEvent.type(await screen.findByLabelText("Outcome for AMD review"), "Thesis intact");
    await userEvent.click(screen.getByRole("button", { name: "Close review AMD" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/plans/3/reviews/2/close"))).toBe(true));
    expect(calls.find((c) => c.url.endsWith("/reviews/2/close"))!.body).toEqual({ outcome: "Thesis intact" });
  });
});
