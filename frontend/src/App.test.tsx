import { render, screen } from "@testing-library/react";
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
    expect(localStorage.getItem("invstr.account")).toBe("1");
  });

  it("/ never picks a DAY account, even a remembered one", async () => {
    localStorage.setItem("invstr.account", "3");
    mount("/", [{ id: 3, name: "Day one", platform: "", total_cad: "3.00", change_pct: null, kind: "DAY" }]);
    expect(await screen.findByText(/Paper account/)).toBeInTheDocument();
  });
});
