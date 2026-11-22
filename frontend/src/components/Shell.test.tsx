import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import Shell from "./Shell";
import { applyTheme } from "../theme";

const accounts = [
  { id: 1, name: "Paper account", platform: "", total_cad: "104320.18", change_pct: "4.32" },
  { id: 2, name: "RSI swing", platform: "Questrade", total_cad: "5000.00", change_pct: null },
];

function Where() { return <div data-testid="where">{useLocation().pathname}</div>; }

function setup(path = "/a/1") {
  const fetchFn = vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (url === "/api/accounts") return ok(accounts);
    if (url === "/api/settings" && init?.method === "PUT") return ok({ theme: "dark" });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchFn);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Shell aside={<p>ticket here</p>}><Routes><Route path="*" element={<Where />} /></Routes></Shell>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return fetchFn;
}

beforeEach(() => { localStorage.clear(); applyTheme("auto"); });

describe("Shell", () => {
  it("renders account switcher with accounts", async () => {
    setup();
    expect(await screen.findByText(/Paper account/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("RSI swing")).toBeInTheDocument();
    expect(within(menu).getByText("$5,000.00")).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: "All accounts" })).toHaveAttribute("href", "/accounts");
    expect(screen.getByText("ticket here")).toBeInTheDocument();
  });

  it("switching account navigates to /a/:id and stores it", async () => {
    setup();
    await screen.findByText(/Paper account/);
    await userEvent.click(screen.getByRole("button", { name: "Switch account" }));
    await userEvent.click(screen.getByRole("menuitem", { name: /RSI swing/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/a/2");
    expect(localStorage.getItem("invstr.account")).toBe("2");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("theme control sets data-theme", async () => {
    const fetchFn = setup();
    await userEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("invstr.theme")).toBe("dark");
    expect(screen.getByRole("button", { name: "Dark" })).toHaveAttribute("aria-pressed", "true");
    const put = fetchFn.mock.calls.find(([u, i]) => u === "/api/settings" && i?.method === "PUT")!;
    expect(JSON.parse(put[1]!.body as string)).toEqual({ theme: "dark" });
  });

  it("auto removes data-theme", async () => {
    setup();
    await userEvent.click(screen.getByRole("button", { name: "Light" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    await userEvent.click(screen.getByRole("button", { name: "Auto" }));
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });
});
