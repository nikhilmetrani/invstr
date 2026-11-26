import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import css from "../ledger.css?raw";
import Drawer, { DrawerActions } from "./Drawer";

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

it("Escape closes only the topmost of nested drawers", async () => {
  const { default: D } = await import("./Drawer");
  const { render, screen } = await import("@testing-library/react");
  const userEvent = (await import("@testing-library/user-event")).default;
  const a = vi.fn(), b = vi.fn();
  render(<><D title="Under" onClose={a}><p>a</p></D><D title="Over" onClose={b}><p>b</p></D></>);
  await userEvent.keyboard("{Escape}");
  expect(b).toHaveBeenCalledTimes(1); expect(a).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "Over" })).toBeInTheDocument();
});

it("renders actions in a footer that is the dialog's last child", () => {
  render(<Drawer title="T" onClose={() => {}}><p>body</p><DrawerActions><button>Save</button></DrawerActions></Drawer>);
  const dlg = screen.getByRole("dialog", { name: "T" });
  const foot = dlg.querySelector(".drawer-foot");
  expect(foot).toContainElement(screen.getByRole("button", { name: "Save" }));
  expect(dlg.lastElementChild).toBe(foot);
  expect(screen.getByRole("button", { name: "Close" })).toHaveClass("drawer-x");
});

it("footer CSS puts the spacer first on the left and widens legacy primaries on phones", () => {
  expect(css).toMatch(/\.drawer-foot \.spacer \{[^}]*margin-right: auto;[^}]*order: -1;/);
  expect(css).toMatch(/\.drawer-foot > button\.primary/);
});
