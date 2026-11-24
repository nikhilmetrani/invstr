import { useState } from "react";
import type { CompareRow, HistoryRange } from "../api";

type Point = CompareRow["series"][number];

const W = 600;
const H = 150;
const PAD = 6;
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
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const from = rangeStart(rows, range);
  const lines = rows.map((r, i) => ({ r, color: `var(--series-${(i % 6) + 1})`, points: cutAndRebase(r.series, from) }));
  const shown = lines.filter((l) => !hidden.has(l.r.account_id) && l.points.length > 0);

  const all = shown.flatMap((l) => l.points);
  const times = all.map((p) => day(p.date));
  const t0 = Math.min(...times);
  const span = Math.max(...times) - t0 || 1;
  const vals = [0, ...all.map((p) => Number(p.return_pct))];
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const x = (d: string) => PAD + ((day(d) - t0) / span) * (W - 2 * PAD);
  const y = (v: number) => H - PAD - ((v - lo) / ((hi - lo) || 1)) * (H - 2 * PAD);

  const toggle = (id: number) => setHidden((s) => {
    const n = new Set(s);
    if (!n.delete(id)) n.add(id);
    return n;
  });

  return (
    <div className="cmp-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} preserveAspectRatio="none">
        <line x1={0} x2={W} y1={y(0)} y2={y(0)} stroke="var(--line)" strokeWidth={1} strokeDasharray="4 4" />
        {shown.map(({ r, color, points }) => (
          <polyline key={r.account_id} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
            points={points.map((p) => `${x(p.date).toFixed(1)},${y(Number(p.return_pct)).toFixed(1)}`).join(" ")} />
        ))}
      </svg>
      <div className="cmp-legend">
        {lines.map(({ r, color }) => (
          <button key={r.account_id} type="button" aria-pressed={!hidden.has(r.account_id)}
            className={hidden.has(r.account_id) ? "off" : undefined} onClick={() => toggle(r.account_id)}>
            <i aria-hidden="true" style={{ background: color }} />{r.name}
          </button>
        ))}
      </div>
    </div>
  );
}
