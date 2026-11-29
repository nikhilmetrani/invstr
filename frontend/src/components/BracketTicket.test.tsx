import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import BracketTicket from "./BracketTicket";
import Drawer from "./Drawer";
import type { BracketPreview } from "../api";
import { pick, picked } from "../testing/pick";

const okPreview: BracketPreview = {
  refused: null, shares: "40.0000", est_cost_cad: "5800.00", est_margin_cad: null, stop: "141.00", target: "146.00",
  risk_cad: "125.00", warnings: [],
};

function setup(preview: BracketPreview = okPreview, placeStatus = 201, shortEnabled = false) {
  const calls: { url: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const res = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.startsWith("/api/symbols/search")) return res([{ ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1 }]);
    if (url === "/api/symbols") return res({ id: 7, ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: 1, name: "" });
    if (url === "/api/accounts/5/settings") return res({ short_enabled: shortEnabled });
    if (url.endsWith("/orders/preview")) return res(preview);
    if (url.endsWith("/orders")) return placeStatus === 201 ? res({ id: 1 }, 201) : res({ detail: "max 10 trades a day reached" }, 422);
    return res({}, 404);
  }));
  const onDone = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}>
    <Drawer title="Buy" onClose={() => {}}><BracketTicket accountId={5} onDone={onDone} /></Drawer></QueryClientProvider>);
  return { calls, onDone };
}

async function pickAmd() {
  await userEvent.type(screen.getByRole("combobox", { name: "Find a stock" }), "AMD{Enter}");
  await userEvent.click(await screen.findByRole("option", { name: /AMD/ }));
}

describe("BracketTicket", () => {
  it("shows the preview and places a risk-sized bracket", async () => {
    const { calls, onDone } = setup();
    expect(screen.getByRole("button", { name: "Place buy" })).toBeDisabled();
    await pickAmd();
    expect(await screen.findByText("$5,800.00 CAD")).toBeInTheDocument();
    expect(screen.getByText("$125.00 CAD")).toBeInTheDocument();
    const place = screen.getByRole("button", { name: "Place buy" });
    await waitFor(() => expect(place).toBeEnabled());
    await userEvent.click(place);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const placed = calls.filter((c) => c.url.endsWith("/orders")).at(-1)!;
    expect(placed.body).toEqual({ symbol_id: 7, order_type: "MARKET", stop: { kind: "PCT", pct: 1 }, target: { kind: "R", r: 2 } });
  });

  it("sends typed shares, a limit and a level stop", async () => {
    const { calls } = setup();
    await pickAmd();
    await userEvent.click(screen.getByRole("button", { name: "Shares" }));
    await userEvent.type(screen.getByLabelText("Shares"), "25");
    await userEvent.click(screen.getByRole("button", { name: "Limit" }));
    await userEvent.type(screen.getByLabelText("Limit price"), "142.5");
    await pick(screen.getByLabelText("Stop"), "LEVEL");
    await pick(screen.getByLabelText("Target"), "NONE");
    await waitFor(() => {
      const last = calls.filter((c) => c.url.endsWith("/preview")).at(-1)!;
      expect(last.body).toEqual({ symbol_id: 7, shares: "25", order_type: "LIMIT", limit_price: "142.5",
        stop: { kind: "LEVEL", level: "or_low" }, target: { kind: "NONE" } });
    });
  });

  it("shows the refusal inline and disables Place", async () => {
    setup({ ...okPreview, refused: "the daily loss limit is used up", shares: null, est_cost_cad: null });
    await pickAmd();
    expect(await screen.findByRole("alert")).toHaveTextContent("the daily loss limit is used up");
    expect(screen.getByRole("button", { name: "Place buy" })).toBeDisabled();
  });

  it("shows the refusal when placing fails with 422", async () => {
    setup(okPreview, 422);
    await pickAmd();
    const place = screen.getByRole("button", { name: "Place buy" });
    await waitFor(() => expect(place).toBeEnabled());
    await userEvent.click(place);
    expect(await screen.findByText("max 10 trades a day reached")).toBeInTheDocument();
  });

  it("sends a fixed stop price and target price", async () => {
    const { calls } = setup();
    await pickAmd();
    await pick(screen.getByLabelText("Stop"), "PRICE");
    await userEvent.type(screen.getByLabelText("Stop price"), "98.5");
    await pick(screen.getByLabelText("Target"), "PRICE");
    await userEvent.type(screen.getByLabelText("Target price"), "103");
    await waitFor(() => {
      const last = calls.filter((c) => c.url.endsWith("/preview")).at(-1)!;
      expect(last.body.stop).toEqual({ kind: "PRICE", price: 98.5 });
      expect(last.body.target).toEqual({ kind: "PRICE", price: 103 });
    });
  });

  it("bracket ticket short levels and button", async () => {
    const { calls, onDone } = setup({ ...okPreview, stop: "143.60", target: "139.34", est_margin_cad: "3500.00" }, 201, true);
    await pickAmd();
    await userEvent.click(await screen.findByRole("button", { name: "Short" }));
    expect(screen.getByRole("button", { name: "Place short" })).toBeInTheDocument();
    expect(picked("Stop")).toBe("Percent above");
    await pick(screen.getByLabelText("Stop"), "LEVEL");
    expect(picked("Stop level")).toBe("Opening range high");
    await pick(screen.getByLabelText("Target"), "LEVEL");
    expect(picked("Target level")).toBe("Opening range low");
    await userEvent.click(screen.getByLabelText("Target level"));
    const opts = within(screen.getByRole("listbox", { name: "Target level" })).getAllByRole("option").map((o) => o.dataset.value);
    expect(opts).toEqual(["or_low", "vwap", "day_low"]);
    await userEvent.keyboard("{Escape}");
    expect(await screen.findByText("$3,500.00 CAD")).toBeInTheDocument();
    const place = screen.getByRole("button", { name: "Place short" });
    await waitFor(() => expect(place).toBeEnabled());
    await userEvent.click(place);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const placed = calls.filter((c) => c.url.endsWith("/orders")).at(-1)!;
    expect(placed.body).toEqual({ symbol_id: 7, order_type: "MARKET", side: "SHORT",
      stop: { kind: "LEVEL", level: "or_high" }, target: { kind: "LEVEL", level: "or_low" } });
  });

  it("no Short choice when shorting is off", async () => {
    setup();
    await pickAmd();
    await screen.findByText("$5,800.00 CAD");
    expect(screen.queryByRole("button", { name: "Short" })).toBeNull();
  });
});
