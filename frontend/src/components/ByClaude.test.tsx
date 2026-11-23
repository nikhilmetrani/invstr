import { render, screen } from "@testing-library/react";
import ByClaude from "./ByClaude";

it("shows the tag with the reason as its title", () => {
  render(<ByClaude reason="RSI is low" />);
  expect(screen.getByText("by Claude")).toHaveAttribute("title", "RSI is low");
});
