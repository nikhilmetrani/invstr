import { useEffect, useId, useRef, useState } from "react";
import { Button } from "../../ui";
import type { ReplayPosition, ReplayRow } from "../../../api";
import { gain, pctPoints, priceIn } from "../../../format";
import type { Ccy } from "../../../format";
import { byStock, isShort } from "./tradeStats";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_MS = 86_400_000;
const LANE_H = 24, BAR_H = 14, PAD_L = 64, PAD_R = 8, PAD_T = 4, AXIS_H = 22, MAX_LANES = 20;

const sentence = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();
const ms = (s: string) => Date.parse(s.length === 10 ? `${s}T00:00:00Z` : s);
const dm = (iso: string) => `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
const dmt = (iso: string, withTime: boolean) => (withTime ? `${dm(iso)} ${iso.slice(11, 16)}` : dm(iso));

interface Tick { v: number; text: string }

/** What the timeline spans: a replay's period or an account's chosen range. Dates are YYYY-MM-DD; `last` is the
 *  last day with data (open bars run to it; a stopped replay ends before `end`). */
export interface TradeSpan { kind: "DAY" | "INVESTING"; start: string; end: string; last?: string }

/** A replay's span: its period, open bars running to its last replayed day. */
export const spanOf = (r: ReplayRow): TradeSpan => ({
  kind: r.kind, start: r.start, end: r.end, last: r.series?.length ? r.series[r.series.length - 1].date : undefined,
});

const HOUR_MS = 3_600_000;
const hhmm = (t: number) => { const d = new Date(t); return `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`; };

/** Hours (one session), month starts (investment) or day starts (day trading) inside the span, thinned to fit. */
function ticks(isDay: boolean, lo: number, hi: number, plotW: number): Tick[] {
  const all: Tick[] = [];
  if (isDay && hi - lo < DAY_MS) {
    for (let t = Math.ceil(lo / HOUR_MS) * HOUR_MS; t <= hi; t += HOUR_MS) all.push({ v: t, text: hhmm(t) });
  } else if (isDay) {
    for (let t = lo; t < hi; t += DAY_MS) { const d = new Date(t); all.push({ v: t, text: `${d.getDate()} ${MONTHS[d.getMonth()]}` }); }
  } else {
    const s = new Date(lo);
    for (let t = Date.UTC(s.getUTCFullYear(), s.getUTCMonth() + 1, 1); t <= hi; ) {
      all.push({ v: t, text: MONTHS[new Date(t).getUTCMonth()] });
      const n = new Date(t); t = Date.UTC(n.getUTCFullYear(), n.getUTCMonth() + 1, 1);
    }
  }
  const every = Math.max(1, Math.ceil(all.length / Math.max(1, Math.floor(plotW / 64))));
  return all.filter((_, i) => i % every === 0);
}

/** One lane per stock, one bar per position from bought to sold; open positions run to the span's last day, hatched.
 *  A day-trading span of one day runs over the session, 9:30 to 16:00. */
export default function Timeline({ rows, span }: { rows: ReplayPosition[]; span: TradeSpan }) {
  const [width, setWidth] = useState(600);
  const [showAll, setShowAll] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const patId = `tl-hatch-${useId().replace(/:/g, "")}`;

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { const w = el.clientWidth; if (w > 0) setWidth(w); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const isDay = span.kind === "DAY";
  const first = span.start.slice(0, 10), final = span.end.slice(0, 10);
  const oneDay = isDay && first === final;
  const lo = oneDay ? ms(`${first}T09:30:00`) : ms(isDay ? `${first}T00:00:00` : first);
  const hi = oneDay ? ms(`${first}T16:00:00`) : isDay ? ms(`${final}T00:00:00`) + DAY_MS : ms(final);
  const plotW = Math.max(1, width - PAD_L - PAD_R);
  const sx = (t: number) => PAD_L + Math.min(1, Math.max(0, (t - lo) / (hi - lo || 1))) * plotW;
  const startOf = (p: ReplayPosition) => ms(isDay ? p.bought_at : p.bought_date);
  // an open bar runs to the last day replayed (a stopped replay ends before `end`)
  const lastDate = (span.last ?? span.end).slice(0, 10);
  const openEnd = oneDay ? Math.min(hi, Date.now()) : Math.min(hi, isDay ? ms(`${lastDate}T00:00:00`) + DAY_MS : ms(lastDate));
  const endOf = (p: ReplayPosition) => (p.open || !p.sold_at ? openEnd : ms(isDay ? p.sold_at : p.sold_date ?? p.sold_at));

  const order = byStock(rows);
  const lanes = showAll ? order : order.slice(0, MAX_LANES);
  const height = PAD_T + lanes.length * LANE_H + AXIS_H;
  const bySymbol = new Map<number, ReplayPosition[]>();
  for (const p of rows) bySymbol.set(p.symbol_id, [...(bySymbol.get(p.symbol_id) ?? []), p]);
  const pos = active === null ? undefined : rows.find((p) => p.position_id === active);

  const describe = (p: ReplayPosition) => {
    const span = `${dmt(isDay ? p.bought_at : p.bought_date, isDay)} → ${p.open ? "still open" : dmt((isDay ? p.sold_at : p.sold_date) ?? "", isDay)}`;
    const held = isDay && p.held_minutes != null ? `${p.held_minutes} min` : `${p.held_days} ${p.held_days === 1 ? "day" : "days"}`;
    const ccy = p.currency as Ccy;
    const [opened, closed] = isShort(p) ? ["Shorted", "covered"] : ["Bought", "sold"];
    const trade = `${opened} ${priceIn(p.buy_price, ccy)}` + (p.sell_price ? ` · ${closed} ${priceIn(p.sell_price, ccy)}` : "");
    const res = p.result_cad == null ? "Open" : `${gain(p.result_cad)} · ${p.result_pct == null ? "—" : pctPoints(p.result_pct)} · ${sentence(p.exit)}`;
    return { head: `${p.ticker} · ${span} · ${held}`, trade, res };
  };
  const d = pos ? describe(pos) : null;
  const cx = pos ? (sx(startOf(pos)) + sx(endOf(pos))) / 2 : 0;
  const rowY = pos ? PAD_T + lanes.findIndex((l) => l.symbolId === pos.symbol_id) * LANE_H : 0;

  return (
    <div className="lchart tl" ref={box}>
      <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="group" aria-label="Trades timeline">
        <defs>
          <pattern id={patId} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" fill="var(--sunken)" />
            <rect width="3" height="6" fill="var(--ink-2)" />
          </pattern>
        </defs>
        {ticks(isDay, lo, hi, plotW).map((t) => (
          <g key={t.v}>
            <line x1={sx(t.v)} x2={sx(t.v)} y1={PAD_T} y2={height - AXIS_H} stroke="var(--rule)" strokeWidth={1} />
            <text x={sx(t.v)} y={height - 6} fill="var(--ink-2)" fontSize={12} textAnchor="middle">{t.text}</text>
          </g>
        ))}
        {lanes.map((l, i) => {
          const y = PAD_T + i * LANE_H;
          return (
            <g key={l.symbolId} className="tl-lane">
              <rect x={PAD_L} y={y + LANE_H - 1} width={plotW} height={1} fill="var(--rule)" />
              <text x={PAD_L - 8} y={y + LANE_H / 2} dy="0.32em" textAnchor="end" fill="var(--ink)" fontSize={12}>{l.ticker}</text>
              {(bySymbol.get(l.symbolId) ?? []).map((p) => {
                const x = sx(startOf(p));
                const w = Math.max(3, sx(endOf(p)) - x);
                const win = Number(p.result_cad ?? 0) > 0;
                const op = 0.35 + 0.65 * Math.min(1, Math.abs(Number(p.result_pct ?? 0)) / 10);
                return (
                  <rect key={p.position_id} className="tl-bar" x={x} y={y + (LANE_H - BAR_H) / 2} width={w} height={BAR_H} rx={2}
                    fill={p.open ? `url(#${patId})` : win ? "var(--up)" : "var(--down)"} opacity={p.open ? 1 : op}
                    stroke={p.open ? "var(--ink-2)" : undefined} tabIndex={0} aria-label={describe(p).head}
                    onMouseEnter={() => setActive(p.position_id)} onMouseLeave={() => setActive(null)}
                    onFocus={() => setActive(p.position_id)} onBlur={() => setActive(null)}
                    onKeyDown={(e) => { if (e.key === "Enter") setActive(p.position_id); if (e.key === "Escape") setActive(null); }} />
                );
              })}
            </g>
          );
        })}
      </svg>
      {pos && d && (
        <div className="lchart-readout" aria-hidden="true" style={{ top: rowY + LANE_H, ...(cx > width / 2 ? { right: width - cx + 10 } : { left: cx + 10 }) }}>
          <div className="lchart-readout-date">{d.head}</div>
          <div>{d.trade}</div>
          <div>{d.res}</div>
        </div>
      )}
      <div className="sr-only" aria-live="polite">{d ? `${d.head}. ${d.trade}. ${d.res}` : ""}</div>
      {!showAll && order.length > MAX_LANES && (
        <Button kind="quiet" size="sm" onClick={() => setShowAll(true)}>Show all {order.length}</Button>
      )}
    </div>
  );
}
