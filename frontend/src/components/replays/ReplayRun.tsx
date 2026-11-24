import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, deleteReplay, getDayStrategies, getReplay, type ReplayPoint, type ReplayRow, type StrategyDef } from "../../api";
import { cadWhole, day, pctPoints } from "../../format";
import { describeDayStrategy } from "../../dayStrategyText";
import { describeStrategy } from "../../strategyText";
import Icon from "../Icon";
import LineChart, { type ChartLine } from "../LineChart";
import ReplayTrades from "./ReplayTrades";
import { BUSY, dash, duration, measureRows, settingRows, STATUS_TEXT, stocksText, timing, tone, utcMs } from "./replayText";

const x = (date: string) => Date.parse(`${date.slice(0, 10)}T00:00:00Z`);

function Mode({ mode, onMode }: { mode: "pct" | "cad"; onMode(m: "pct" | "cad"): void }) {
  return (
    <div className="seg inline" role="group" aria-label="Graph shows">
      <button type="button" aria-pressed={mode === "pct"} className={mode === "pct" ? "on" : undefined} onClick={() => onMode("pct")}>% return</button>
      <button type="button" aria-pressed={mode === "cad"} className={mode === "cad" ? "on" : undefined} onClick={() => onMode("cad")}>C$ value</button>
    </div>
  );
}

function Graph({ r }: { r: ReplayRow }) {
  const [mode, setMode] = useState<"pct" | "cad">("pct");
  const invest = r.kind === "INVESTING";
  const pts = (series: ReplayPoint[] | undefined) => (series ?? []).flatMap((p) => {
    const y = mode === "pct" ? p.return_pct : p.value_cad;
    return y == null ? [] : [{ x: x(p.date), y: Number(y) }];
  });
  const lines: ChartLine[] = [{ id: "run", label: "Replay", color: "var(--series-1)", points: pts(r.series) }];
  if (invest && r.buy_and_hold?.series) {
    lines.push({ id: "bh", label: "Buy-and-hold", color: "var(--mute)", dashed: true, points: pts(r.buy_and_hold.series) });
  }
  return (
    <>
      <Mode mode={mode} onMode={setMode} />
      <LineChart lines={lines} xKind="date" zeroLine={mode === "pct"}
        yFormat={mode === "pct" ? (v) => pctPoints(String(v)) : cadWhole}
        label={invest ? "Replay and buy-and-hold" : "Replay"} />
    </>
  );
}

export function Rules({ r }: { r: ReplayRow }) {
  const dayActive = useQuery({ queryKey: ["strategies", "day", "active"], queryFn: () => getDayStrategies(false), enabled: r.kind === "DAY" });
  const dayArchived = useQuery({ queryKey: ["strategies", "day", "archived"], queryFn: () => getDayStrategies(true), enabled: r.kind === "DAY" });
  if (r.kind === "INVESTING") return <>{r.rules ? describeStrategy(r.rules as unknown as StrategyDef) : "—"}</>;
  const s = [...(dayActive.data ?? []), ...(dayArchived.data ?? [])].find((d) => d.id === r.strategy_id);
  return <>{s ? describeDayStrategy(s.definition) : "—"}</>;
}

function Measures({ r }: { r: ReplayRow }) {
  return (
    <table className="cmp-table" aria-label="Measures">
      <tbody>{measureRows(r).map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody>
    </table>
  );
}

function Settings({ r }: { r: ReplayRow }) {
  const rows: [string, React.ReactNode][] = [...settingRows(r), ["Rules", <Rules key="rules" r={r} />]];
  if (r.started_at && r.finished_at) rows.push(["Took", duration(utcMs(r.finished_at) - utcMs(r.started_at))]);
  return (
    <table className="cmp-table" aria-label="Settings">
      <tbody>{rows.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td style={{ whiteSpace: "normal" }}>{v}</td></tr>)}</tbody>
    </table>
  );
}

interface Props { id: number; onDeleted(): void; onRunAgain(r: ReplayRow): void }

/** One replay on the Replays page: numbers, graph, measures, settings and trades. */
export default function ReplayRun({ id, onDeleted, onRunAgain }: Props) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const q = useQuery({
    queryKey: ["replays", "one", id], queryFn: () => getReplay(id), retry: false,
    refetchInterval: (query) => (query.state.data && BUSY.has(query.state.data.status) ? 2000 : false),
  });
  const del = useMutation({ mutationFn: () => deleteReplay(id), onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["replays"] }); onDeleted(); } });

  // When a run we watched finishes, its list row needs the final numbers.
  const was = useRef<string | null>(null);
  const status = q.data?.status ?? null;
  useEffect(() => {
    if (was.current && BUSY.has(was.current) && status === "DONE") void qc.invalidateQueries({ queryKey: ["replays"] });
    was.current = status;
  }, [status, qc]);
  useEffect(() => { was.current = null; setAsking(false); }, [id]);

  if (q.isPending) return <p className="muted">Loading…</p>;
  if (q.isError) {
    return q.error instanceof ApiError && q.error.status === 404
      ? <p className="muted">This replay no longer exists.</p>
      : <p className="error" role="alert">Could not load the replay: {q.error.message}</p>;
  }
  const r = q.data;
  const invest = r.kind === "INVESTING";
  const busy = BUSY.has(r.status);
  const hasResult = r.status === "DONE" || (r.status === "STOPPED" && (invest ? (r.months_rows ?? []).length > 0 : r.days.length > 0));
  const bh = r.buy_and_hold;
  return (
    <section aria-label={`Replay ${r.start} to ${r.end}`}>
      <h2>{r.strategy ?? "Deleted strategy"}</h2>
      <p className="small muted">{day(r.start)} to {day(r.end)} · {stocksText(r)}{r.status !== "DONE" && ` · ${STATUS_TEXT[r.status] ?? r.status}`}</p>
      {busy && (
        <div style={{ minHeight: "4.5em" }}>
          <progress max={100} value={r.progress} aria-label="Replay progress" style={{ width: "100%" }} />
          <p className="muted small" role="status">{r.progress}% · {r.stop_requested ? "Stopping…" : r.message}</p>
          <p className="muted small">{timing(r, Date.now())}</p>
        </div>
      )}
      {r.status === "FAILED" && <p className="error" role="alert">{r.message || "The replay failed."}</p>}
      {r.status === "STOPPED" && <p className="note">{r.message}</p>}
      {hasResult && (
        <>
          <div style={{ display: "flex", gap: 32, flexWrap: "wrap", margin: "8px 0" }}>
            <div><div className={`big ${tone(r.return_pct)}`}>{dash(r.return_pct, pctPoints)}</div><div className="small muted">Replay return</div></div>
            {invest && <div><div className="big">{dash(bh?.return_pct, pctPoints)}</div><div className="small muted">Buy-and-hold</div></div>}
          </div>
          <Graph key={r.id} r={r} />
          <h3>Measures</h3>
          <Measures r={r} />
        </>
      )}
      <h3>Settings</h3>
      <Settings r={r} />
      {hasResult && (<><h3>{invest ? "By month" : "By day"}</h3><ReplayTrades r={r} /></>)}
      {r.source_note && <p className="note">{r.source_note}</p>}
      {invest && r.stocks === "BROADER" && <p className="note">The broader list is today's index members, so it still favours stocks that survived.</p>}
      {hasResult && <p className="note">Estimate.{invest && " Dividends are left out of both sides."}</p>}
      {r.strategy === null && <p className="note">The strategy was deleted.</p>}
      {r.rules_changed && <p className="note">The strategy's rules changed since this run; Run again uses the current rules.</p>}
      {del.isError && <p className="error" role="alert">{del.error.message}</p>}
      {!busy && (
        <p style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
          {asking ? (
            <span className="inline-confirm" role="group" aria-label="Delete replay">
              <span className="small">Delete this replay? Its results and trades are removed for good.</span>
              <button type="button" className="danger" disabled={del.isPending} onClick={() => del.mutate()}><Icon name="trash" />Delete replay</button>
              <button type="button" className="link" onClick={() => setAsking(false)}><Icon name="x" />Cancel</button>
            </span>
          ) : (
            <>
              <button type="button" className="primary" disabled={r.strategy === null} onClick={() => onRunAgain(r)}><Icon name="play" />Run again</button>
              <button type="button" className="danger-link" onClick={() => setAsking(true)}><Icon name="trash" />Delete…</button>
            </>
          )}
        </p>
      )}
    </section>
  );
}
