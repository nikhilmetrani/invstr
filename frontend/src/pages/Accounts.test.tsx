import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Accounts from "./Accounts";

const settings = {
  name: "TFSA", platform: "Wealthsimple", risk_pct: "1", concentration_pct: "20", stop_pct: "10",
  commission_per_trade: "0", fx_fee_kind: "PCT", fx_fee_value: "1.5", strategy_ids: [1, 3], auto_trade: false,
};

function setup(withClaude = false) {
  let summary = [
    { account_id: 1, name: "TFSA", platform: "Wealthsimple", total_cad: "60000", change_pct: "0.02" },
    ...(withClaude ? [{ account_id: 7, name: "Trial", platform: "Paper test", total_cad: "1", change_pct: "0",
      created_by: "claude", reason: "Dips bounce" }] : []),
    { account_id: null, name: "Total", platform: "", total_cad: "60000", change_pct: "0.02" },
  ];
  const calls: { url: string; method?: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/accounts/summary") return ok(summary);
    if (url === "/api/strategies?archived=false") return ok([{ id: 1, name: "RSI" }, { id: 2, name: "SMA" }]);
    if (url === "/api/strategies?archived=true") return ok([{ id: 3, name: "Old" }]);
    if (url === "/api/accounts/1" && init?.method === "DELETE") {
      summary = [summary[1]];
      return new Response(null, { status: 204 });
    }
    if (url === "/api/accounts/1/settings" && init?.method === "PUT") return ok(settings);
    if (url === "/api/accounts/1/settings") return ok(settings);
    if (url === "/api/accounts" && init?.method === "POST") {
      summary = [summary[0], { account_id: 2, name: "IBKR", platform: "IBKR", total_cad: "1000", change_pct: "0" }, summary[1]];
      return ok({ id: 2, name: "IBKR", platform: "IBKR", total_cad: "1000", change_pct: "0" }, 201);
    }
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><Accounts /></MemoryRouter></QueryClientProvider>);
  return calls;
}

async function openPanel() {
  await userEvent.click(await screen.findByRole("button", { name: /Settings/ }));
  return screen.findByRole("form", { name: "Settings for TFSA" });
}

describe("Accounts", () => {
  it("summary total row", async () => {
    setup();
    const total = await screen.findByTestId("total-row");
    expect(within(total).getByText("Total")).toBeInTheDocument();
    expect(within(total).getByText("$60,000 CAD")).toBeInTheDocument();
  });

  it("fixed fee shows CAD suffix and saves kind FIXED", async () => {
    const calls = setup();
    const form = await openPanel();
    expect(within(form).getByTestId("fx-suffix")).toHaveTextContent("%");
    await userEvent.click(within(form).getByRole("button", { name: "Fixed amount" }));
    expect(within(form).getByTestId("fx-suffix")).toHaveTextContent("CAD");
    const v = within(form).getByLabelText("FX fee value");
    await userEvent.clear(v);
    await userEvent.type(v, "4.95");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Saved.");
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.body).toMatchObject({ fx_fee_kind: "FIXED", fx_fee_value: "4.95", strategy_ids: [1, 3] });
  });

  it("percent fee validates 0-100", async () => {
    const calls = setup();
    const form = await openPanel();
    const v = within(form).getByLabelText("FX fee value");
    await userEvent.clear(v);
    await userEvent.type(v, "101");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await within(form).findByText(/FX fee percent must be between 0 and 100/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("new account appears in list", async () => {
    const calls = setup();
    await screen.findByText("Wealthsimple");
    await userEvent.click(screen.getByRole("button", { name: "New account" }));
    const panel = screen.getByRole("dialog", { name: "New account" });
    expect(within(panel).getByLabelText("Account name")).toHaveFocus();
    await userEvent.type(screen.getByLabelText("Account name"), "IBKR");
    await userEvent.type(screen.getByLabelText("Platform"), "IBKR");
    await userEvent.type(screen.getByLabelText("Starting cash"), "1000");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("$1,000 CAD")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "IBKR", platform: "IBKR", starting_cash_cad: "1000" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();  // the panel closes once created
  });

  it("rows open the account and link to its import", async () => {
    setup();
    expect(await screen.findByRole("link", { name: "Open TFSA" })).toHaveAttribute("href", "/a/1");
    expect(screen.getByRole("link", { name: "Import into TFSA" })).toHaveAttribute("href", "/accounts/1/import");
  });

  it("settings panel closes on Escape", async () => {
    setup();
    await openPanel();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("deletes an account after confirming", async () => {
    const calls = setup();
    await openPanel();
    const dlg = screen.getByRole("dialog");
    await userEvent.click(within(dlg).getByRole("button", { name: "Delete account" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(within(dlg).getByRole("button", { name: "Delete TFSA" }));
    await screen.findByText("Total");
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/api/accounts/1"]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open TFSA" })).not.toBeInTheDocument();
  });

  it("auto trade checkbox is sent, and an assigned archived strategy is kept but not listed", async () => {
    const calls = setup();
    const form = await openPanel();
    expect(within(form).queryByRole("checkbox", { name: "Old" })).not.toBeInTheDocument();
    await userEvent.click(within(form).getByRole("checkbox", { name: "Trade signals automatically" }));
    await userEvent.click(within(form).getByRole("checkbox", { name: "SMA" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Saved.");
    expect(calls.find((c) => c.method === "PUT")!.body).toMatchObject({ auto_trade: true, strategy_ids: [1, 3, 2] });
  });

  it("phones get a Settings link in the header", async () => {
    setup();
    expect(await screen.findByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
  });

  it("tags an account Claude started, with its reason", async () => {
    setup(true);
    expect(await screen.findByText("by Claude")).toHaveAttribute("title", "Dips bounce");
    expect(screen.getAllByText("by Claude")).toHaveLength(1);
  });
});
