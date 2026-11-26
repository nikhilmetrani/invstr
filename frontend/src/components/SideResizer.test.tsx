import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import SideResizer from "./SideResizer";

function Harness() {
  const [w, setW] = useState(208);
  return <SideResizer width={w} onWidth={setW} onReset={() => setW(208)} />;
}
const sep = () => screen.getByRole("separator", { name: "Resize sidebar" });

describe("SideResizer", () => {
  it("follows a primary-button pointer drag", () => {
    render(<Harness />);
    fireEvent.pointerDown(sep(), { clientX: 100, button: 0, pointerId: 1 });
    fireEvent.pointerMove(sep(), { clientX: 140, pointerId: 1 });
    expect(sep()).toHaveAttribute("aria-valuenow", "248");
    fireEvent.pointerUp(sep(), { pointerId: 1 });
    fireEvent.pointerMove(sep(), { clientX: 300, pointerId: 1 });
    expect(sep()).toHaveAttribute("aria-valuenow", "248");
  });

  it("ignores the other buttons", () => {
    render(<Harness />);
    fireEvent.pointerDown(sep(), { clientX: 100, button: 2, pointerId: 1 });
    fireEvent.pointerMove(sep(), { clientX: 140, pointerId: 1 });
    expect(sep()).toHaveAttribute("aria-valuenow", "208");
  });
});
