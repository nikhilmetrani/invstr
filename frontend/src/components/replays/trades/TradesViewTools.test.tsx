import { render, screen } from "@testing-library/react";
import TradesView from "./TradesView";

describe("TradesView with tools (an account home's period)", () => {
  it("keeps the period control when the period has no trades", () => {
    render(<TradesView rows={[]} span={{ kind: "DAY", start: "", end: "" }} empty="No trades today yet."
      tools={<button type="button">Week</button>} />);
    expect(screen.getByText("No trades today yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Week" })).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
  });
});
