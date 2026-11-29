import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import type { SignalRow } from "../api";
import SignalList from "./SignalList";

const sig = (over: Partial<SignalRow>): SignalRow => ({
  id: 1, symbol_id: 7, ticker: "SHOP.TO", currency: "CAD", side: "SHORT", indicator_label: "close", indicator_value: null,
  fundable: true, suggested_shares: "40", close: "152.30", strategy_name: "Breakdown", ...over,
} as SignalRow);

it("signal list short button", async () => {
  const onOpen = vi.fn();
  const short = sig({});
  const cover = sig({ id: 2, symbol_id: 8, ticker: "PTON", currency: "USD", side: "COVER", shares: "300", position_id: 4 });
  render(<MemoryRouter><SignalList signals={[short, cover]} selectedId={null} busy={false} onOpen={onOpen} onSkip={() => {}} /></MemoryRouter>);
  await userEvent.click(screen.getByRole("button", { name: "Short SHOP.TO" }));
  expect(onOpen).toHaveBeenLastCalledWith(short);
  await userEvent.click(screen.getByRole("button", { name: "Cover PTON" }));
  expect(onOpen).toHaveBeenLastCalledWith(cover);
  expect(screen.getByText("you're short 300 sh")).toBeInTheDocument();
  expect(screen.getByText("40 sh suggested")).toBeInTheDocument();
});
