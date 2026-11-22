import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Settings from "./Settings";

const settings = { starting_cash_cad: "100000", relogin_weekday: 6, theme: "auto" };

function mockFetch(runStatus = 202) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url === "/api/settings" && init?.method === "PUT" && String(init.body).includes("dark"))
      return ok({ ...settings, theme: "dark" });
    if (url === "/api/settings" && init?.method === "PUT")
      return ok({ detail: [{ loc: ["body", "relogin_weekday"], msg: "Input should be less than or equal to 6" }] }, 422);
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
  it("shows the 422 message when saving fails", async () => {
    mockFetch();
    renderSettings();
    await userEvent.selectOptions(await screen.findByRole("combobox"), "Monday");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/relogin_weekday: Input should be less than or equal to 6/)).toBeInTheDocument();
  });

  it("lists runs and reports a run already in progress", async () => {
    mockFetch(409);
    renderSettings();
    expect(await screen.findByText("1 symbol missing")).toBeInTheDocument();
    expect(screen.getByText("yahoo")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText("a run is already in progress")).toBeInTheDocument();
  });

  it("settings saves theme and applies it", async () => {
    const fn = mockFetch();
    renderSettings();
    await userEvent.click(await screen.findByRole("button", { name: "Dark" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    const put = fn.mock.calls.find(([, i]) => i?.method === "PUT")!;
    expect(JSON.parse(String(put[1]!.body))).toMatchObject({ theme: "dark", starting_cash_cad: "100000" });
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
});
