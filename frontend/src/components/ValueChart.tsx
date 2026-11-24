import type { HistoryPoint } from "../api";
import { cadWhole } from "../format";
import LineChart from "./LineChart";

/** Account value as one calm area line in the theme's up colour. */
export default function ValueChart({ points }: { points: HistoryPoint[] }) {
  const line = {
    id: "value", label: "Account value", color: "var(--up)",
    points: points.map((p) => ({ x: Date.parse(`${p.date}T00:00:00Z`), y: Number(p.total_cad) })),
  };
  return <LineChart lines={[line]} xKind="date" yFormat={cadWhole} label="Account value over time" height={180} area legend={false} />;
}
