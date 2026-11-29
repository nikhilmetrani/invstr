import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api";
import { pick } from "../../testing/pick";
import CashSection from "./CashSection";
import DeleteSection from "./DeleteSection";

vi.mock("../../api", async (orig) => ({ ...(await orig<typeof api>()), deposit: vi.fn(), convert: vi.fn(), deleteAccount: vi.fn() }));

const account = {
  total_cad: "20000", cad_cash: "8240.12", usd_cash: "1905.4", buying_power: { CAD: "7980", USD: "1500" },
} as unknown as api.AccountDashboard;
const wrap = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => vi.clearAllMocks());

describe("CashSection", () => {
  it("shows balances with cents, and nothing while the account is unknown", () => {
    const { unmount } = wrap(<CashSection id={1} />);
    expect(screen.queryByText(/\$/)).toBeNull();
    unmount();
    wrap(<CashSection id={1} account={account} />);
    expect(screen.getByText("$8,240.12")).toBeInTheDocument();
    expect(screen.getByText("US$1,905.40")).toBeInTheDocument();
    expect(screen.getByText("Free to spend")).toBeInTheDocument();
    expect(screen.getByText("$7,980.00")).toBeInTheDocument();
    expect(screen.getByText("$8,240.12")).toHaveClass("num");
  });
  it("deposits and clears the field", async () => {
    vi.mocked(api.deposit).mockResolvedValue(undefined as never);
    wrap(<CashSection id={3} account={account} />);
    const amt = screen.getByLabelText("Deposit amount");
    await userEvent.type(amt, "250");
    await userEvent.click(screen.getByRole("button", { name: "Deposit" }));
    expect(api.deposit).toHaveBeenCalledWith(3, "250");
    expect(await screen.findByText("Deposited.")).toBeInTheDocument();
    expect(amt).toHaveValue(null);
  });
  it("converts in the picked direction", async () => {
    vi.mocked(api.convert).mockResolvedValue(undefined as never);
    wrap(<CashSection id={3} account={account} />);
    await pick("Direction", "USD-CAD");
    await userEvent.type(screen.getByLabelText("Convert amount"), "100");
    await userEvent.click(screen.getByRole("button", { name: "Convert" }));
    expect(api.convert).toHaveBeenCalledWith(3, { from_ccy: "USD", to_ccy: "CAD", amount: "100", amount_is: "from" });
    expect(await screen.findByText("Converted.")).toBeInTheDocument();
  });
  it("shows a failed deposit", async () => {
    vi.mocked(api.deposit).mockRejectedValue(new Error("nope"));
    wrap(<CashSection id={3} />);
    await userEvent.type(screen.getByLabelText("Deposit amount"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Deposit" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nope");
  });
});

describe("DeleteSection", () => {
  it("asks first, then deletes and calls onDeleted", async () => {
    vi.mocked(api.deleteAccount).mockResolvedValue(undefined as never);
    const onDeleted = vi.fn();
    wrap(<DeleteSection id={4} name="Main" onDeleted={onDeleted} />);
    expect(screen.getByText(/Removes its cash, holdings/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete account" }));
    expect(api.deleteAccount).not.toHaveBeenCalled();
    expect(screen.getByText(/Its cash, holdings, orders, trades and value history are removed for good/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete Main" }));
    expect(api.deleteAccount).toHaveBeenCalledWith(4);
    await vi.waitFor(() => expect(onDeleted).toHaveBeenCalled());
  });
  it("backs out with Cancel", async () => {
    wrap(<DeleteSection id={4} name="Main" onDeleted={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete account" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("button", { name: "Delete Main" })).toBeNull();
    expect(screen.getByRole("button", { name: "Delete account" })).toBeInTheDocument();
  });
});
