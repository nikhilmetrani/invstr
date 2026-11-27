import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

/** Pick an option in a SinglePick (the tests' stand-in for userEvent.selectOptions): opens `trigger` and clicks
 *  the option whose value or label is `choice`. `trigger` is the combobox element or its accessible name. */
export async function pick(trigger: HTMLElement | string, choice: string | number) {
  const el = typeof trigger === "string" ? screen.getByRole("combobox", { name: trigger }) : trigger;
  await userEvent.click(el);
  const name = el.getAttribute("aria-label") ?? "";
  const list = within(screen.getByRole("listbox", { name }));
  const opts = list.getAllByRole("option");
  const want = String(choice);
  const hit = opts.find((o) => o.dataset.value === want) ?? opts.find((o) => o.querySelector(".mp-t")?.firstChild?.textContent === want);
  if (!hit) throw new Error(`no option ${want} in ${name}: ${opts.map((o) => o.dataset.value).join(", ")}`);
  await userEvent.click(hit);
}

/** The label shown on a SinglePick's closed field. */
export function picked(trigger: HTMLElement | string): string {
  const el = typeof trigger === "string" ? screen.getByRole("combobox", { name: trigger }) : trigger;
  return el.querySelector(".sp-v")?.textContent ?? "";
}
