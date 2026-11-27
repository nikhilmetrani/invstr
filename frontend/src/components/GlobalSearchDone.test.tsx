import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import GlobalSearch from "./GlobalSearch";

vi.mock("./OrderTicket", () => ({
  default: ({ onDone }: { onDone: () => void }) => <button onClick={onDone}>finish order</button>,
}));

it("a finished Buy refreshes the account, status and stock data", async () => {
  const amd = { ticker: "AMD", currency: "USD", exchange: "NASDAQ", con_id: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (b: unknown, st = 200) => new Response(JSON.stringify(b), { status: st });
    if (url.startsWith("/api/symbols/search")) return ok([amd]);
    if (url === "/api/symbols" && init?.method === "POST") return ok({ id: 7, ...amd, name: "AMD" }, 201);
    return ok({}, 404);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const spy = vi.spyOn(qc, "invalidateQueries");
  render(<QueryClientProvider client={qc}><MemoryRouter><GlobalSearch account={{ id: 1, kind: "INVESTING" }} /></MemoryRouter></QueryClientProvider>);
  await userEvent.type(screen.getByRole("combobox", { name: "Search stocks" }), "amd");
  const opt = await screen.findByRole("option", { name: /AMD/ }, { timeout: 2000 });
  await userEvent.click(within(opt).getByRole("button", { name: "Buy AMD" }));
  await userEvent.click(await screen.findByRole("button", { name: "finish order" }));
  const keys = spy.mock.calls.map((c) => JSON.stringify((c[0] as { queryKey: unknown }).queryKey));
  expect(keys).toEqual(expect.arrayContaining(['["dashboard",1]', '["accounts"]', '["status"]', '["stock"]']));
  vi.unstubAllGlobals();
});
