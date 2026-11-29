import type { ClaudeAction, LedgerRow, ScanHistoryRow } from "../api";
import { buildTimeline, byDay, matches, splitSummary } from "./activityTimeline";

const trade = (id: number, date: string, ticker = "AMD"): LedgerRow =>
  ({ type: "trade", id, date, side: "BUY", ticker, shares: "1", price: "10", currency: "USD" });
const cashRow = (id: number, date: string): LedgerRow =>
  ({ type: "cash", id, date, kind: "DEPOSIT", amount: "100", currency: "CAD", note: "Deposit" });
const scan = (date: string, state = "RAN"): ScanHistoryRow =>
  ({ date, state, count: 3, sources: ["ibkr"], buy_signals: 0, checked: true, failed: [] } as ScanHistoryRow);
const action = (id: number, at: string, summary = 'Pause strategy "RSI"'): ClaudeAction =>
  ({ id, created_at: at, tool: "t", summary, reason: "why", account_id: null, strategy_id: 1, plan_id: null });

it("merges the sources newest day first, Claude then ledger then scans within a day", () => {
  const { items, more } = buildTimeline({
    ledger: [trade(2, "2026-11-24"), cashRow(1, "2026-11-23")], ledgerLimit: 200,
    scans: [scan("2026-11-24"), scan("2026-11-23"), scan("2026-11-22", "CLOSED")],
    actions: [action(1, "2026-11-24T17:00:00")], actionsTotal: 1,
  });
  expect(more).toBe(false);
  expect(items.map((i) => i.key)).toEqual(["claude-1", "trade-2", "scan-2026-11-24", "cash-1", "scan-2026-11-23"]);
  expect(byDay(items).map(([d, g]) => [d, g.length])).toEqual([["2026-11-24", 3], ["2026-11-23", 2]]);
});

it("hides days older than a source that hit its limit", () => {
  const { items, more } = buildTimeline({
    ledger: [trade(2, "2026-11-24"), trade(1, "2026-11-23")], ledgerLimit: 2,
    scans: [scan("2026-11-24"), scan("2026-11-23"), scan("2026-11-20")],
    actions: [action(1, "2026-11-19T12:00:00")], actionsTotal: 1,
  });
  expect(more).toBe(true);
  expect(items.map((i) => i.date)).not.toContain("2026-11-20");
  expect(items.map((i) => i.date)).not.toContain("2026-11-19");
  expect(items.map((i) => i.date)).toContain("2026-11-23");
});

it("search matches tickers and Claude's text, never scans", () => {
  const { items } = buildTimeline({
    ledger: [trade(1, "2026-11-24", "SHOP")], ledgerLimit: 200, scans: [scan("2026-11-24")],
    actions: [action(1, "2026-11-24T12:00:00", 'Create a plan for SHOP in Main')], actionsTotal: 1,
  });
  expect(items.filter((i) => matches(i, "shop")).map((i) => i.kind).sort()).toEqual(["claude", "trades"]);
  expect(items.filter((i) => matches(i, " ")).length).toBe(3);
});

it("splits Claude summaries into a past-tense title and the detail, dropping the old lock state", () => {
  expect(splitSummary('Create strategy "RSI 25/70 · stop 20%": Buy when RSI 14 < 25 · Stop 20%; scans all watchlists · rules editable (it has not traded).'))
    .toEqual({ title: 'Created strategy "RSI 25/70 · stop 20%"', detail: "Buy when RSI 14 < 25 · Stop 20%; scans all watchlists" });
  expect(splitSummary('Pause strategy "RSI" · rules locked (it has traded).'))
    .toEqual({ title: 'Paused strategy "RSI"', detail: "" });
  expect(splitSummary('Pause strategy "A: B" · no new buys'))
    .toEqual({ title: 'Paused strategy "A: B"', detail: "no new buys" });
  expect(splitSummary("Something new happened")).toEqual({ title: "Something new happened", detail: "" });
});

describe("shorts", () => {
  const fee = (id: number, date: string, amount = "-0.50", position_id = 3, ticker = "SHOP.TO"): LedgerRow =>
    ({ type: "cash", id, date, kind: "BORROW_FEE", amount, currency: "CAD", note: "1 night", position_id, ticker });

  it("borrow fees group by week", () => {
    // Mon 23 Nov to Sun 29 Nov 2026 is one ISO week; the next Monday starts another
    const week = ["23", "24", "25", "26", "27", "28", "29"].map((d, i) => fee(10 + i, `2026-11-${d}`));
    const { items } = buildTimeline({
      ledger: [...week, fee(20, "2026-11-30", "-0.75"), fee(21, "2026-11-24", "-1.00", 4, "PTON")].reverse(),
      ledgerLimit: 200, scans: [], actions: [], actionsTotal: 0,
    });
    const fees = items.filter((i) => i.kind === "cash");
    expect(fees).toHaveLength(3);
    const shop = fees.find((i) => i.date === "2026-11-29")!;
    expect(shop.kind === "cash" && shop.row).toMatchObject({ kind: "BORROW_FEE", ticker: "SHOP.TO", amount: "-3.50", note: "7 days" });
    const next = fees.find((i) => i.date === "2026-11-30")!;
    expect(next.kind === "cash" && next.row).toMatchObject({ amount: "-0.75", note: "1 day" });
    expect(fees.find((i) => i.date === "2026-11-24")!.text).toContain("PTON");
  });

  it("counts a weekend fee by its nights", () => {
    const { items } = buildTimeline({
      ledger: [{ ...fee(2, "2026-11-27", "-1.50"), note: "3 nights" }, fee(1, "2026-11-26")],
      ledgerLimit: 200, scans: [], actions: [], actionsTotal: 0,
    });
    expect(items).toHaveLength(1);
    expect(items[0].kind === "cash" && items[0].row).toMatchObject({ amount: "-2.00", note: "4 days" });
  });
});
