import type { ReplayRow } from "../../api";
import { day } from "../../format";
import type { ChartLine } from "../LineChart";
import { BUSY } from "./replayText";

export const MAX_COMPARE = 6;

/** Tick or untick a row. Compare is one kind at a time, at most 6 runs, and a running run can't be ticked. */
export function tick(ticked: number[], row: ReplayRow, rows: ReplayRow[]): { ticked: number[]; note: string | null } {
  if (ticked.includes(row.id)) return { ticked: ticked.filter((id) => id !== row.id), note: null };
  if (BUSY.has(row.status)) return { ticked, note: null };
  const other = ticked.some((id) => { const r = rows.find((x) => x.id === id); return r != null && r.kind !== row.kind; });
  if (other) return { ticked: [row.id], note: null };
  if (ticked.length >= MAX_COMPARE) return { ticked, note: `Up to ${MAX_COMPARE} replays can be compared.` };
  return { ticked: [...ticked, row.id], note: null };
}

const differ = <T,>(runs: ReplayRow[], f: (r: ReplayRow) => T) => new Set(runs.map((r) => JSON.stringify(f(r)))).size > 1;

const stocksKey = (r: ReplayRow) =>
  JSON.stringify([r.watchlists_all, r.watchlist_ids, r.scan_on, r.scan_markets, r.scan_top_n, r.broader]);

export function samePeriod(runs: ReplayRow[]): boolean {
  return !differ(runs, (r) => [r.start, r.end]);
}

export function sharedBuyAndHold(runs: ReplayRow[]): boolean {
  return !differ(runs, (r) => [stocksKey(r), r.stock_count, r.start, r.end]);
}

export function differences(runs: ReplayRow[]): string[] {
  const out: string[] = [];
  if (differ(runs, (r) => [stocksKey(r), r.stock_count])) out.push("Different stocks");
  if (!samePeriod(runs)) out.push("Different periods");
  if (differ(runs, (r) => [r.cash_cad, r.cash_usd])) out.push("Different starting cash");
  if (differ(runs, (r) => r.settings)) out.push("Different settings");
  if (runs.every((r) => r.kind === "INVESTING") && differ(runs, (r) => r.rules)) out.push("Different rules");
  return out;
}

const dateMs = (date: string) => Date.parse(`${date.slice(0, 10)}T00:00:00Z`);

export function toLines(runs: ReplayRow[], axis: "date" | "start", measure: "pct" | "cad"): ChartLine[] {
  const points = (series: ReplayRow["series"]) => (series ?? []).flatMap((p, i) => {
    const y = measure === "pct" ? p.return_pct : p.value_cad;
    if (y == null) return [];
    return [axis === "date" ? { x: dateMs(p.date), y: Number(y) } : { x: i, y: Number(y), note: day(p.date) }];
  });
  const lines: ChartLine[] = runs.map((r, i) => ({
    id: `run-${r.id}`, label: r.strategy ?? "Deleted strategy", color: `var(--series-${(i % 6) + 1})`, points: points(r.series),
  }));
  const withBh = runs.filter((r) => r.kind === "INVESTING" && r.buy_and_hold?.series);
  if (withBh.length > 0 && sharedBuyAndHold(runs)) {
    lines.push({ id: "bh", label: "Buy-and-hold", color: "var(--ink-2)", dashed: true, points: points(withBh[0].buy_and_hold!.series) });
  } else {
    for (const r of withBh) {
      lines.push({ id: `bh-${r.id}`, label: `Buy-and-hold (${r.strategy ?? "Deleted strategy"})`, color: "var(--ink-2)", dashed: true, points: points(r.buy_and_hold!.series) });
    }
  }
  return lines;
}
