import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteReplay, getReplayDay, getReplays, startReplay, stopReplay, type ReplayRow } from "../api";
import { day, gain, pctPoints, price, qty } from "../format";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";

const BUSY = new Set(["QUEUED", "RUNNING"]);
const MAX_DAYS = 60;
const dash = (v: string | null | undefined, f: (v: string) => string) => (v == null ? "—" : f(v));
const STATUS_TEXT: Record<string, string> = { QUEUED: "Waiting", RUNNING: "Running", DONE: "Done", FAILED: "Failed", STOPPED: "Stopped" };

/** The API's timestamps are UTC without a zone. */
const utcMs = (iso: string) => Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);

/** "under a minute", "4 min", "1 h 5 min". */
export function duration(ms: number): string {
  const min = Math.round(ms / 60000);
  if (min < 1) return "under a minute";
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`;
}

/** Time running so far and, once the current step has counted something, its time left. */
export function timing(r: ReplayRow, now: number): string {
  const parts: string[] = [];
  if (r.started_at) parts.push(`running for ${duration(now - utcMs(r.started_at))}`);
  const { step_done: done, step_total: total, step_started_at: since } = r;
  if (done && total && since && done < total) {
    parts.push(`about ${duration(((now - utcMs(since)) / done) * (total - done))} left in this step`);
  }
  const text = parts.join(" · ");
  return text && text[0].toUpperCase() + text.slice(1);
}

function DayTrades({ replayId, date }: { replayId: number; date: string }) {
  const q = useQuery({ queryKey: ["replay-day", replayId, date], queryFn: () => getReplayDay(replayId, date) });
  if (q.isPending) return <p className="muted small">Loading…</p>;
  if (q.isError) return <p className="error" role="alert">{q.error.message}</p>;
  if (q.data.length === 0) return <p className="muted small">No trades this day.</p>;
  return (
    <ul className="plain small" aria-label={`Trades on ${date}`}>
      {q.data.map((t) => (
        <li key={t.id}>
          {t.time ?? "—"} {t.side === "BUY" ? "Bought" : "Sold"} {t.ticker} {qty(t.shares)} at {price(t.price, t.currency)}
          {t.pnl != null && ` · ${gain(t.pnl, t.currency)}`}{t.reason && ` · ${t.reason}`}
        </li>
      ))}
    </ul>
  );
}

function Result({ r }: { r: ReplayRow }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section aria-label={`Replay ${r.start} to ${r.end}`}>
      <p className="strat-meta"><b>Replay (estimate)</b> · {day(r.start)} to {day(r.end)} · {r.days_requested} days requested · {STATUS_TEXT[r.status] ?? r.status}</p>
      {r.source_note && <p className="note">{r.source_note}</p>}
      {/* Fixed-height status area so nothing jumps while the replay moves from running to done. */}
      {BUSY.has(r.status) && (
        <div style={{ minHeight: "4.5em" }}>
          <progress max={100} value={r.progress} aria-label="Replay progress" style={{ width: "100%" }} />
          <p className="muted small" role="status">{r.progress}% · {r.stop_requested ? "Stopping…" : r.message}</p>
          <p className="muted small">{timing(r, Date.now())}</p>
        </div>
      )}
      {r.status === "FAILED" && <p className="error" role="alert">{r.message || "The replay failed."}</p>}
      {r.status === "STOPPED" && <p className="note">{r.message}</p>}
      {(r.status === "DONE" || (r.status === "STOPPED" && r.days.length > 0)) && (
        <>
          <p className="strat-meta">
            Return {dash(r.return_pct, pctPoints)} · Largest drop {dash(r.largest_drop_pct, pctPoints)} · {r.closed_trades} closed
            · Win rate {dash(r.win_rate, (v) => `${Math.round(Number(v))}%`)} · Avg win {dash(r.avg_win_pct, pctPoints)}
            · Avg loss {dash(r.avg_loss_pct, pctPoints)} · {dash(r.trades_per_day, (v) => `${v} trades a day`)}
          </p>
          <div className="cmp-table-wrap">
            <table className="cmp-table" aria-label="Replay days">
              <thead><tr><th scope="col">Day</th><th scope="col">Trades</th><th scope="col">Result (CAD)</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
              <tbody>
                {r.days.flatMap((d) => [
                  <tr key={d.date}>
                    <td>{day(d.date)}</td><td>{d.trades}</td><td>{gain(d.pnl_cad)}</td>
                    <td>
                      <button type="button" className="link" aria-expanded={open === d.date} aria-label={`Trades on ${d.date}`}
                        onClick={() => setOpen(open === d.date ? null : d.date)}><Icon name="chevron" />{open === d.date ? "Hide" : "Trades"}</button>
                    </td>
                  </tr>,
                  open === d.date && <tr key={`${d.date}-t`}><td colSpan={4}><DayTrades replayId={r.id} date={d.date} /></td></tr>,
                ])}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

/** Replays of one strategy: start one, watch its progress, read the results and the trades of each day. */
export default function ReplayPanel({ strategyId }: { strategyId: number }) {
  const qc = useQueryClient();
  const [days, setDays] = useState("20");
  const [picked, setPicked] = useState<number | null>(null);
  const [asking, setAsking] = useState(false);
  const daysId = useId();
  const q = useQuery({
    queryKey: ["replays"], queryFn: getReplays,
    refetchInterval: (query) => ((query.state.data ?? []).some((r) => BUSY.has(r.status)) ? 2000 : false),
  });
  const all = q.data ?? [];
  const mine = all.filter((r) => r.strategy_id === strategyId);
  const anyBusy = all.some((r) => BUSY.has(r.status));
  const shown = mine.find((r) => r.id === picked) ?? mine[0] ?? null;
  const n = Number(days);
  const daysOk = /^\d+$/.test(days) && n >= 1 && n <= MAX_DAYS;
  const start = useMutation({
    mutationFn: () => startReplay(strategyId, n),
    onSuccess: async (r) => { setPicked(r.id); await qc.invalidateQueries({ queryKey: ["replays"] }); },
  });
  const stop = useMutation({
    mutationFn: (id: number) => stopReplay(id),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["replays"] }); },
  });
  const del = useMutation({
    mutationFn: (id: number) => deleteReplay(id),
    onSuccess: async () => { setAsking(false); setPicked(null); await qc.invalidateQueries({ queryKey: ["replays"] }); },
  });
  return (
    <div>
      <DrawerActions>
        {asking && shown ? (
          <span className="inline-confirm" role="group" aria-label="Delete replay">
            <span className="small">Delete this replay? Its results and trades are removed for good.</span>
            <button type="button" className="danger" disabled={del.isPending} onClick={() => del.mutate(shown.id)}><Icon name="trash" />Delete replay</button>
            <button type="button" className="link" onClick={() => setAsking(false)}><Icon name="x" />Cancel</button>
          </span>
        ) : (
          <>
            <button type="button" className="primary" disabled={!daysOk || anyBusy || start.isPending} onClick={() => start.mutate()}>
              <Icon name="play" />Start replay</button>
            {shown && BUSY.has(shown.status) && (
              <button type="button" disabled={shown.stop_requested || stop.isPending} onClick={() => stop.mutate(shown.id)}>
                <Icon name="stop" />{shown.stop_requested ? "Stopping…" : "Stop replay"}</button>
            )}
            {shown && !BUSY.has(shown.status) && (
              <button type="button" className="danger-link" onClick={() => setAsking(true)}><Icon name="trash" />Delete replay…</button>
            )}
          </>
        )}
      </DrawerActions>
      {start.isError && <p className="error" role="alert">{start.error.message}</p>}
      {del.isError && <p className="error" role="alert">{del.error.message}</p>}
      {stop.isError && <p className="error" role="alert">{stop.error.message}</p>}
      <label className="fld" htmlFor={daysId}>Trading days to replay
        <input id={daysId} type="number" min="1" max={MAX_DAYS} value={days} onChange={(e) => setDays(e.target.value)} /></label>
      <p className="note" style={{ minHeight: "2.6em" }}>
        {!daysOk ? `Choose 1 to ${MAX_DAYS} days.`
          : anyBusy ? "A replay is already running; one runs at a time."
          : "A replay gets its prices first, then replays them; prices already stored are reused. Results are estimates, not what live trading would have done."}
      </p>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load replays: {q.error.message}</p>
        : mine.length === 0 ? <p className="muted">No replays of this strategy yet.</p>
        : (
          <>
            <ul className="plain" aria-label="Replays of this strategy">
              {mine.map((r) => (
                <li key={r.id}>
                  <button type="button" className={r.id === shown?.id ? "link on" : "link"} aria-pressed={r.id === shown?.id}
                    onClick={() => { setPicked(r.id); setAsking(false); }}>
                    {day(r.start)} to {day(r.end)} · {STATUS_TEXT[r.status] ?? r.status}{r.status === "DONE" && r.return_pct != null && ` · ${pctPoints(r.return_pct)}`}
                  </button>
                </li>
              ))}
            </ul>
            {shown && <Result r={shown} />}
          </>
        )}
    </div>
  );
}
