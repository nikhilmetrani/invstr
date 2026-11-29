import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import App from "./App";

function mount(path: string, extra: object[] = []) {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/accounts") return new Response(JSON.stringify([
      { id: 1, name: "Paper account", platform: "", total_cad: "1.00", change_pct: null },
      { id: 2, name: "RSI swing", platform: "", total_cad: "2.00", change_pct: null }, ...extra]), { status: 200 });
    return new Response("{}", { status: 404 });
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => localStorage.clear());

describe("App routes", () => {
  it("/ goes to the last used account", async () => {
    localStorage.setItem("invstr.account", "2");
    mount("/");
    // Home loads account 2's dashboard (mocked as 404 here), so its error shows.
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load the account");
    expect(await screen.findByText(/RSI swing/)).toBeInTheDocument();
  });

  it("/ falls back to the first account when the stored one is gone", async () => {
    localStorage.setItem("invstr.account", "9");
    mount("/");
    expect(await screen.findByText(/Paper account/)).toBeInTheDocument();
    // The name shows as soon as the accounts load (in the switcher); the redirect to /a/1 and the
    // write of the last account happen a render later, so wait for it instead of reading at once.
    await waitFor(() => expect(localStorage.getItem("invstr.account")).toBe("1"));
  });

  it("/ falls back to the first account when the last used one is gone", async () => {
    localStorage.setItem("invstr.account", "99");
    mount("/", [{ id: 7, name: "Day one", platform: "", total_cad: "3.00", change_pct: null, kind: "DAY" }]);
    expect(await screen.findByText(/Paper account/)).toBeInTheDocument();
    // The name shows as soon as the accounts load (in the switcher); the redirect to /a/1 and the
    // write of the last account happen a render later, so wait for it instead of reading at once.
    await waitFor(() => expect(localStorage.getItem("invstr.account")).toBe("1"));
  });

  it("/ goes to a day account when it was the last used", async () => {
    localStorage.setItem("invstr.account", "7");
    mount("/", [{ id: 7, name: "Day one", platform: "", total_cad: "3.00", change_pct: null, kind: "DAY" }]);
    await waitFor(async () => expect(await screen.findByRole("button", { name: "Switch account" })).toHaveTextContent("Day one"));
    expect(localStorage.getItem("invstr.account")).toBe("7");
  });

  it("redirects /day/7 to /a/7", async () => {
    mount("/day/7", [{ id: 7, name: "Day one", platform: "", total_cad: "3.00", change_pct: null, kind: "DAY" }]);
    await waitFor(async () => expect(await screen.findByRole("button", { name: "Switch account" })).toHaveTextContent("Day one"));
    expect(localStorage.getItem("invstr.account")).toBe("7");
  });

  it("/day goes to the first day account", async () => {
    mount("/day", [{ id: 7, name: "Day one", platform: "", total_cad: "3.00", change_pct: null, kind: "DAY" }]);
    await waitFor(async () => expect(await screen.findByRole("button", { name: "Switch account" })).toHaveTextContent("Day one"));
    expect(localStorage.getItem("invstr.account")).toBe("7");
  });

  it("/day with no day account goes to All accounts", async () => {
    mount("/day");
    expect(await screen.findByRole("heading", { name: "All accounts" })).toBeInTheDocument();
  });

  it("/accounts redirects to All accounts", async () => {
    mount("/accounts");
    expect(await screen.findByRole("heading", { name: "All accounts" })).toBeInTheDocument();
  });

  it("/ with no accounts goes to the new account page", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(url === "/api/accounts" ? "[]" : "{}", { status: url === "/api/accounts" ? 200 : 404 })));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/"]}><App /></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByRole("heading", { name: "New account" })).toBeInTheDocument();
  });

  it("/day shows an error when accounts fail to load", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 500 })));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/day"]}><App /></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load accounts");
  });
});
