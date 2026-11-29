import { useState } from "react";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import css from "../../ledger.css?raw";
import { describe, expect, it, vi } from "vitest";
import { Button, IconButton, OverflowMenu, Range, Row, Seg, Stat, Tabs, Tag, Notice, Empty, Skeleton } from ".";

describe("Seg", () => {
  it("a disabled option cannot be chosen", async () => {
    const onChange = vi.fn();
    render(<Seg label="Side" value="a" onChange={onChange} options={[{ value: "a", label: "A" }, { value: "b", label: "B", disabled: true }]} />);
    const b = screen.getByRole("button", { name: "B" });
    expect(b).toBeDisabled();
    await userEvent.click(b);
    expect(onChange).not.toHaveBeenCalled();
  });
  it("marks only the chosen option pressed and reports a click", async () => {
    const onChange = vi.fn();
    render(<Seg label="Kind" value="a" onChange={onChange} options={[{ value: "a", label: "A" }, { value: "b", label: "B", count: 3 }]} />);
    expect(screen.getByRole("button", { name: "A" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /^B/ })).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(screen.getByRole("button", { name: /^B/ }));
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.getByRole("group", { name: "Kind" })).toBeInTheDocument();
  });
});

describe("Range", () => {
  it("lists the chart ranges", async () => {
    const onChange = vi.fn();
    render(<Range value="1M" onChange={onChange} />);
    expect(screen.getByRole("button", { name: "1M" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(onChange).toHaveBeenCalledWith("ALL");
  });
});

describe("Tabs", () => {
  it("selects with aria-selected", async () => {
    const onChange = vi.fn();
    render(<Tabs label="View" value="x" onChange={onChange} tabs={[{ value: "x", label: "X" }, { value: "y", label: "Y" }]} />);
    expect(screen.getByRole("tab", { name: "X" })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(screen.getByRole("tab", { name: "Y" }));
    expect(onChange).toHaveBeenCalledWith("y");
  });
});

describe("Tag, Button, Stat", () => {
  it("Tag claude has its tone class", () => {
    render(<Tag tone="claude">Claude</Tag>);
    expect(screen.getByText("Claude")).toHaveClass("tag", "tag-claude");
  });
  it("Button defaults to a secondary type=button", () => {
    render(<><Button>Go</Button><IconButton icon="more" label="More" /></>);
    expect(screen.getByRole("button", { name: "Go" })).toHaveClass("btn", "btn-secondary");
    expect(screen.getByRole("button", { name: "Go" })).toHaveAttribute("type", "button");
    expect(screen.getByRole("button", { name: "More" })).toHaveClass("btn-icon");
  });
  it("Stat meter turns amber at 75% by default and stays plain below", () => {
    const { container, rerender } = render(<Stat label="Risk" value="80%" meter={{ pct: 80 }} />);
    expect(container.querySelector(".meter")).toHaveClass("warn");
    rerender(<Stat label="Risk" value="50%" meter={{ pct: 50 }} />);
    expect(container.querySelector(".meter")).not.toHaveClass("warn");
    rerender(<Stat label="Risk" value="50%" meter={{ pct: 50, warnAt: 40 }} />);
    expect(container.querySelector(".meter")).toHaveClass("warn");
  });
});

describe("Row", () => {
  it("exposes the open area as a named button", async () => {
    const onOpen = vi.fn();
    render(<Row title="AAPL" meta={["10 sh", "US"]} num="$100" onOpen={onOpen} openLabel="Open AAPL" />);
    await userEvent.click(screen.getByRole("button", { name: "Open AAPL" }));
    expect(onOpen).toHaveBeenCalled();
  });
  it("marks the open button as current when the row is selected", () => {
    render(<><Row title="A" selected onOpen={() => {}} openLabel="Open A" /><Row title="B" onOpen={() => {}} openLabel="Open B" /></>);
    expect(screen.getByRole("button", { name: "Open A" })).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("button", { name: "Open B" })).not.toHaveAttribute("aria-current");
  });
  it("is plain without onOpen", () => {
    render(<Row title="AAPL" num="$1" />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("Notice, Empty, Skeleton", () => {
  it("uses alert for bad and status otherwise", () => {
    render(<><Notice tone="bad" title="Failed" /><Notice title="Fine" /></>);
    expect(screen.getByRole("alert")).toHaveTextContent("Failed");
    expect(screen.getByRole("status")).toHaveTextContent("Fine");
  });
  it("Empty and Skeleton render", () => {
    render(<><Empty title="Nothing">here</Empty><Skeleton lines={2} /></>);
    expect(screen.getByText("Nothing")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading")).toHaveAttribute("aria-busy", "true");
  });
});

describe("OverflowMenu", () => {
  function Setup({ onSelect }: { onSelect: () => void }) {
    const [n, setN] = useState(0);
    return <div><span>outside {n}</span><OverflowMenu label="More actions" items={[
      { label: "Edit", onSelect: () => { onSelect(); setN(1); } }, "sep", { label: "Delete", danger: true, onSelect: () => {} }]} /></div>;
  }
  it("opens, closes on Escape and returns focus", async () => {
    render(<Setup onSelect={() => {}} />);
    const btn = screen.getByRole("button", { name: "More actions" });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("menu")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(btn).toHaveFocus();
  });
  it("closes on outside click", async () => {
    render(<Setup onSelect={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    await userEvent.click(screen.getByText(/outside/));
    expect(screen.queryByRole("menu")).toBeNull();
  });
  it("selects, closes and marks danger", async () => {
    const onSelect = vi.fn();
    render(<Setup onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveClass("danger");
    await userEvent.click(screen.getByRole("menuitem", { name: "Edit" }));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("OverflowMenu focus", () => {
  it("keeps one menu open when focus moves to another row's menu", async () => {
    render(<><OverflowMenu label="Row A" items={[{ label: "Edit", onSelect: () => {} }]} />
      <OverflowMenu label="Row B" items={[{ label: "Edit", onSelect: () => {} }]} /></>);
    await userEvent.click(screen.getByRole("button", { name: "Row A" }));
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    await userEvent.tab();
    await userEvent.tab();
    expect(screen.queryByRole("menu")).toBeNull();
    screen.getByRole("button", { name: "Row B" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    expect(screen.getByRole("menu")).toHaveAccessibleName("Row B");
  });
  it("Home and End jump to the first and last enabled item", async () => {
    render(<OverflowMenu label="Acts" items={[{ label: "One", onSelect: () => {} }, { label: "Two", onSelect: () => {} },
      { label: "Three", onSelect: () => {} }, { label: "Off", disabled: true, onSelect: () => {} }]} />);
    await userEvent.click(screen.getByRole("button", { name: "Acts" }));
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("menuitem", { name: "Three" })).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByRole("menuitem", { name: "One" })).toHaveFocus();
  });
  it("skips items that are not rendered (a phone-only item on desktop)", async () => {
    // jsdom lays nothing out: give every element a box except the phone-only item.
    const spy = vi.spyOn(Element.prototype, "getClientRects").mockImplementation(function (this: Element) {
      const hidden = this.classList.contains("phone-only");
      return { length: hidden ? 0 : 1, item: () => null, [Symbol.iterator]: [][Symbol.iterator] } as unknown as DOMRectList;
    });
    try {
      render(<OverflowMenu label="Acts" items={[{ label: "Settings", className: "phone-only", onSelect: () => {} },
        { label: "Import", onSelect: () => {} }, { label: "Delete", onSelect: () => {} }]} />);
      await userEvent.click(screen.getByRole("button", { name: "Acts" }));
      expect(screen.getByRole("menuitem", { name: "Import" })).toHaveFocus();
      await userEvent.keyboard("{ArrowDown}");
      expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveFocus();
      await userEvent.keyboard("{ArrowDown}");
      expect(screen.getByRole("menuitem", { name: "Import" })).toHaveFocus();
      await userEvent.keyboard("{ArrowUp}");
      expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveFocus();
      await userEvent.keyboard("{Home}");
      expect(screen.getByRole("menuitem", { name: "Import" })).toHaveFocus();
      await userEvent.keyboard("{End}");
      expect(screen.getByRole("menuitem", { name: "Delete" })).toHaveFocus();
    } finally { spy.mockRestore(); }
  });
  it("focuses the first item without scrolling", async () => {
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    try {
      render(<OverflowMenu label="Acts" items={[{ label: "One", onSelect: () => {} }]} />);
      await userEvent.click(screen.getByRole("button", { name: "Acts" }));
      const one = screen.getByRole("menuitem", { name: "One" });
      expect(one).toHaveFocus();
      const call = focus.mock.contexts.findIndex((c) => c === one);
      expect(focus.mock.calls[call]?.[0]).toEqual({ preventScroll: true });
    } finally { focus.mockRestore(); }
  });
  it("a scroll that leaves the trigger in place keeps the menu open; one that moves it closes it", async () => {
    render(<OverflowMenu label="Acts" items={[{ label: "One", onSelect: () => {} }]} />);
    const btn = screen.getByRole("button", { name: "Acts" });
    await userEvent.click(btn);
    await act(async () => { window.dispatchEvent(new Event("scroll")); });
    expect(screen.getByRole("menu")).toBeInTheDocument();
    vi.spyOn(btn, "getBoundingClientRect").mockReturnValue(
      { top: 40, bottom: 60, left: 0, right: 20, width: 20, height: 20, x: 0, y: 40, toJSON: () => ({}) } as DOMRect);
    await act(async () => { window.dispatchEvent(new Event("scroll")); });
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("Tabs keyboard", () => {
  function T() {
    const [v, setV] = useState("a");
    return <Tabs label="T" value={v} onChange={setV} tabs={[{ value: "a", label: "A" }, { value: "b", label: "B" }, { value: "c", label: "C" }]} />;
  }
  it("uses roving tabindex and arrow, Home and End keys", async () => {
    render(<T />);
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "B" })).toHaveAttribute("tabindex", "-1");
    screen.getByRole("tab", { name: "A" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "B" })).toHaveFocus();
    expect(screen.getByRole("tab", { name: "B" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "B" })).toHaveAttribute("tabindex", "0");
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "C" })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "A" })).toHaveFocus();
    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "C" })).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByRole("tab", { name: "A" })).toHaveFocus();
  });
});

describe("scoping against the old stylesheet", () => {
  it("Seg and Tabs carry marker classes so old .seg/.tabs markup is untouched", () => {
    const { container } = render(<>
      <Seg label="S" value="a" onChange={() => {}} options={[{ value: "a", label: "A" }]} block />
      <Tabs label="T" value="x" onChange={() => {}} tabs={[{ value: "x", label: "X" }]} />
    </>);
    expect(container.querySelector(".seg")).toHaveClass("seg-l", "seg-block");
    expect(container.querySelector(".tabs")).toHaveClass("tabs-l");
  });
  it("ledger.css never styles bare .seg or .tabs, and restyles danger menu items", () => {
    expect(css).not.toMatch(/^\.seg(\.seg)?\s*[{ ]/m);
    expect(css).not.toMatch(/^\.tabs(\.tabs)?\s*[{ ]/m);
    const rule = css.match(/\.menu button\.danger \{([^}]*)\}/);
    expect(rule?.[1]).toContain("background: none");
  });
});
