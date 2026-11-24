import type { CompareRow, HistoryRange } from "../api";
import { pctPoints } from "../format";
import LineChart from "./LineChart";

type Point = CompareRow["series"][number];

const DAYS: Partial<Record<HistoryRange, number>> = { "1M": 30, "3M": 91, "1Y": 365 };
const day = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

/** First date shown for a range, counted back from the newest point of any account (null = everything). */
export function rangeStart(rows: CompareRow[], range: HistoryRange): string | null {
  const days = DAYS[range];
  const newest = rows.flatMap((r) => r.series.map((p) => p.date)).sort().at(-1);
  if (!days || !newest) return null;
  return new Date(day(newest) - days * 86_400_000).toISOString().slice(0, 10);
}

/** Points on or after `from`, rebased so the first one is 0%: cumulative returns compound, so (1+r)/(1+r0)-1. */
export function cutAndRebase(series: Point[], from: string | null): Point[] {
  const cut = from ? series.filter((p) => p.date >= from) : series;
  if (cut.length === 0) return [];
  const base = 1 + Number(cut[0].return_pct) / 100;
  return cut.map((p) => ({ date: p.date, return_pct: ((((1 + Number(p.return_pct) / 100) / base) - 1) * 100).toFixed(2) }));
}

/** One calm line per account (colours are theme tokens), a zero line, and a legend whose items hide lines. */
export default function CompareChart({ rows, range, label = "Cumulative return by account" }: { rows: CompareRow[]; range: HistoryRange; label?: string }) {
  const from = rangeStart(rows, range);
  const lines = rows.map((r, i) => ({
    id: String(r.account_id), label: r.name, color: `var(--series-${(i % 6) + 1})`,
    points: cutAndRebase(r.series, from).map((p) => ({ x: day(p.date), y: Number(p.return_pct) })),
  }));
  return <LineChart lines={lines} xKind="date" yFormat={(v) => pctPoints(String(v))} label={label} zeroLine legend />;
}
