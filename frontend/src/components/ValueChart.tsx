import { useEffect, useRef } from "react";
import { AreaSeries, ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import type { HistoryPoint } from "../api";
import { useTheme } from "../theme";

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const toTime = (d: string) => (Date.parse(`${d}T00:00:00Z`) / 1000) as UTCTimestamp;

/** Account value as a calm area line in the theme's up colour, on a transparent background. */
export default function ValueChart({ points }: { points: HistoryPoint[] }) {
  const el = useRef<HTMLDivElement>(null);
  const theme = useTheme();

  useEffect(() => {
    if (!el.current) return;
    const up = css("--up") || "#1f8a4c";
    const chart = createChart(el.current, {
      autoSize: true, height: 130,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: css("--mute"), attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      rightPriceScale: { visible: false }, leftPriceScale: { visible: false },
      timeScale: { borderVisible: false, timeVisible: false },
      crosshair: { horzLine: { visible: false, labelVisible: false } },
      handleScroll: false, handleScale: false,
    });
    const series = chart.addSeries(AreaSeries, {
      lineColor: up, lineWidth: 2, topColor: `${up}33`, bottomColor: `${up}00`,
      priceLineVisible: false, lastValueVisible: false,
    });
    series.setData(points.map((p) => ({ time: toTime(p.date), value: Number(p.total_cad) })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points, theme]);

  return <div ref={el} className="vchart" role="img" aria-label="Account value over time" />;
}
