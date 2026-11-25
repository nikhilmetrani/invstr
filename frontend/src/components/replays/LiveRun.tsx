import type { ReplayRow } from "../../api";
import { gain, money, pctPoints, priceIn } from "../../format";
import LineChart, { type ChartLine } from "../LineChart";
import { shortDate, timing, tone } from "./replayText";

const x = (date: string) => Date.parse(`${date.slice(0, 10)}T00:00:00Z`);

function Kpi({ label, value, cls = "" }: { label: string; value: string; cls?: string }) {
  return <div className="live-kpi"><div className={`live-kpi-v ${cls}`}>{value}</div><div className="small muted">{label}</div></div>;
}

/** What a replay shows while it is queued or running: numbers so far, steps, the graph filling in and the latest trades. */
export default function LiveRun({ replay: r }: { replay: ReplayRow }) {
  const series = r.series ?? [];
  const last = series.at(-1);
  const points = series.flatMap((p) => (p.return_pct == null ? [] : [{ x: x(p.date), y: Number(p.return_pct) }]));
  const lines: ChartLine[] = [{ id: "run", label: "Replay", color: "var(--series-1)", points }];
  const marks = r.kind === "INVESTING" ? (r.trade_marks ?? []).map((m) => ({ x: x(m.date), kind: m.side === "BUY" ? "up" as const : "down" as const })) : undefined;
  const bars = r.kind === "DAY" ? r.days.filter((d) => d.trades > 0).map((d) => ({ x: x(d.date), n: d.trades })) : undefined;
  const recent = r.recent_trades ?? [];

  let steps: React.ReactNode;
  if (r.status === "QUEUED") steps = <p className="small" role="status">Waiting to start</p>;
  else if (r.phase === "PRICES") steps = <p className="small" role="status">{r.stop_requested ? "Stopping…" : r.message}</p>;
  else if (r.phase === "REPLAYING") {
    steps = (
      <>
        <p className="small muted">✓ Prices fetched</p>
        <p className="small" role="status">{r.stop_requested ? "Stopping…" : `Replaying day ${r.step_done ?? 0} of ${r.step_total ?? 0}`}</p>
      </>
    );
  } else steps = <p className="small" role="status">{r.stop_requested ? "Stopping…" : "Starting"}</p>;

  const head = r.status === "QUEUED" ? "Waiting to start" : r.phase === "PRICES" ? "Getting prices"
    : r.phase === "REPLAYING" ? (last ? `Replaying · ${shortDate(last.date)}` : "Replaying") : "Starting";

  return (
    <div className="live-run">
      <div className="live-head">
        {r.status === "RUNNING" && <span className="live-dot" aria-hidden="true" />}
        <strong>{head}</strong>
        {r.end_value_cad != null && <span className="live-value">{money(r.end_value_cad, "CAD")}</span>}
      </div>
      <div className="live-kpis">
        <Kpi label="Return so far" cls={tone(r.return_pct)}
          value={r.return_pct == null ? "—" : `${r.gain_cad != null ? `${gain(r.gain_cad)} · ` : ""}${pctPoints(r.return_pct)}`} />
        <Kpi label="Largest drop so far" value={r.largest_drop_pct == null ? "—" : pctPoints(r.largest_drop_pct)} />
        <Kpi label="Trades" value={String(r.trade_count)} />
      </div>
      <progress max={100} value={r.progress} aria-label="Replay progress" className="live-bar" />
      {steps}
      <p className="muted small">{timing(r, Date.now())}</p>
      <LineChart lines={lines} xKind="date" zeroLine yFormat={(v) => pctPoints(String(v))} label="Replay so far"
        xDomain={[Math.min(x(r.start), points[0]?.x ?? Infinity), x(r.end)]} pendingFrom={last ? x(last.date) : undefined} marks={marks} bars={bars}
        emptyText="The graph starts when the first day is replayed" />
      {recent.length > 0 && (
        <>
          <h3 className="small muted">Latest trades</h3>
          <ul className="live-trades">
            {recent.map((t, i) => (
              <li key={i} className="small">
                {`${shortDate(t.date)}  ${t.side === "BUY" ? "Buy" : "Sell"}  ${t.ticker} ${t.shares} sh at ${priceIn(t.price, t.currency)}`}
                {t.side === "SELL" && t.result_pct != null && ` · ${pctPoints(t.result_pct)}`}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
