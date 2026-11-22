import { useEffect, useRef } from "react";
import { createChart, LineSeries } from "lightweight-charts";
import type { HistoryPoint } from "../api";

/** Account value in CAD over time. Numbers are parsed only for plotting. */
export default function AccountChart({ points }: { points: HistoryPoint[] }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || points.length === 0) return;
    const chart = createChart(ref.current, { height: 240, autoSize: true });
    const series = chart.addSeries(LineSeries, { lineWidth: 2 });
    series.setData(points.map((p) => ({ time: p.date, value: Number(p.total_cad) })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points]);
  if (points.length === 0) return <p className="muted">No history yet.</p>;
  return <div ref={ref} className="chart" aria-label="Account value chart (CAD)" />;
}
