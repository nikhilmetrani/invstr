import { render, screen } from "@testing-library/react";
import TradesView from "./TradesView";

describe("TradesView in an account home (seg switch)", () => {
  it("keeps the period control when the period has no trades", () => {
    render(<TradesView rows={[]} span={{ kind: "DAY", start: "", end: "" }} empty="No trades today yet." switcher="seg"
      tools={<button type="button">Week</button>} />);
    expect(screen.getByText("No trades today yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Week" })).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
  });
});
