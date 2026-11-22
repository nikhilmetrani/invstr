import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Settings from "./Settings";

const settings = { starting_cash_cad: "100000", relogin_weekday: 6, theme: "auto" };

function mockFetch() {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url === "/api/settings" && init?.method === "PUT" && String(init.body).includes("relogin_weekday\":0"))
      return ok({ detail: [{ loc: ["body", "relogin_weekday"], msg: "Input should be less than or equal to 6" }] }, 422);
    if (url === "/api/settings" && init?.method === "PUT") return ok({ ...settings, ...JSON.parse(String(init.body)) });
    if (url === "/api/settings") return ok(settings);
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

const puts = (fn: ReturnType<typeof mockFetch>) =>
  fn.mock.calls.filter(([, i]) => i?.method === "PUT").map(([, i]) => JSON.parse(String(i!.body)));

describe("Settings", () => {
  it("saves the re-login day as soon as it changes, and shows a failure", async () => {
    const fn = mockFetch();
    renderSettings();
    await userEvent.selectOptions(await screen.findByRole("combobox"), "Tuesday");
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(puts(fn)).toEqual([{ relogin_weekday: 1 }]);
    await userEvent.selectOptions(screen.getByRole("combobox"), "Monday");
    expect(await screen.findByText(/relogin_weekday: Input should be less than or equal to 6/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("theme applies and saves on click", async () => {
    const fn = mockFetch();
    renderSettings();
    await userEvent.click(await screen.findByRole("button", { name: "Dark" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(puts(fn)).toEqual([{ theme: "dark" }]);
  });

  it("starting cash saves on blur only when changed and valid", async () => {
    const fn = mockFetch();
    renderSettings();
    const input = await screen.findByLabelText("Starting cash for new accounts");
    await userEvent.click(input);
    await userEvent.tab();
    expect(puts(fn)).toEqual([]);
    await userEvent.clear(input);
    await userEvent.type(input, "50000");
    await userEvent.tab();
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(puts(fn)).toEqual([{ starting_cash_cad: "50000" }]);
  });

  it("lists price updates with readable dates and sources", async () => {
    mockFetch();
    renderSettings();
    expect(await screen.findByText("1 symbol missing")).toBeInTheDocument();
    expect(screen.getByText("Fri 20 Nov")).toBeInTheDocument();
    expect(screen.getByText("Yahoo")).toBeInTheDocument();
    expect(screen.getByText("Incomplete")).toBeInTheDocument();
  });
});
