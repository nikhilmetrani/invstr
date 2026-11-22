import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import WealthsimpleImport from "./WealthsimpleImport";
import type { ImportPreviewRow, WsFileAccount } from "../api";

const HEAD = "effective_date,account_id,account_name,activity_type,symbol,currency,quantity,unit_price,net_cash_amount\n";
const prow = (ticker: string, status: ImportPreviewRow["status"], over: object = {}): ImportPreviewRow => ({
  row: { ticker, exchange: "", currency: "USD", shares: "100", avg_cost: "153.1124" },
  symbol_id: status === "UNMATCHED" ? null : 5, shares: "100", status, note: "", ...over,
});
const tfsa: WsFileAccount = {
  key: "T1", ref: "wealthsimple:T1", label: "TFSA (…T1)", default_name: "Wealthsimple TFSA", linked: null,
  preview: [prow("NVDA", "OK")], cash: { CAD: "400.00", USD: "0.00" }, notes: [],
};
const nonreg: WsFileAccount = {
  key: "N1", ref: "wealthsimple:N1", label: "Non-registered (…N1)", default_name: "Wealthsimple Non-registered",
  linked: { id: 4, name: "WS Non-reg", empty: false },
  preview: [prow("ANT", "UNMATCHED")], cash: { CAD: "39807.76", USD: "0.00" }, notes: ["Dividend: 1 row counted in cash only"],
};

function setup(accounts: WsFileAccount[] = [tfsa, nonreg]) {
  const calls: { url: string; body?: any }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/import/wealthsimple/preview") return ok({ accounts });
    if (url === "/api/import/wealthsimple") return ok({ imported: [] });
    if (url.startsWith("/api/symbols/search")) return ok([{ ticker: "ANT", currency: "USD", exchange: "NASDAQ", con_id: 1 }]);
    if (url === "/api/symbols") return ok({ id: 9, ticker: "ANT", currency: "USD", exchange: "NASDAQ", con_id: 1, name: "" });
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/import/wealthsimple"]}>
    <Routes>
      <Route path="/import/wealthsimple" element={<WealthsimpleImport />} />
      <Route path="/accounts" element={<p>ACCOUNTS</p>} />
    </Routes></MemoryRouter></QueryClientProvider>);
  return calls;
}

const upload = (text = HEAD) =>
  userEvent.upload(screen.getByLabelText("Wealthsimple file"), new File([text], "ws.csv", { type: "text/csv" }));

describe("WealthsimpleImport", () => {
  it("rejects a file that isn't a Wealthsimple export", async () => {
    setup();
    await upload("ticker,exchange,currency,shares,avg_cost\n");
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't a Wealthsimple activities export");
  });

  it("shows every account: new ones get a name, linked ones say what they replace", async () => {
    setup();
    await upload();
    const t = await screen.findByRole("region", { name: "TFSA (…T1)" });
    expect(within(t).getByText("Creates a new paper account")).toBeInTheDocument();
    expect(within(t).getByLabelText("Name for TFSA (…T1)")).toHaveValue("Wealthsimple TFSA");
    const n = screen.getByRole("region", { name: "Non-registered (…N1)" });
    expect(within(n).getByText(/Replaces WS Non-reg/)).toBeInTheDocument();
    expect(within(n).getByText("Dividend: 1 row counted in cash only")).toBeInTheDocument();
    // The unmatched ANT blocks the import until it is resolved or excluded.
    expect(screen.getByRole("button", { name: "Import 2 accounts" })).toBeDisabled();
  });

  it("imports all accounts at once after confirming the replace", async () => {
    const calls = setup();
    await upload();
    const n = await screen.findByRole("region", { name: "Non-registered (…N1)" });
    await userEvent.type(within(n).getByLabelText("Resolve ANT"), "ANT");
    await userEvent.click(within(n).getByRole("button", { name: "Search" }));
    await userEvent.click(await within(n).findByRole("button", { name: /NASDAQ/ }));
    const go = screen.getByRole("button", { name: "Import 2 accounts" });
    await screen.findByText(/ANT NASDAQ/);
    expect(go).toBeEnabled();
    await userEvent.click(go);
    const dlg = screen.getByRole("dialog", { name: "Replace accounts?" });
    expect(within(dlg).getByText("WS Non-reg")).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("button", { name: "Replace and import" }));
    expect(await screen.findByText("ACCOUNTS")).toBeInTheDocument();
    const body = calls.find((c) => c.url === "/api/import/wealthsimple")!.body;
    expect(body.items).toEqual([
      { ref: "wealthsimple:T1", name: "Wealthsimple TFSA", cash: { CAD: "400.00", USD: "0.00" },
        rows: [{ symbol_id: 5, shares: "100", avg_cost: "153.1124" }] },
      { ref: "wealthsimple:N1", account_id: 4, replace: true, cash: { CAD: "39807.76", USD: "0.00" },
        rows: [{ symbol_id: 9, shares: "100", avg_cost: "153.1124" }] },
    ]);
  });

  it("unticked accounts are left out, and negative cash blocks with a reason", async () => {
    const calls = setup([{ ...tfsa, cash: { CAD: "-5.00", USD: "0" } }, nonreg]);
    await upload();
    const n = await screen.findByRole("region", { name: "Non-registered (…N1)" });
    await userEvent.click(within(n).getByLabelText("Import Non-registered (…N1)"));
    expect(screen.getByText(/earlier deposits are missing/)).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "Import 1 account" });
    expect(go).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Cash CAD for TFSA (…T1)"));
    await userEvent.type(screen.getByLabelText("Cash CAD for TFSA (…T1)"), "10");
    await userEvent.click(go);  // nothing to replace: no confirmation
    expect(await screen.findByText("ACCOUNTS")).toBeInTheDocument();
    const body = calls.find((c) => c.url === "/api/import/wealthsimple")!.body;
    expect(body.items.map((i: { ref: string }) => i.ref)).toEqual(["wealthsimple:T1"]);
  });
});
