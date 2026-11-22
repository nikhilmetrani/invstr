import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Settings from "./Settings";

const settings = { risk_pct: "1.0", concentration_pct: "10.0", stop_pct: "10", fx_charge_pct: "1.5",
  commission_per_trade: "0", starting_cash_cad: "100000", relogin_weekday: 6 };

function mockFetch(runStatus = 202) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url === "/api/settings" && init?.method === "PUT")
      return ok({ detail: [{ loc: ["body", "risk_pct"], msg: "Input should be greater than 0" }] }, 422);
    if (url === "/api/settings") return ok(settings);
    if (url === "/api/runs" && init?.method === "POST")
      return runStatus === 202 ? ok({ status: "started" }, 202) : ok({ detail: "a run is already in progress" }, 409);
    if (url.startsWith("/api/runs"))
      return ok([{ id: 2, market_date: "2026-11-20", started_at: "2026-11-21T01:00:00Z", finished_at: null,
        status: "PARTIAL", sources: [{ symbol: "AMD", source: "yahoo" }], late: false,
        missing_symbols: [], message: "1 symbol missing" }]);
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderSettings() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><Settings /></QueryClientProvider>);
}

describe("Settings", () => {
  it("shows the 422 message for risk 0", async () => {
    mockFetch();
    renderSettings();
    const risk = await screen.findByLabelText("Risk per trade (%)");
    await userEvent.clear(risk);
    await userEvent.type(risk, "0");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/risk_pct: Input should be greater than 0/)).toBeInTheDocument();
  });

  it("lists runs and reports a run already in progress", async () => {
    mockFetch(409);
    renderSettings();
    expect(await screen.findByText("1 symbol missing")).toBeInTheDocument();
    expect(screen.getByText("yahoo")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText("a run is already in progress")).toBeInTheDocument();
  });
});
