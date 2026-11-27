import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Shell from "./Shell";

function desktop(on: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: on && q.includes("1100"), media: q, addEventListener() {}, removeEventListener() {} }));
}
const status = { ibkr_enabled: false, running: false, notifications: [], dismissed: [], gateway: null, last_run: null };
const amd = { ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: null };

function Where() { return <p data-testid="where">{useLocation().pathname}</p>; }

function setup(kind = "INVESTING", path = "/strategies") {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${url}`);
    const ok = (b: unknown, st = 200) => new Response(JSON.stringify(b), { status: st });
    if (url === "/api/accounts") return ok([{ id: 1, name: "Main", platform: "", total_cad: "1000", change_pct: null, kind }]);
    if (url === "/api/status") return ok(status);
    if (url.startsWith("/api/symbols/search")) return ok([amd]);
    if (url === "/api/symbols" && init?.method === "POST") return ok({ id: 7, ...amd, name: "AMD", slug: "AMD" }, 201);
    if (url.startsWith("/api/orders/preview") || url.includes("/quote")) return ok({}, 404);
    return ok({}, 404);
  }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Shell><Routes><Route path="*" element={<Where />} /></Routes></Shell>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("header search", () => {
  it("is on every page; View (Enter) opens the stock page by slug", async () => {
    desktop(true);
    setup();
    const box = await screen.findByRole("combobox", { name: "Search stocks" });
    await userEvent.type(box, "amd");
    const opt = await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 });
    expect(screen.getByText("Enter to view · ⌘/Ctrl+Enter to buy")).toBeInTheDocument();
    await userEvent.click(within(opt).getByRole("button", { name: "View AMD" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/stocks/AMD"));
  });

  it("clicking the result's name opens the stock page", async () => {
    desktop(true);
    setup();
    await userEvent.type(await screen.findByRole("combobox", { name: "Search stocks" }), "amd");
    const opt = await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 });
    await userEvent.click(within(opt).getByText("AMD"));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/stocks/AMD"));
  });

  it("Buy opens the order ticket for the account in view", async () => {
    desktop(true);
    setup();
    await userEvent.type(await screen.findByRole("combobox", { name: "Search stocks" }), "amd");
    const opt = await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 });
    await userEvent.click(within(opt).getByRole("button", { name: "Buy AMD" }));
    expect(await screen.findByRole("heading", { name: /Buy AMD/ })).toBeInTheDocument();
  });

  it("/ focuses the search unless focus is in an input", async () => {
    desktop(true);
    setup();
    const box = await screen.findByRole("combobox", { name: "Search stocks" });
    await userEvent.keyboard("/");
    expect(box).toHaveFocus();
    expect((box as HTMLInputElement).value).toBe("");
    const other = document.createElement("input");
    document.body.appendChild(other);
    other.focus();
    await userEvent.keyboard("/");
    expect(other).toHaveFocus();
    expect(other.value).toBe("/");
    other.remove();
  });

  it("/ does nothing while a dialog is open", async () => {
    desktop(true);
    setup();
    const box = await screen.findByRole("combobox", { name: "Search stocks" });
    const dlg = document.createElement("div");
    dlg.setAttribute("role", "dialog"); dlg.setAttribute("aria-modal", "true");
    document.body.appendChild(dlg);
    await userEvent.keyboard("/");
    expect(box).not.toHaveFocus();
    dlg.remove();
  });

  it("on phones Escape closes the row from the toggle too and returns focus to it", async () => {
    desktop(false);
    setup();
    const toggle = await screen.findByRole("button", { name: "Search stocks" });
    expect(toggle).toHaveAttribute("aria-controls", "top-search");
    await userEvent.click(toggle);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(toggle).toHaveFocus());
    await userEvent.click(toggle);
    toggle.focus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("combobox", { name: "Search stocks" })).not.toBeInTheDocument();
  });

  it("on phones a top-bar button opens a search row that Escape closes", async () => {
    desktop(false);
    setup();
    expect(screen.queryByRole("combobox", { name: "Search stocks" })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Search stocks" }));
    const box = await screen.findByRole("combobox", { name: "Search stocks" });
    expect(box).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("combobox", { name: "Search stocks" })).not.toBeInTheDocument();
  });
});
