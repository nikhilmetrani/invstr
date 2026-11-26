import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import CompanyTab from "./CompanyTab";

function setup(body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
  render(<QueryClientProvider client={new QueryClient()}><CompanyTab symbolId={7} currency="USD" /></QueryClientProvider>);
}
afterEach(() => vi.unstubAllGlobals());

describe("CompanyTab", () => {
  it("shows the fields, the yield as given and the website safely", async () => {
    setup({ status: "ok", fetched_at: "x", data: { sector: "Technology", industry: "Semiconductors", market_cap: 3.6e12, pe: 61.24,
      dividend_yield: 0.3, next_earnings: "2026-12-03", employees: 36000, website: "https://nvidia.com", description: "Makes chips." } });
    expect(await screen.findByText("Semiconductors")).toBeInTheDocument();
    expect(screen.getByText("0.3%")).toBeInTheDocument();
    expect(screen.getByText("61.2")).toBeInTheDocument();
    expect(screen.getByText("36,000")).toBeInTheDocument();
    const a = screen.getByRole("link", { name: "nvidia.com" });
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.getByRole("button", { name: "Less" })).toBeInTheDocument();
  });

  it("says so when Yahoo has nothing", async () => {
    setup({ status: "ok", fetched_at: "x", data: { sector: null, industry: null, market_cap: null, pe: null, dividend_yield: null,
      next_earnings: null, employees: null, website: null, description: null } });
    expect(await screen.findByText("Company details aren't available from Yahoo for this stock.")).toBeInTheDocument();
  });

  it("says so when unavailable", async () => {
    setup({ status: "unavailable" });
    expect(await screen.findByText("Company details aren't available from Yahoo for this stock.")).toBeInTheDocument();
  });
});
