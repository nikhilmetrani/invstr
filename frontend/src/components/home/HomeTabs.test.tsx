import { render, screen } from "@testing-library/react";
import HomeTabs from "./HomeTabs";
import { scanNeedsLook } from "../ScanStrip";
import type { AccountScan } from "../../api";

const scan = (over: Partial<AccountScan>): AccountScan => ({
  date: "2026-11-25", state: "RAN", scanned_at: null, sources: [], markets: ["US"], top_n: 10, retrying: false,
  failed: [], pending: [], picks: [], buy_signals: 0, ...over,
});

describe("HomeTabs", () => {
  it("labels tabs with their counts and a warning mark", () => {
    render(<HomeTabs value="open" onChange={() => {}} info={{ open: { count: 3 }, scan: { count: 20, warn: "The morning scan is running late" } }}>
      <p>body</p></HomeTabs>);
    expect(screen.getByRole("tab", { name: /^Open 3$/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /^Scan 20/ })).toContainElement(screen.getByRole("img", { name: "The morning scan is running late" }));
    expect(screen.getByRole("tabpanel")).toHaveTextContent("body");
    expect(screen.getAllByRole("tab").map((t) => t.textContent?.replace(/[\d!]/g, "").trim())).toEqual(["Open", "Next up", "Activity", "Trades", "Scan"]);
  });
});

describe("scanNeedsLook", () => {
  it("flags a scan that didn't run, ran late or failed in a market, and nothing else", () => {
    expect(scanNeedsLook(scan({ state: "FAILED" }))).toBe("The morning scan didn't run");
    expect(scanNeedsLook(scan({ state: "NOT_RUN" }))).toBe("The morning scan didn't run");
    expect(scanNeedsLook(scan({ state: "LATE" }))).toBe("The morning scan is running late");
    expect(scanNeedsLook(scan({ late: ["CA"] }))).toBe("The morning scan is running late");
    expect(scanNeedsLook(scan({ failed: [{ market: "CA", reason: "x", open: true }] }))).toBe("Part of the morning scan didn't run");
    for (const state of ["RAN", "OFF", "IDLE", "CLOSED", "WAITING"] as const) expect(scanNeedsLook(scan({ state }))).toBeNull();
    expect(scanNeedsLook(undefined)).toBeNull();
  });
});
