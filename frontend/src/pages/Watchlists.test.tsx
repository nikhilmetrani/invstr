import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Watchlists from "./Watchlists";

const lists = [{ id: 1, name: "Core", items: [] }];

function mockFetch(importBody: unknown = { added: 1, skipped: [{ row: 3, reason: "unsupported currency 'EUR'" }] }) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
    if (url.startsWith("/api/symbols/search")) return ok({ detail: "IBKR gateway not connected" }, 503);
    if (url === "/api/watchlists/1/import" && init?.method === "POST") return ok(importBody);
    if (url === "/api/watchlists") return ok(lists);
    return ok({}, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function renderWl() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><Watchlists /></QueryClientProvider>);
}

describe("Watchlists", () => {
  it("New watchlist opens a panel at the top, not a form under the list", async () => {
    mockFetch();
    renderWl();
    await userEvent.click(await screen.findByRole("button", { name: "New watchlist" }));
    expect(screen.getByRole("dialog", { name: "New watchlist" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("shows the unavailable message when search returns 503", async () => {
    mockFetch();
    renderWl();
    await userEvent.click(await screen.findByText("Core"));
    await userEvent.type(screen.getByLabelText("Search symbols"), "AMD");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("IBKR not connected, search unavailable")).toBeInTheDocument();
  });

  it("shows skipped CSV rows with reasons", async () => {
    const fn = mockFetch();
    renderWl();
    await userEvent.click(await screen.findByText("Core"));
    await userEvent.click(screen.getByLabelText("CSV text"));
    await userEvent.paste("ticker,currency\nAMD,USD\nXX,EUR\n");
    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText(/Row 3: unsupported currency 'EUR'/)).toBeInTheDocument();
    expect(screen.getByText(/Added 1/)).toBeInTheDocument();
    const call = fn.mock.calls.find(([u]) => u === "/api/watchlists/1/import")!;
    expect(call[1]!.body).toContain("AMD,USD");
  });
});
