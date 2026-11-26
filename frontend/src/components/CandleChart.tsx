import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { monthDay, niceTicks, VOL_H, xTicks } from "./LineChart";

export interface CandleBar {
  x: number; open: number; high: number; low: number; close: number; volume: number;
  session?: "PRE" | "REGULAR" | "POST"; today?: boolean;
}
export interface CandleChartProps {
  bars: CandleBar[];
  yFormat: (v: number, step?: number) => string;
  label: string;
  height?: number;
  xFormat?: (ms: number) => string;
  marks?: { x: number; kind: "up" | "down"; label?: string }[];
}

const PAD_L = 56, PAD_R = 8, PAD_T = 8, PAD_B = 22;

/** 1,234,567 -> "1.2M", 45,300 -> "45.3k". */
export function volumeText(n: number): string {
  if (n >= 1e6) return `${Number((n / 1e6).toFixed(n >= 1e7 ? 0 : 1))}M`;
  if (n >= 1e3) return `${Number((n / 1e3).toFixed(n >= 1e5 ? 0 : 1))}k`;
  return String(n);
}

/** Contiguous runs of non-regular session bars as x ranges. */
export function sessionShades(bars: { x: number; session?: string }[]): { from: number; to: number }[] {
  const out: { from: number; to: number }[] = [];
  let open: { from: number; to: number } | null = null;
  for (const b of bars) {
    if (b.session && b.session !== "REGULAR") {
      if (open) open.to = b.x; else { open = { from: b.x, to: b.x }; out.push(open); }
    } else open = null;
  }
  return out;
}

export default function CandleChart({ bars, yFormat, label, height = 280, xFormat, marks }: CandleChartProps) {
  const [cursor, setCursor] = useState<number | null>(null);   // index of the crosshair bar
  const [width, setWidth] = useState(600);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { const w = el.clientWidth; if (w > 0) setWidth(w); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  if (bars.length === 0) return <p className="muted">Not enough days to draw a graph.</p>;

  const fmtX = xFormat ?? monthDay;
  const xs = bars.map((b) => b.x);
  const x0 = xs[0], x1 = xs.at(-1)!;
  const ticks = niceTicks(Math.min(...bars.map((b) => b.low)), Math.max(...bars.map((b) => b.high)));
  const yLo = ticks[0], yHi = ticks.at(-1)!;
  const plotW = width - PAD_L - PAD_R, plotH = height - PAD_T - PAD_B;
  const sx = (v: number) => PAD_L + ((v - x0) / (x1 - x0 || 1)) * plotW;
  const sy = (v: number) => PAD_T + (1 - (v - yLo) / (yHi - yLo || 1)) * plotH;
  const bw = Math.max(1, Math.min(14, (plotW / bars.length) * 0.7));
  const volMax = Math.max(1, ...bars.map((b) => b.volume));
  const shades = sessionShades(bars);
  const nearIdx = (ms: number) => bars.reduce((b, c, i) => (Math.abs(c.x - ms) < Math.abs(bars[b].x - ms) ? i : b), 0);
  const nearClose = (x: number) => bars[nearIdx(x)].close;
  const markList = (marks ?? []).filter((m) => m.x >= x0 && m.x <= x1).slice(-200);

  const onPointer = (e: PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = r.width > 0 ? ((e.clientX - r.left) / r.width) * width : e.clientX;
    setCursor(nearIdx(x0 + ((px - PAD_L) / (plotW || 1)) * (x1 - x0)));
  };
  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    if (e.key === "Escape") { setCursor(null); return; }
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    setCursor(e.key === "ArrowRight" ? Math.min((cursor ?? -1) + 1, bars.length - 1) : Math.max((cursor ?? bars.length) - 1, 0));
  };

  const cb = cursor === null ? null : bars[cursor];
  const cx = cb ? sx(cb.x) : 0;
  const labelsAt = cb ? (marks ?? []).filter((m) => m.x === cb.x && m.label).map((m) => m.label!) : [];
  const detail = cb ? `O ${yFormat(cb.open)} H ${yFormat(cb.high)} L ${yFormat(cb.low)} C ${yFormat(cb.close)}` : "";
  const readoutText = cb ? `${fmtX(cb.x)}. ${detail} adjusted. Volume ${volumeText(cb.volume)}${labelsAt.length ? `. ${labelsAt.join(". ")}` : ""}` : "";

  return (
    <div className="lchart" ref={box}>
      <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label} tabIndex={0}
        onPointerMove={onPointer} onPointerDown={onPointer} onPointerLeave={(e) => { if (e.pointerType === "mouse") setCursor(null); }} onKeyDown={onKey}>
        {shades.map((sh, i) => (
          <rect key={i} data-shade x={sx(sh.from)} y={PAD_T} width={Math.max(1, sx(sh.to) - sx(sh.from))} height={plotH} fill="var(--sunken)" opacity={0.7} pointerEvents="none" />
        ))}
        {bars.map((b, i) => {
          const h = Math.max(1, (b.volume / volMax) * VOL_H);
          return <rect key={i} data-volume x={sx(b.x) - bw / 2} y={PAD_T + plotH - h} width={bw} height={h} fill={b.today ? "var(--ink-3)" : "var(--rule-strong)"} pointerEvents="none" />;
        })}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD_L} x2={width - PAD_R} y1={sy(t)} y2={sy(t)} stroke="var(--rule)" strokeWidth={1} />
            <text x={PAD_L - 8} y={sy(t)} dy="0.32em" textAnchor="end" fill="var(--ink-3)" fontSize={11}>{yFormat(t, ticks[1] - ticks[0])}</text>
          </g>
        ))}
        {xTicks("date", x0, x1, xs, false, fmtX).map((t) => (
          <text key={t.v} x={sx(t.v)} y={height - 6} fill="var(--ink-3)" fontSize={11}
            textAnchor={sx(t.v) < PAD_L + 24 ? "start" : sx(t.v) > width - PAD_R - 24 ? "end" : "middle"}>{t.text}</text>
        ))}
        {bars.map((b, i) => {
          const color = b.close >= b.open ? "var(--up)" : "var(--down)";
          const top = sy(Math.max(b.open, b.close)), bot = sy(Math.min(b.open, b.close));
          return (
            <g key={i} data-candle={b.close >= b.open ? "up" : "down"} stroke={color} fill={color}>
              <line x1={sx(b.x)} x2={sx(b.x)} y1={sy(b.high)} y2={sy(b.low)} strokeWidth={1} />
              <rect x={sx(b.x) - bw / 2} y={top} width={bw} height={Math.max(1, bot - top)} stroke="none" />
            </g>
          );
        })}
        {markList.map((m, i) => {
          const y = sy(nearClose(m.x)), mx = sx(m.x);
          return m.kind === "up"
            ? <path key={i} data-mark="up" fill="var(--up)" d={`M${mx},${y + 5} l-4,7 h8 Z`}>{m.label && <title>{m.label}</title>}</path>
            : <path key={i} data-mark="down" fill="var(--down)" d={`M${mx},${y - 5} l-4,-7 h8 Z`}>{m.label && <title>{m.label}</title>}</path>;
        })}
        {cb && <line x1={cx} x2={cx} y1={PAD_T} y2={height - PAD_B} stroke="var(--ink-2)" strokeWidth={1} pointerEvents="none" />}
      </svg>
      {cb && (
        <div className="lchart-readout" aria-hidden="true" style={cx > width / 2 ? { right: width - cx + 10 } : { left: cx + 10 }}>
          <div className="lchart-readout-date">{fmtX(cb.x)} · adjusted</div>
          {([["O", cb.open], ["H", cb.high], ["L", cb.low], ["C", cb.close]] as const).map(([k, v]) => (
            <div key={k} className="lchart-readout-row"><span>{k}</span><b>{yFormat(v)}</b></div>
          ))}
          <div className="lchart-readout-row"><span>Volume</span><b>{volumeText(cb.volume)}</b></div>
          {labelsAt.map((t, i) => <div key={i} className="lchart-readout-label">{t}</div>)}
        </div>
      )}
      <div className="sr-only" aria-live="polite">{readoutText}</div>
    </div>
  );
}
