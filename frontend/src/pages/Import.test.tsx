import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import Import from "./Import";

const prow = (ticker: string, status: string, over: object = {}) => ({
  row: { ticker, exchange: "NASDAQ", currency: "USD", shares: "10", avg_cost: "150" },
  symbol_id: status === "UNMATCHED" ? null : 5, shares: "10", status, note: "", ...over,
});

function setup(o: { empty?: boolean; ibkr?: unknown; ibkrEnabled?: boolean; preview?: unknown[];
  ws?: (body: { csv: string; account?: string }) => unknown } = {}) {
  const calls: { url: string; method?: string; body?: any }[] = [];
  const empty = o.empty ?? true;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/accounts/1/dashboard") return ok({
      account: { cad_cash: empty ? "0" : "100", usd_cash: "0" }, ibkr_enabled: o.ibkrEnabled ?? true,
      positions: [],
    });
    if (url === "/api/accounts/1/settings") return ok({ name: "TFSA" });
    if (url === "/api/accounts/1/import/preview") return ok(o.preview ?? []);
    if (url === "/api/accounts/1/import/ibkr") return ok(o.ibkr);
    if (url === "/api/accounts/1/import/wealthsimple") return ok(o.ws?.(JSON.parse(String(init!.body))));
    if (url.startsWith("/api/symbols/search")) return ok([{ ticker: "AAPL", currency: "USD", exchange: "NASDAQ", con_id: 1 }]);
    if (url === "/api/symbols") return ok({ id: 9, ticker: "AAPL", currency: "USD", exchange: "NASDAQ", con_id: 1, name: "" });
    if (url === "/api/accounts/1/import") return ok({ name: "TFSA" });
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/accounts/1/import"]}>
    <Routes>
      <Route path="/accounts/:accountId/import" element={<Import />} />
      <Route path="/a/:accountId" element={<p>HOME</p>} />
    </Routes></MemoryRouter></QueryClientProvider>);
  return calls;
}

const upload = async (text = "ticker,exchange,currency,shares,avg_cost\n") => {
  await userEvent.click(await screen.findByRole("tab", { name: "CSV file" }));
  const file = new File([text], "h.csv", { type: "text/csv" });
  await userEvent.upload(screen.getByLabelText("CSV file"), file);
};

describe("Import", () => {
  it("opens on IBKR when it is enabled, else on the CSV file", async () => {
    setup();
    expect(await screen.findByRole("button", { name: "Load from IBKR" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "From IBKR" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "Import holdings into TFSA" })).toBeInTheDocument();
  });

  it("opens on the CSV file without IBKR", async () => {
    setup({ ibkrEnabled: false });
    expect(await screen.findByLabelText("CSV file")).toBeInTheDocument();
  });

  it("csv preview shows rounded and unmatched", async () => {
    setup({ preview: [prow("AAPL", "FLOORED", { note: "10.123456 → 10.1234" }), prow("ZZZ", "UNMATCHED")] });
    await upload();
    expect(await screen.findByText("Rounded")).toBeInTheDocument();
    expect(screen.getByText("10.123456 → 10.1234")).toBeInTheDocument();
    expect(screen.getByText("Unmatched")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Download the template" }).getAttribute("href")).toMatch(/^data:text\/csv/);
    expect(screen.getByText(/Accepts a Wealthsimple activities export/)).toBeInTheDocument();
  });

  it("unmatched resolved via search", async () => {
    const calls = setup({ preview: [prow("AAPL", "UNMATCHED")] });
    await upload();
    await userEvent.type(await screen.findByLabelText("Resolve AAPL"), "AAPL");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(await screen.findByRole("button", { name: /AAPL NASDAQ/ }));
    await screen.findByText("OK");
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await screen.findByText("HOME");
    const commit = calls.find((c) => c.url === "/api/accounts/1/import")!;
    expect(commit.body.rows).toEqual([{ symbol_id: 9, shares: "10", avg_cost: "150" }]);
    expect(commit.body.replace).toBe(false);
  });

  it("non-empty account asks before replace", async () => {
    const calls = setup({ empty: false, preview: [prow("AAPL", "OK")] });
    await upload();
    await userEvent.click(await screen.findByRole("button", { name: "Import" }));
    const dlg = await screen.findByRole("alertdialog");
    expect(within(dlg).getByText("This replaces all holdings and cash in TFSA. Pending orders are cancelled. Trade history is kept.")).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/accounts/1/import")).toBe(false);
    await userEvent.click(within(dlg).getByRole("button", { name: "Replace and import" }));
    await screen.findByText("HOME");
    expect(calls.find((c) => c.url === "/api/accounts/1/import")!.body.replace).toBe(true);
  });

  it("manual rows import", async () => {
    const calls = setup({ preview: [prow("AAPL", "OK", { symbol_id: 9 })] });
    await userEvent.click(screen.getByRole("tab", { name: "Type in" }));
    await userEvent.type(screen.getByLabelText("Search symbol 1"), "AAPL");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(await screen.findByRole("button", { name: /AAPL NASDAQ/ }));
    await userEvent.type(screen.getByLabelText("Shares 1"), "10");
    await userEvent.type(screen.getByLabelText("Avg cost 1"), "150");
    await userEvent.click(screen.getByRole("button", { name: "Review" }));
    await screen.findByRole("region", { name: "Review" });
    // the picked result is resolved to a symbol once, and the preview carries its id
    expect(calls.filter((c) => c.url === "/api/symbols" && c.method === "POST")).toHaveLength(1);
    const pv = calls.find((c) => c.url.endsWith("/import/preview"))!;
    expect(pv.body.rows).toEqual([{ ticker: "AAPL", exchange: "NASDAQ", currency: "USD", shares: "10", avg_cost: "150", symbol_id: 9 }]);
    expect(screen.queryByLabelText("Resolve AAPL")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await screen.findByText("HOME");
    expect(calls.filter((c) => c.url.startsWith("/api/symbols/search"))).toHaveLength(1);
    expect(calls.find((c) => c.url === "/api/accounts/1/import")!.body.rows).toEqual([{ symbol_id: 9, shares: "10", avg_cost: "150" }]);
  });

  it("a resolved unmatched row with too many decimals stays reported as rounded", async () => {
    setup({ preview: [prow("AAPL", "UNMATCHED", {
      row: { ticker: "AAPL", exchange: "NASDAQ", currency: "USD", shares: "10.123456", avg_cost: "150" },
      shares: "10.1234", note: "symbol not found; search for it" })] });
    await upload();
    expect(await screen.findByText("10.123456 → 10.1234", { exact: false })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Resolve AAPL"), "AAPL");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(await screen.findByRole("button", { name: /AAPL NASDAQ/ }));
    expect(await screen.findByText("Rounded")).toBeInTheDocument();
    expect(screen.getByText("10.123456 → 10.1234")).toBeInTheDocument();
    expect(screen.queryByText("OK")).not.toBeInTheDocument();
  });

  it("IBKR cash does not carry into a CSV import", async () => {
    const calls = setup({ ibkr: { accounts: ["U1"], preview: [prow("AAPL", "OK")], cash: { CAD: "7", USD: "3" } },
      preview: [prow("AAPL", "OK")] });
    await userEvent.click(screen.getByRole("tab", { name: "From IBKR" }));
    await userEvent.click(await screen.findByRole("button", { name: "Load from IBKR" }));
    expect(await screen.findByLabelText("Cash CAD")).toHaveValue(7);
    await userEvent.click(screen.getByRole("tab", { name: "CSV file" }));
    await upload();
    await screen.findByRole("region", { name: "Review" });
    await vi.waitFor(() => expect(screen.getByLabelText("Cash CAD")).toHaveValue(0));
    expect(screen.getByLabelText("Cash USD")).toHaveValue(0);
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await screen.findByText("HOME");
    expect(calls.find((c) => c.url === "/api/accounts/1/import")!.body.cash).toEqual({ CAD: "0", USD: "0" });
  });

  it("ibkr multiple accounts shows picker", async () => {
    const calls = setup({ ibkr: { accounts: ["U1", "U2"], preview: [], cash: {} } });
    await userEvent.click(screen.getByRole("tab", { name: "From IBKR" }));
    await userEvent.click(await screen.findByRole("button", { name: "Load from IBKR" }));
    const pick = await screen.findByLabelText("IBKR account");
    await userEvent.selectOptions(pick, "U2");
    await userEvent.click(screen.getByRole("button", { name: "Load account" }));
    const ibkrCalls = calls.filter((c) => c.url.endsWith("/import/ibkr"));
    expect(ibkrCalls[1].body).toEqual({ account_code: "U2" });
  });

  it("ibkr disabled shows a note", async () => {
    setup({ ibkrEnabled: false });
    await userEvent.click(screen.getByRole("tab", { name: "From IBKR" }));
    expect(await screen.findByText("IBKR is not enabled")).toBeInTheDocument();
  });

  const WS = "effective_date,account_id,account_name,activity_type,symbol,currency,quantity,unit_price,net_cash_amount\n";
  const two = [{ key: "N1", label: "Non-registered (…N1)" }, { key: "T1", label: "TFSA (…T1)" }];

  it("a Wealthsimple export asks which account, then fills holdings, cash and notes", async () => {
    const calls = setup({
      ibkrEnabled: false,
      ws: (b) => b.account
        ? { accounts: two, account: "N1", preview: [prow("NVDA", "OK", { row: { ticker: "NVDA", exchange: "", currency: "USD", shares: "100", avg_cost: "153.1124" } })],
            cash: { CAD: "39807.76", USD: "0.00" }, notes: ["Dividend: 1 row counted in cash only"] }
        : { accounts: two, account: null, preview: [], cash: { CAD: "0", USD: "0" }, notes: [] },
    });
    await upload(WS);
    await userEvent.selectOptions(await screen.findByLabelText("Wealthsimple account"), "N1");
    await userEvent.click(screen.getByRole("button", { name: "Load account" }));
    expect(await screen.findByText(/Built from the activity in this file/)).toBeInTheDocument();
    expect(screen.getByText("Dividend: 1 row counted in cash only")).toBeInTheDocument();
    expect(screen.getByLabelText("Cash CAD")).toHaveValue(39807.76);
    expect(screen.getByRole("button", { name: "Import" })).toBeEnabled();
    const wsCalls = calls.filter((c) => c.url.endsWith("/import/wealthsimple"));
    expect(wsCalls.map((c) => c.body.account)).toEqual([undefined, "N1"]);
    expect(calls.some((c) => c.url.endsWith("/import/preview"))).toBe(false);
  });

  it("negative cash from a partial export blocks the import and says why", async () => {
    setup({
      ibkrEnabled: false,
      ws: () => ({ accounts: [two[0]], account: "N1", preview: [prow("NVDA", "OK")],
        cash: { CAD: "-29792.24", USD: "0.00" }, notes: [] }),
    });
    await upload(WS);
    expect(await screen.findByText(/earlier deposits are missing/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Cash CAD"));
    await userEvent.type(screen.getByLabelText("Cash CAD"), "39807.76");
    expect(screen.getByRole("button", { name: "Import" })).toBeEnabled();
  });
});
