import type { HistoryPoint } from "../api";
import { cadCompact, cadWhole } from "../format";
import LineChart from "./LineChart";

/** Account value as one calm area line: up colour when the period gained or held, down colour when it lost. */
export default function ValueChart({ points }: { points: HistoryPoint[] }) {
  const ys = points.map((p) => Number(p.total_cad));
  const color = ys.length > 0 && ys[ys.length - 1] < ys[0] ? "var(--down)" : "var(--up)";
  const line = {
    id: "value", label: "Account value", color,
    points: points.map((p, i) => ({ x: Date.parse(`${p.date}T00:00:00Z`), y: ys[i] })),
  };
  return <LineChart lines={[line]} xKind="date" yFormat={cadCompact} readoutFormat={cadWhole} label="Account value over time" height={180} area legend={false} endDot />;
}
