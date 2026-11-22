import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import Activity from "./Activity";

const ledger = [
  { type: "trade", id: 1, date: "2026-11-20", currency: "USD", side: "SELL", shares: 10, price: "150.00",
    reason: "stop", ticker: "AMD", realized_pnl: "-42.50" },
  { type: "cash", id: 2, date: "2026-11-19", currency: "CAD", kind: "DEPOSIT", amount: "5000", note: "top up" },
];

it("activity filters trades", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) =>
    url.startsWith("/api/accounts/3/ledger") ? new Response(JSON.stringify(ledger)) : new Response("{}", { status: 404 })));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText("SELL AMD")).toBeInTheDocument();
  expect(screen.getByText("DEPOSIT")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Trades" }));
  expect(screen.getByText("SELL AMD")).toBeInTheDocument();
  expect(screen.queryByText("DEPOSIT")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cash" }));
  expect(screen.queryByText("SELL AMD")).not.toBeInTheDocument();
  expect(screen.getByText("DEPOSIT")).toBeInTheDocument();
});

it("activity shows import and re-import markers", async () => {
  const rows = [
    { type: "flow", id: 2, date: "2026-11-21", kind: "IMPORT", amount_cad: "60.00", note: "imported holdings" },
    { type: "flow", id: 1, date: "2026-11-21", kind: "REIMPORT", amount_cad: "-120.00", note: "re-import" },
    ...ledger,
  ];
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(rows))));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/a/3/activity"]}>
    <Routes><Route path="/a/:accountId/activity" element={<Activity />} /></Routes></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText("Imported holdings")).toBeInTheDocument();
  expect(screen.getByText("Re-imported holdings")).toBeInTheDocument();
  expect(screen.getByText("$60.00 CAD")).toBeInTheDocument();
  expect(screen.getByText("-$120.00 CAD")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Trades" }));  // a marker in trade history
  expect(screen.getByText("Re-imported holdings")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cash" }));
  expect(screen.queryByText("Imported holdings")).not.toBeInTheDocument();
});
