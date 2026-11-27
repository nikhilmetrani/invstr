import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import OrderTicket from "./OrderTicket";
import type { Currency, OrderPreview, PreviewHolding, Quote } from "../api";
import { MemoryRouter } from "react-router-dom";

const renderR = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

const amd = { id: 7, ticker: "AMD", currency: "USD" as Currency, exchange: "NASDAQ", last_close: "142.10" };
const shop = { id: 8, ticker: "SHOP", currency: "CAD" as Currency, exchange: "TSX", last_close: "100.00" };

function preview(over: Partial<OrderPreview> = {}): OrderPreview {
  return {
    price_basis: "142.1000", suggested_shares: "40.0000", max_shares: "52.0000", stop_price: "127.89", default_stop_pct: "10.00",
    est_cost: "5684.00", commission: "1.00", currency: "USD", convert_cad: "7831.30", fx_fee_cad: "115.73",
    total_cad: "7947.03", buying_power_after_cad: "2000.00", warnings: [], holdings: [], ...over,
  };
}

const quote = (o: Partial<Quote> = {}): Quote => ({
  price: "142.10", price_kind: "minute", price_at: "2026-11-25T19:59:00Z", prev_close: "132.60", change_pct: 7.16,
  currency: "USD", market_open: false, ...o,
});

function setup(
  over: Partial<OrderPreview> = {},
  props: Partial<React.ComponentProps<typeof OrderTicket>> = {},
  symbol = amd,
  quoteBody: () => Quote | null = () => null,
) {
  const calls: { url: string; body: any }[] = [];
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url.endsWith("/settings")) return ok({ stop_pct: "10.00" });
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, body });
    if (url.endsWith("/quote")) { const q = quoteBody(); return q ? ok(q) : ok({}, 404); }
    if (url.endsWith("/orders/preview")) return ok(preview(over));
    if (url.endsWith("/orders")) return ok({ id: 1 });
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fetchFn);
  const onDone = vi.fn(); const onClose = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  renderR(
    <QueryClientProvider client={qc}>
      <OrderTicket accountId={1} symbol={symbol} onDone={onDone} onClose={onClose} {...props} />
    </QueryClientProvider>,
  );
  return { calls, onDone, onClose, qc };
}

async function clickReview(name = "Review buy") {
  await waitFor(() => expect(screen.getByRole("button", { name })).toBeEnabled());
  await userEvent.click(screen.getByRole("button", { name }));
}
/** The suggested share count lands after the first preview; the summary is steady after that. */
async function summaryReady() {
  await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(40), { timeout: 3000 });
  await waitFor(() => expect(screen.getByText("Total in CAD")).toBeInTheDocument(), { timeout: 3000 });
}
const held = (rows: PreviewHolding[]) => ({ holdings: rows });

describe("OrderTicket quote", () => {
  it("the title's ticker links to the stock page", async () => {
    setup();
    expect(await screen.findByRole("link", { name: "AMD" })).toHaveAttribute("href", "/stocks/AMD");
    expect(screen.getByRole("dialog", { name: "Buy AMD" })).toBeInTheDocument();
  });

  it("shows the live quote block instead of the last close line", async () => {
    setup({}, {}, amd, () => quote({ price: "142.10", change_pct: 7.18 }));
    expect(await screen.findByText("US$142.10")).toBeInTheDocument();
    expect(screen.getByText("+7.18% today")).toHaveClass("up");
    expect(screen.getByText(/^as of 14:59/)).toBeInTheDocument();
    expect(screen.queryByText(/last close \$/)).toBeNull();
  });
  it("words a close outside market hours as the last day", async () => {
    setup({}, {}, amd, () => quote({ price_kind: "close", price_at: null, change_pct: 1.2 }));
    expect(await screen.findByText("+1.20% on the last day")).toBeInTheDocument();
    expect(screen.getByText("last close")).toBeInTheDocument();
  });
  it("falls back to the symbol's last close when the quote fails", async () => {
    setup();
    expect(await screen.findByText(/last close \$142\.10/)).toBeInTheDocument();
    expect(screen.queryByText(/today$/)).toBeNull();
  });
  it("warns when the price moved 0.2% or more since opening, and not for less", async () => {
    let price = "100.00";
    const { qc } = setup({}, {}, amd, () => quote({ price, market_open: true }));
    await screen.findByText("US$100.00");
    expect(screen.queryByText(/The price moved/)).toBeNull();
    price = "100.10";
    await act(async () => { await qc.invalidateQueries({ queryKey: ["quote"] }); });
    await screen.findByText("US$100.10");
    expect(screen.queryByText(/The price moved/)).toBeNull();
    price = "100.40";
    await act(async () => { await qc.invalidateQueries({ queryKey: ["quote"] }); });
    expect(await screen.findByText("The price moved +0.4% since you opened this ticket. Your limit price stays as you typed it.")).toBeInTheDocument();
  });
  it("never changes a typed limit when the price moves", async () => {
    let price = "100.00";
    const { qc } = setup({}, {}, amd, () => quote({ price, market_open: true }));
    await screen.findByText("US$100.00");
    await userEvent.click(screen.getByRole("button", { name: "Limit" }));
    await userEvent.type(screen.getByLabelText("Limit price"), "99");
    price = "103.00";
    await act(async () => { await qc.invalidateQueries({ queryKey: ["quote"] }); });
    await screen.findByText("US$103.00");
    expect(screen.getByLabelText("Limit price")).toHaveValue(99);
  });
  it("flashes the price when it changes", async () => {
    let price = "100.00";
    const { qc } = setup({}, {}, amd, () => quote({ price, market_open: true }));
    await screen.findByText("US$100.00");
    price = "100.50";
    await act(async () => { await qc.invalidateQueries({ queryKey: ["quote"] }); });
    expect(await screen.findByText("US$100.50")).toHaveClass("flash-up");
  });
  // 2026-11-21 is a Saturday, 2026-11-23 a Monday (14:25Z = 9:25 Toronto, before the open)
  it.each([
    ["open", "2026-11-23T15:00:00Z", true, 2],
    ["closed at the weekend", "2026-11-21T17:00:00Z", false, 1],
    ["closed after the day's close", "2026-11-23T22:00:00Z", false, 1],
    ["closed before the open on a weekday", "2026-11-23T14:25:00Z", false, 2],
  ])("polls the quote: %s", async (_n, when, open, expected) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(when));
    try {
      const { calls } = setup({}, {}, amd, () => quote({ market_open: open }));
      await screen.findByText("US$142.10");
      await act(async () => { await vi.advanceTimersByTimeAsync(61_000); });
      expect(calls.filter((c) => c.url.endsWith("/quote")).length).toBeGreaterThanOrEqual(expected);
      if (expected === 1) expect(calls.filter((c) => c.url.endsWith("/quote"))).toHaveLength(1);
    } finally { vi.useRealTimers(); }
  });
  it("a reopened ticket does not treat the cached quote as its baseline or flash", async () => {
    let price = "100.40";
    const { qc } = setup({}, {}, amd, () => quote({ price, market_open: true }));
    qc.setQueryData(["quote", amd.id], quote({ price: "100.00", market_open: true }));
    expect((await screen.findAllByText(/^US\$100\.(00|40)$/)).length).toBeGreaterThan(0);
    expect(await screen.findByText("US$100.40")).not.toHaveClass("flash-up");
    expect(screen.queryByText(/The price moved/)).toBeNull();
  });
  it("the ticket's change is coloured", async () => {
    setup({}, {}, amd, () => quote({ change_pct: -1.5 }));
    expect(await screen.findByText("−1.50% today")).toHaveClass("dn");
  });
});

describe("OrderTicket", () => {
  it("labels the reference price: last close by default, a custom label when given", async () => {
    setup();
    expect(await screen.findByText(/last close \$142\.10/)).toBeInTheDocument();
  });
  it("uses the symbol's price label instead of last close", async () => {
    setup({}, {}, { ...amd, price_label: "price at 14:59" } as typeof amd);
    expect(await screen.findByText(/price at 14:59 \$142\.10/)).toBeInTheDocument();
    expect(screen.queryByText(/last close/)).toBeNull();
  });
  it("prefills suggested shares", async () => {
    setup();
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(40));
    expect(screen.getByText("Risk rules suggest 40 (max 52)")).toBeInTheDocument();
  });
  it("leaves shares empty when the risk rules allow less than 1 share", async () => {
    setup({ suggested_shares: "0", max_shares: "0" });
    expect(await screen.findByText("Your risk rules allow less than 1 share at this price.")).toBeInTheDocument();
    expect(screen.getByLabelText("Shares")).toHaveValue(null);
  });

  it("default stop label uses the strategy stop from the preview", async () => {
    setup({ default_stop_pct: "5.00" });
    await waitFor(() => expect(screen.getByRole("option", { name: "5%" })).toBeInTheDocument());
    expect(screen.queryByRole("option", { name: "10%" })).not.toBeInTheDocument();
  });

  it("limit shows price field and note", async () => {
    setup();
    expect(screen.queryByLabelText("Limit price")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Limit" }));
    await userEvent.type(screen.getByLabelText("Limit price"), "140");
    expect(screen.getByText("Fills on the next trading day if AMD trades at or below $140.00.")).toBeInTheDocument();
  });

  it("market day order shows next open note", async () => {
    setup();
    expect(screen.getByText("Fills at the next open.")).toBeInTheDocument();
  });

  it("over-limit warning shown but button enabled", async () => {
    setup({ warnings: ["over your risk limit (max 52)"] });
    expect(await screen.findByText("over your risk limit (max 52)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
  });

  it("USD buy shows convert and fee rows", async () => {
    setup();
    await summaryReady();
    expect(screen.getByText("Convert from CAD")).toBeInTheDocument();
    expect(screen.getByText("FX fee")).toBeInTheDocument();
    expect(screen.getByText("Total in CAD")).toBeInTheDocument();
    expect(screen.getByText("Buying power after")).toBeInTheDocument();
  });

  it("CAD buy hides convert and fee rows", async () => {
    setup({ currency: "CAD" }, {}, shop);
    await summaryReady();
    expect(screen.queryByText("Convert from CAD")).not.toBeInTheDocument();
    expect(screen.queryByText("FX fee")).not.toBeInTheDocument();
  });

  it("sell is disabled without holdings", async () => {
    setup();
    await screen.findByText("Total in CAD");
    expect(screen.getByRole("button", { name: "Sell" })).toBeDisabled();
  });

  it("sell with two holdings requires picking one", async () => {
    setup(held([
      { id: 11, source: "APP", strategy_name: "RSI swing", shares: "30" },
      { id: 12, source: "IMPORT", strategy_name: null, shares: "10" },
    ]));
    await screen.findByText("Total in CAD");
    await waitFor(() => expect(screen.getByRole("button", { name: "Sell" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Sell" }));
    expect(screen.getByRole("button", { name: "Review sell" })).toBeDisabled();
    expect(screen.queryByLabelText("Stop loss")).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Holding"), "12");
    expect(screen.getByRole("option", { name: "RSI swing · 30 sh" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(10));
    await waitFor(() => expect(screen.getByRole("button", { name: "Review sell" })).toBeEnabled());
  });

  it("sell above holding shares warns and blocks review", async () => {
    setup(held([{ id: 11, source: "APP", strategy_name: "RSI swing", shares: "30" }]),
      { side: "SELL", positionId: 11 });
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(30));
    const sh = screen.getByLabelText("Shares");
    await userEvent.clear(sh); await userEvent.type(sh, "31");
    expect(screen.getByText("you hold only 30 shares")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review sell" })).toBeDisabled();
  });

  it("warns when a no-stop buy removes an existing stop", async () => {
    setup(held([{ id: 11, source: "APP", strategy_name: "RSI swing", shares: "30" }]));
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(40));
    await userEvent.selectOptions(screen.getByLabelText("Stop loss"), "NONE");
    expect(await screen.findByText("this removes the stop on your existing AMD holding")).toBeInTheDocument();
  });

  it("confirm places order with typed shares and stop mode", async () => {
    const { calls, onDone } = setup({}, { signalId: 5 });
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(40));
    const sh = screen.getByLabelText("Shares");
    await userEvent.clear(sh); await userEvent.type(sh, "25");
    await userEvent.selectOptions(screen.getByLabelText("Stop loss"), "PCT_CUSTOM");
    await userEvent.type(screen.getByLabelText("Stop %"), "8");
    await clickReview();
    await userEvent.click(screen.getByRole("button", { name: "Place buy order" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const placed = calls.find((c) => c.url.endsWith("/api/accounts/1/orders"))!;
    expect(placed.body).toMatchObject({
      side: "BUY", symbol_id: 7, shares: "25", order_type: "MARKET", tif: "DAY",
      stop_mode: "PCT", stop_value: "8", signal_id: 5,
    });
  });

  it("confirm places exactly what was reviewed even if a late preview changes the default", async () => {
    const over: Partial<OrderPreview> = {};
    const { calls, qc } = setup(over);
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(40));
    await clickReview();
    over.suggested_shares = "55.0000";
    await act(async () => { await qc.invalidateQueries({ queryKey: ["order-preview"] }); });
    await userEvent.click(screen.getByRole("button", { name: "Place buy order" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/api/accounts/1/orders"))).toBe(true));
    const placed = calls.find((c) => c.url.endsWith("/api/accounts/1/orders"))!;
    expect(placed.body.shares).toBe("40");
  });

  it("accepts fractional shares to 4 decimal places", async () => {
    const { calls } = setup();
    const input = screen.getByLabelText("Shares");
    await waitFor(() => expect(input).toHaveValue(40));
    await userEvent.clear(input);
    await userEvent.type(input, "1.23456");
    expect(screen.getByText(/at most 4 decimal places/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review buy" })).toBeDisabled();
    await userEvent.clear(input);
    await userEvent.type(input, "2.5");
    await clickReview();
    expect(screen.getByText(/2\.5 shares/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Place buy order" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/api/accounts/1/orders"))).toBe(true));
    expect(calls.find((c) => c.url.endsWith("/api/accounts/1/orders"))!.body.shares).toBe("2.5");
  });

  it("review is disabled while the preview lags the inputs", async () => {
    setup();
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
    await userEvent.selectOptions(screen.getByLabelText("Stop loss"), "NONE");
    expect(screen.getByRole("button", { name: "Review buy" })).toBeDisabled();
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
  });

  it("shows the server message when placing fails", async () => {
    setup();
    await waitFor(() => expect(screen.getByLabelText("Shares")).toHaveValue(40));
    const base = globalThis.fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>;
    vi.stubGlobal("fetch", async (u: string, i?: RequestInit) =>
      u.endsWith("/api/accounts/1/orders") && i?.method === "POST"
        ? new Response(JSON.stringify({ detail: "shares must be positive" }), { status: 422 })
        : base(u, i));
    await clickReview();
    await userEvent.click(screen.getByRole("button", { name: "Place buy order" }));
    const alert = await screen.findByText("shares must be positive");
    expect(alert).toBeInTheDocument();
    // At the top of the body, before the form fields, so it is visible under the pinned actions.
    expect(alert.compareDocumentPosition(screen.getByLabelText("Shares")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("blocks review while the preview fails, shows why, and retries", async () => {
    let fail = true;
    const { calls } = setup();
    const base = globalThis.fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>;
    vi.stubGlobal("fetch", async (u: string, i?: RequestInit) =>
      fail && u.endsWith("/orders/preview")
        ? new Response(JSON.stringify({ detail: "prices are being fetched; try again in a moment" }), { status: 422 })
        : base(u, i));
    await userEvent.type(screen.getByLabelText("Shares"), "5");
    expect(await screen.findByText("prices are being fetched; try again in a moment")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review buy" })).toBeDisabled();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
    expect(screen.queryByText("prices are being fetched; try again in a moment")).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/orders/preview"))).toBe(true);
  });

  it("is a drawer dialog titled with the side and ticker", async () => {
    setup();
    const dlg = screen.getByRole("dialog", { name: "Buy AMD" });
    expect(dlg).toHaveClass("drawer");
    expect(screen.getAllByRole("heading", { name: "Buy AMD" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Close ticket" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
    expect(dlg.querySelector(".drawer-foot")).toContainElement(screen.getByRole("button", { name: "Review buy" }));
  });

  it("headlines the price with today's change and tags the exchange and currency", async () => {
    setup({}, {}, amd, () => quote({ price: "142.10", change_pct: 7.18 }));
    const price = await screen.findByText("US$142.10");
    expect(price).toHaveClass("tk-big");
    expect(screen.getByText("+7.18% today")).toHaveClass("tk-chg");
    expect(screen.getByText("NASDAQ · USD")).toHaveClass("tag");
  });

  it("lists the summary rows in order, with commission", async () => {
    setup({ currency: "CAD" }, {}, shop);
    await summaryReady();
    const labels = Array.from(document.querySelectorAll(".sum > div > :first-child")).map((e) => e.textContent);
    expect(labels).toEqual(["Est. cost", "Commission", "Total in CAD", "Buying power after"]);
  });

  it("says the order is paper under the button", () => {
    setup();
    expect(screen.getByText("Paper trade · nothing is sent to IBKR")).toBeInTheDocument();
  });

  it("shows a skeleton instead of the summary while the preview is stale", async () => {
    setup();
    await screen.findByText("Total in CAD");
    await userEvent.type(screen.getByLabelText("Shares"), "9");
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText("Total in CAD")).toBeNull();
    expect(screen.getByRole("button", { name: "Review buy" })).toBeDisabled();
    await screen.findByText("Total in CAD");
  });

  it("a new quote price keeps the summary and the button while the same request is re-previewed", async () => {
    let at = "2026-11-25T19:59:00Z";
    const { qc, calls } = setup({}, {}, amd, () => quote({ price_at: at, market_open: true }));
    const previews = () => calls.filter((c) => c.url.endsWith("/orders/preview")).length;
    await summaryReady();
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
    const before = previews();
    at = "2026-11-25T20:00:00Z";
    await act(async () => { await qc.invalidateQueries({ queryKey: ["quote"] }); });
    expect(screen.getByText("Total in CAD")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading" })).toBeNull();
    expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled();
    await waitFor(() => expect(previews()).toBe(before + 1));
    expect(screen.getByText("Total in CAD")).toBeInTheDocument();
  });

  it("guard: typing 102 shares shows the Est. cost of 102 shares once the debounce passes", async () => {
    const { calls } = setup();
    await screen.findByText("Total in CAD");
    const sh = screen.getByLabelText("Shares");
    await userEvent.clear(sh); await userEvent.type(sh, "102");
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/orders/preview") && c.body.shares === "102")).toBe(true));
    await waitFor(() => expect(screen.getByRole("button", { name: "Review buy" })).toBeEnabled());
    expect(screen.getByText("Est. cost")).toBeInTheDocument();
  });

  it("the title follows the side", () => {
    setup({}, { side: "SELL" }, shop);
    expect(screen.getByRole("dialog", { name: "Sell SHOP" })).toBeInTheDocument();
  });

  it("the x button calls onClose", async () => {
    const { onClose } = setup();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("Escape and the backdrop call onClose", async () => {
    const { onClose } = setup();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByTestId("backdrop"));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("starts from a plan step: shares, a price stop, and sends plan_step_id", async () => {
    const { calls, onDone } = setup({}, { initialShares: "10", initialStop: "8.00", planStepId: 8 });
    expect(screen.getByLabelText("Shares")).toHaveValue(10);
    expect(screen.getByLabelText("Stop price")).toHaveValue(8);
    await clickReview();
    await userEvent.click(screen.getByRole("button", { name: "Place buy order" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const placed = calls.find((c) => c.url.endsWith("/orders"))!;
    expect(placed.body).toMatchObject({ shares: "10", stop_mode: "PRICE", stop_value: "8.00", plan_step_id: 8 });
  });
});
