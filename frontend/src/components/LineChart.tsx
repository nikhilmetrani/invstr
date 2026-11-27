import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";

export interface ChartPoint { x: number; y: number; note?: string }
export interface ChartLine { id: string; label: string; color: string; dashed?: boolean; points: ChartPoint[] }
export interface LineChartProps {
  lines: ChartLine[];
  xKind: "date" | "index";
  /** `step` is the gap between y ticks, so a formatter can keep neighbouring labels distinct. */
  yFormat: (v: number, step?: number) => string;
  readoutFormat?: (v: number) => string;
  endDot?: boolean;
  label: string;
  height?: number;
  zeroLine?: boolean;
  /** A dashed reference line at this value (for example the day's opening value); zeroLine is baseline 0. */
  baseline?: number;
  area?: boolean;
  legend?: boolean;
  empty?: string;
  xDomain?: [number, number];
  pendingFrom?: number;
  /** Text in the shaded part after pendingFrom; default "Still to replay", "" for none. */
  pendingLabel?: string;
  /** x values for the axis labels instead of the evenly spread ones (for example whole hours). */
  xTickValues?: number[];
  marks?: { x: number; kind: "up" | "down"; label?: string }[];
  bars?: { x: number; n: number; label?: string }[];
  emptyText?: string;
  /** Label for an x value (readout and short-span axis); default "Mon D". */
  xFormat?: (ms: number) => string;
  /** Grey bands behind the plot (for example pre- and post-market). */
  shades?: { from: number; to: number }[];
  /** Volume bars along the bottom of the plot. */
  volume?: { x: number; v: number; today?: boolean }[];
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_MS = 86_400_000;
const MAX_LABELS = 6;
export const VOL_H = 40;
const PAD_L = 56, PAD_R = 8, PAD_T = 8, PAD_B = 22;

export const monthDay = (ms: number) => { const t = new Date(ms); return `${MONTHS[t.getUTCMonth()]} ${t.getUTCDate()}`; };

/** Round tick values covering lo..hi, about `count` intervals, steps of 1, 2, 5 times a power of ten. */
export function niceTicks(lo: number, hi: number, count = 4): number[] {
  if (hi < lo) [lo, hi] = [hi, lo];
  if (hi === lo) { const pad = Math.abs(lo) * 0.1 || 1; lo -= pad; hi += pad; }
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const f = raw / mag;
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
  const first = Math.floor(lo / step + 1e-9);
  const last = Math.ceil(hi / step - 1e-9);
  const out: number[] = [];
  for (let k = first; k <= last; k++) out.push(Number((k * step).toPrecision(12)));
  return out;
}

/** Evenly spaced x labels: months (or dates under 45 days) on a date axis, "Day 0" then numbers on an index axis. */
export function xTicks(kind: "date" | "index", lo: number, hi: number, xs: number[] = [], spread = false, fmt: (ms: number) => string = monthDay): { v: number; text: string }[] {
  if (kind === "index") {
    return niceTicks(lo, hi, 5).filter((v) => v >= lo && v <= hi)
      .map((v, i) => ({ v, text: i === 0 ? `Day ${v}` : String(v) }));
  }
  if (hi - lo < 45 * DAY_MS) {
    // Labels sit on real data days (up to 5, evenly by index, first and last kept); repeated texts are dropped.
    const n = xs.length;
    const picks = spread ? [0, 1, 2, 3, 4].map((k) => lo + ((hi - lo) * k) / 4)
      : n <= 5 ? xs : [0, 1, 2, 3, 4].map((k) => xs[Math.round((k * (n - 1)) / 4)]);
    const out: { v: number; text: string }[] = [];
    for (const v of picks.length ? picks : [lo, hi]) {
      const text = fmt(v);
      if (out.length === 0 || out[out.length - 1].text !== text) out.push({ v, text });
    }
    return out;
  }
  const months: number[] = [];
  const start = new Date(lo);
  for (let t = Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 1); t <= hi; ) {
    months.push(t);
    const n = new Date(t);
    t = Date.UTC(n.getUTCFullYear(), n.getUTCMonth() + 1, 1);
  }
  const every = Math.ceil(months.length / 6) || 1;
  // Over about a year the month alone is ambiguous: add the year ("Jan ’24").
  const long = hi - lo > 400 * DAY_MS;
  const name = (v: number) => { const d = new Date(v); return long ? `${MONTHS[d.getUTCMonth()]} ’${String(d.getUTCFullYear()).slice(2)}` : MONTHS[d.getUTCMonth()]; };
  return months.filter((_, i) => i % every === 0).map((v) => ({ v, text: name(v) }));
}

export default function LineChart({ lines, xKind, yFormat, readoutFormat, endDot, label, height = 240, zeroLine, baseline, area, legend, empty = "Not enough days to draw a graph.", xDomain, pendingFrom, pendingLabel = "Still to replay", xTickValues, marks, bars, emptyText, xFormat, shades, volume }: LineChartProps) {
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [cursor, setCursor] = useState<number | null>(null);   // x value of the crosshair
  const [width, setWidth] = useState(600);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { const w = el.clientWidth; if (w > 0) setWidth(w); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const shown = lines.filter((l) => !hidden.has(l.id) && l.points.length > 0);
  const longest = Math.max(0, ...lines.map((l) => l.points.length));
  const xs = [...new Set(shown.flatMap((l) => l.points.map((p) => p.x)))].sort((a, b) => a - b);

  const framed = !!xDomain && (longest >= 1 || !!emptyText);
  if (longest < 2 && !framed) return <p className="muted">{empty}</p>;

  const fmtRead = readoutFormat ?? yFormat;
  const showLegend = legend ?? lines.length > 1;
  const x0 = xDomain ? xDomain[0] : xs[0] ?? 0;
  const x1 = xDomain ? xDomain[1] : xs.at(-1) ?? 1;
  const base = baseline ?? (zeroLine ? 0 : undefined);
  const ys = shown.flatMap((l) => l.points.map((p) => p.y)).concat(base !== undefined ? [base] : []);
  const ticks = niceTicks(ys.length ? Math.min(...ys) : 0, ys.length ? Math.max(...ys) : 1);
  const yLo = ticks[0], yHi = ticks.at(-1)!;
  const plotW = width - PAD_L - PAD_R, plotH = height - PAD_T - PAD_B;
  const sx = (v: number) => PAD_L + ((v - x0) / (x1 - x0 || 1)) * plotW;
  const sy = (v: number) => PAD_T + (1 - (v - yLo) / (yHi - yLo || 1)) * plotH;
  const pts = (l: ChartLine) => l.points.map((p) => `${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
  const first = shown[0];
  const lastPt = first?.points.at(-1);
  const nearY = (x: number) => first?.points.reduce((b, p) => (Math.abs(p.x - x) < Math.abs(b.x - x) ? p : b), first.points[0]).y;
  const markList = (marks ?? []).filter((m) => m.x >= x0 && m.x <= x1).slice(-200);
  const barMax = Math.max(1, ...(bars ?? []).map((b) => b.n));
  const pendX = pendingFrom === undefined ? null : Math.max(PAD_L, Math.min(sx(pendingFrom), width - PAD_R));
  const pendW = pendX === null ? 0 : width - PAD_R - pendX;
  const showEmptyText = !!xDomain && !!emptyText && longest < 2;
  const xLabel = (v: number) => (xKind === "date" ? (xFormat ?? monthDay)(v) : `Day ${v}`);
  const vw = Math.max(1, Math.min(14, (plotW / Math.max(1, (volume ?? []).length)) * 0.7));
  const volMax = Math.max(1, ...(volume ?? []).map((b) => b.v));

  const toggle = (id: string) => setHidden((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n; });
  const nearest = (v: number) => xs.reduce((best, c) => (Math.abs(c - v) < Math.abs(best - v) ? c : best), xs[0]);
  const onPointer = (e: PointerEvent<SVGSVGElement>) => {
    if (xs.length === 0) return;
    const r = e.currentTarget.getBoundingClientRect();
    const px = r.width > 0 ? ((e.clientX - r.left) / r.width) * width : e.clientX;
    setCursor(nearest(x0 + ((px - PAD_L) / (plotW || 1)) * (x1 - x0)));
  };
  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    if (e.key === "Escape") { setCursor(null); return; }
    if ((e.key !== "ArrowRight" && e.key !== "ArrowLeft") || xs.length === 0) return;
    e.preventDefault();
    const i = cursor === null ? -1 : xs.indexOf(cursor);
    const next = e.key === "ArrowRight" ? Math.min(i + 1, xs.length - 1) : Math.max((i < 0 ? xs.length : i) - 1, 0);
    setCursor(xs[next]);
  };

  const rows = cursor === null ? [] : shown.flatMap((l) => {
    const p = l.points.find((q) => q.x === cursor);
    return p ? [{ l, p }] : [];
  });
  const allLabels = cursor === null ? [] : [...(marks ?? []), ...(bars ?? [])].flatMap((m) => (m.x === cursor && m.label ? [m.label] : []));
  const labels = allLabels.slice(0, MAX_LABELS);
  const moreLabels = allLabels.length - labels.length;
  const readoutText = cursor === null ? "" : `${xLabel(cursor)}. ${rows.map(({ l, p }) => `${l.label} ${fmtRead(p.y)}${p.note ? ` ${p.note}` : ""}`).join(". ")}${allLabels.length ? `. ${labels.join(". ")}${moreLabels > 0 ? ` and ${moreLabels} more` : ""}` : ""}`;
  const cx = cursor === null ? 0 : sx(cursor);

  return (
    <div className="lchart" ref={box}>
      <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label} tabIndex={0}
        onPointerMove={onPointer} onPointerDown={onPointer} onPointerLeave={(e) => { if (e.pointerType === "mouse") setCursor(null); }} onKeyDown={onKey}>
        {pendX !== null && pendW > 0 && !showEmptyText && (
          <g pointerEvents="none">
            <rect data-pending x={pendX} y={PAD_T} width={pendW} height={plotH} fill="var(--sunken)" opacity={0.6} />
            {pendW >= 80 && pendingLabel && <text x={pendX + pendW / 2} y={PAD_T + plotH / 2} textAnchor="middle" fill="var(--ink-3)" fontSize={12}>{pendingLabel}</text>}
          </g>
        )}
        {showEmptyText && (
          <g pointerEvents="none">
            <rect x={PAD_L} y={PAD_T} width={plotW} height={plotH} fill="var(--sunken)" opacity={0.6} />
            <text x={PAD_L + plotW / 2} y={PAD_T + plotH / 2} textAnchor="middle" fill="var(--ink-3)" fontSize={12}>{emptyText}</text>
          </g>
        )}
        {(shades ?? []).map((sh, i) => (
          <rect key={i} data-shade x={sx(sh.from)} y={PAD_T} width={Math.max(1, sx(sh.to) - sx(sh.from))} height={plotH} fill="var(--sunken)" opacity={0.7} pointerEvents="none" />
        ))}
        {(volume ?? []).filter((b) => b.x >= x0 && b.x <= x1).map((b, i) => {
          const h = Math.max(1, (b.v / volMax) * VOL_H);
          return <rect key={i} data-volume x={sx(b.x) - vw / 2} y={PAD_T + plotH - h} width={vw} height={h} fill={b.today ? "var(--ink-3)" : "var(--rule-strong)"} pointerEvents="none" />;
        })}
        {(bars ?? []).filter((b) => b.x >= x0 && b.x <= x1).map((b, i) => {
          const h = Math.max(1, (b.n / barMax) * 16);
          return <rect key={i} data-bar x={sx(b.x) - 2.5} y={PAD_T + plotH - h} width={5} height={h} fill="var(--ink-2)" opacity={0.35} />;
        })}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD_L} x2={width - PAD_R} y1={sy(t)} y2={sy(t)} stroke="var(--rule)" strokeWidth={1} />
            <text x={PAD_L - 8} y={sy(t)} dy="0.32em" textAnchor="end" fill="var(--ink-3)" fontSize={11}>{yFormat(t, ticks[1] - ticks[0])}</text>
          </g>
        ))}
        {base !== undefined && <line className="lc-base" x1={PAD_L} x2={width - PAD_R} y1={sy(base)} y2={sy(base)} stroke="var(--ink-2)" strokeWidth={1} strokeDasharray="4 4" />}
        {(xTickValues ? xTickValues.map((v) => ({ v, text: (xFormat ?? monthDay)(v) })) : xTicks(xKind, x0, x1, xs, !!xDomain, xFormat)).map((t) => (
          <text key={t.v} x={sx(t.v)} y={height - 6} fill="var(--ink-3)" fontSize={11}
            textAnchor={sx(t.v) < PAD_L + 24 ? "start" : sx(t.v) > width - PAD_R - 24 ? "end" : "middle"}>{t.text}</text>
        ))}
        {area && shown.length === 1 && shown[0].points.length > 1 && (
          <path fill={shown[0].color} opacity={0.08} stroke="none"
            d={`M${pts(shown[0]).replaceAll(" ", " L")} L${sx(shown[0].points.at(-1)!.x).toFixed(1)},${sy(yLo)} L${sx(shown[0].points[0].x).toFixed(1)},${sy(yLo)} Z`} />
        )}
        {shown.filter((l) => l.points.length > 1).map((l) => (
          <polyline key={l.id} fill="none" stroke={l.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
            strokeDasharray={l.dashed ? "6 4" : undefined} points={pts(l)} />
        ))}
        {markList.map((m, i) => {
          const y = sy(nearY(m.x) ?? yLo), mx = sx(m.x);
          return m.kind === "up"
            ? <path key={i} data-mark="up" fill="var(--up)" d={`M${mx},${y + 5} l-4,7 h8 Z`}>{m.label && <title>{m.label}</title>}</path>
            : <path key={i} data-mark="down" fill="var(--down)" d={`M${mx},${y - 5} l-4,-7 h8 Z`}>{m.label && <title>{m.label}</title>}</path>;
        })}
        {pendingFrom !== undefined && lastPt && first && (
          <g pointerEvents="none">
            <circle cx={sx(lastPt.x)} cy={sy(lastPt.y)} r={9} fill={first.color} opacity={0.18} />
            <circle data-dot cx={sx(lastPt.x)} cy={sy(lastPt.y)} r={5} fill={first.color} stroke="var(--paper)" strokeWidth={1.5} />
          </g>
        )}
        {endDot && lastPt && first && (
          <circle data-end cx={sx(lastPt.x)} cy={sy(lastPt.y)} r={3.5} fill={first.color} stroke="var(--paper)" strokeWidth={2} pointerEvents="none" />
        )}
        {cursor !== null && (
          <g pointerEvents="none">
            <line x1={cx} x2={cx} y1={PAD_T} y2={height - PAD_B} stroke="var(--ink-2)" strokeWidth={1} />
            {rows.map(({ l, p }) => <circle key={l.id} cx={cx} cy={sy(p.y)} r={3.5} fill={l.color} stroke="var(--paper)" strokeWidth={1.5} />)}
          </g>
        )}
      </svg>
      {cursor !== null && (
        <div className="lchart-readout" aria-hidden="true" style={cx > width / 2 ? { right: width - cx + 10 } : { left: cx + 10 }}>
          <div className="lchart-readout-date">{xLabel(cursor)}</div>
          {rows.map(({ l, p }) => (
            <div key={l.id} className="lchart-readout-row" style={{ color: l.color }}>
              <span>{l.label}</span><b>{fmtRead(p.y)}</b>{p.note && <small>{p.note}</small>}
            </div>
          ))}
          {labels.map((t, i) => <div key={i} className="lchart-readout-label">{t}</div>)}
          {moreLabels > 0 && <div className="lchart-readout-label">+{moreLabels} more</div>}
        </div>
      )}
      <div className="sr-only" aria-live="polite">{readoutText}</div>
      {showLegend && (
        <div className="lchart-legend">
          {lines.map((l) => (
            <button key={l.id} type="button" aria-pressed={!hidden.has(l.id)}
              className={hidden.has(l.id) ? "off" : undefined} onClick={() => toggle(l.id)}>
              <i aria-hidden="true" style={{ background: l.color }} />{l.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
