import { render, screen } from "@testing-library/react";
import ByClaude from "./ByClaude";

it("shows the tag with the reason as its title", () => {
  render(<ByClaude reason="RSI is low" />);
  expect(screen.getByText("by Claude")).toHaveAttribute("title", "RSI is low");
});

it("nested is not focusable and keeps the reason as hidden text", () => {
  render(<button><ByClaude nested reason="RSI is low" /></button>);
  expect(screen.getByText("by Claude")).toHaveAttribute("title", "RSI is low");
  expect(document.querySelector("button [tabindex]")).toBeNull();
  expect(screen.getByRole("button")).toHaveAccessibleName("by Claude (RSI is low)");
});
