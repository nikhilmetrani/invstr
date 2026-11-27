import type { ReplayPosition } from "../../../api";

export type Seg = "ALL" | "WIN" | "LOSS" | "OPEN";
/** `symbolIds` empty = every stock. */
export interface Filter { seg: Seg; symbolIds: number[] }

const cents = (n: number) => Math.round(n * 100) / 100;
const result = (p: ReplayPosition) => Number(p.result_cad ?? 0);
const isClosed = (p: ReplayPosition) => !p.open && p.result_cad != null;
const isWin = (p: ReplayPosition) => isClosed(p) && result(p) > 0;
const isLoss = (p: ReplayPosition) => isClosed(p) && result(p) <= 0;

export function applyFilter(rows: ReplayPosition[], f: Filter): ReplayPosition[] {
  return rows.filter((p) => {
    if (f.symbolIds.length > 0 && !f.symbolIds.includes(p.symbol_id)) return false;
    if (f.seg === "WIN") return isWin(p);
    if (f.seg === "LOSS") return isLoss(p);
    if (f.seg === "OPEN") return p.open;
    return true;
  });
}

export function counts(rows: ReplayPosition[]) {
  return { all: rows.length, win: rows.filter(isWin).length, loss: rows.filter(isLoss).length, open: rows.filter((p) => p.open).length };
}

export function summary(rows: ReplayPosition[]) {
  const closed = rows.filter(isClosed);
  const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
  return {
    closed: closed.length,
    winners: closed.filter(isWin).length,
    losers: closed.filter(isLoss).length,
    avgHoldDays: avg(closed.map((p) => p.held_days)),
    avgHoldMinutes: avg(closed.flatMap((p) => (p.held_minutes == null ? [] : [p.held_minutes]))),
    stopped: closed.filter((p) => p.exit === "STOP").length,
    open: rows.filter((p) => p.open).length,
  };
}

export function byStock(rows: ReplayPosition[]): { symbolId: number; ticker: string; resultCad: number }[] {
  const m = new Map<number, { symbolId: number; ticker: string; resultCad: number }>();
  for (const p of rows) {
    const e = m.get(p.symbol_id) ?? { symbolId: p.symbol_id, ticker: p.ticker, resultCad: 0 };
    e.resultCad = cents(e.resultCad + result(p));
    m.set(p.symbol_id, e);
  }
  return [...m.values()].sort((a, b) => b.resultCad - a.resultCad);
}

export function bestWorst(rows: ReplayPosition[], n = 3) {
  const closed = rows.filter(isClosed).sort((a, b) => result(b) - result(a));
  return { best: closed.slice(0, n), worst: closed.slice(n).slice(-n).reverse() };
}

export function groups(rows: ReplayPosition[]): { key: string; rows: ReplayPosition[]; resultCad: number }[] {
  const m = new Map<string, ReplayPosition[]>();
  for (const p of [...rows].sort((a, b) => a.bought_at.localeCompare(b.bought_at))) {
    m.set(p.group, [...(m.get(p.group) ?? []), p]);
  }
  return [...m.entries()].sort(([a], [b]) => a.localeCompare(b))
    .map(([key, rs]) => ({ key, rows: rs, resultCad: cents(rs.reduce((s, p) => s + result(p), 0)) }));
}
