import { useQuery } from "@tanstack/react-query";
import { getDayChart } from "../../api";
import { cadCompact, cadWhole, signedPrice } from "../../format";
import { marketOpen } from "../../market";
import LineChart from "../LineChart";
import { tradeText } from "../replays/replayText";

const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "America/Toronto", hour: "2-digit", minute: "2-digit", hour12: false });
const dayName = new Intl.DateTimeFormat("en-CA", { timeZone: "UTC", weekday: "short", month: "short", day: "numeric" });

/** The 1D chart of a day account, like a trading app's: the value each minute over the whole session's axis (the
 *  rest of the day shaded), a dashed line at the opening value, green above it and red below, the replay's trade
 *  markers, refreshed every minute while the market is open. */
export default function DayValueChart({ accountId }: { accountId: number }) {
  const live = marketOpen(new Date());
  const q = useQuery({ queryKey: ["day-chart", accountId], queryFn: () => getDayChart(accountId), refetchInterval: live ? 60_000 : false });
  if (q.isPending) return <div className="chart-empty">Loading today's chart…</div>;
  if (q.isError) return <p className="error" role="alert">Could not load today's chart: {q.error.message}</p>;
  const c = q.data;
  if (!c.open || !c.close || c.points.length === 0) return <div className="chart-empty">The chart starts when the market opens.</div>;

  const pts = c.points.map((p) => ({ x: Date.parse(p.t), y: Number(p.value_cad) }));
  const first = pts[0].y;
  const up = pts[pts.length - 1].y >= first;
  const today = c.day === new Date().toLocaleDateString("en-CA", { timeZone: "America/Toronto" });
  const end = Date.parse(c.close);
  const now = c.now ? Date.parse(c.now) : end;
  // Labels on the hour every two hours from the first whole hour after the open (10:00, 12:00, 14:00, 16:00).
  const open = Date.parse(c.open);
  const ticks: number[] = [];
  for (let t = Math.ceil(open / 3_600_000) * 3_600_000; t <= end; t += 7_200_000) ticks.push(t);
  const marks = c.marks.map((m) => ({ x: Date.parse(m.t), kind: m.side === "BUY" ? "up" as const : "down" as const, label: tradeText(m) }));
  return (
    <div className="day-chart">
      {!today && <p className="small muted">{dayName.format(new Date(`${c.day}T00:00:00Z`))}, the last session</p>}
      <LineChart lines={[{ id: "value", label: "Account value", color: up ? "var(--up)" : "var(--down)", points: pts }]}
        xKind="date" xDomain={[open, end]} pendingFrom={now < end ? now : undefined} pendingLabel="" xTickValues={ticks} baseline={first}
        marks={marks} xFormat={(t) => clock.format(new Date(t))} yFormat={cadCompact}
        readoutFormat={(v) => `${cadWhole(v)} · ${signedPrice(String(v - first))} since the open`}
        label="Account value today" height={200} area legend={false} endDot />
    </div>
  );
}
