import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Drawer from "./Drawer";

describe("Drawer", () => {
  it("keeps focus on the field the user chose when the parent re-renders with a new onClose", async () => {
    const ui = (onClose: () => void) => (
      <Drawer title="T" onClose={onClose}><input aria-label="a" /><input aria-label="b" /></Drawer>
    );
    const { rerender } = render(ui(() => {}));
    await userEvent.click(screen.getByLabelText("b"));
    expect(screen.getByLabelText("b")).toHaveFocus();
    rerender(ui(() => {}));
    expect(screen.getByLabelText("b")).toHaveFocus();
  });

  it("calls the latest onClose on Escape", async () => {
    const first = vi.fn(), second = vi.fn();
    const ui = (f: () => void) => <Drawer title="T" onClose={f}><input aria-label="a" /></Drawer>;
    const { rerender } = render(ui(first));
    rerender(ui(second));
    await userEvent.keyboard("{Escape}");
    expect(second).toHaveBeenCalledTimes(1);
    expect(first).not.toHaveBeenCalled();
  });
});
