import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteReplay, getAccounts, getReplay, getReplayDay, getReplayMonth, getReplays, startReplay, stopReplay, type CompareRow, type ReplayRow, type ReplayStocks } from "../api";
import CompareChart from "./CompareChart";
import { day, gain, pctPoints, price, qty } from "../format";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";

const BUSY = new Set(["QUEUED", "RUNNING"]);
const MAX_DAYS = 60;
const MAX_MONTHS = 36;
const STOCK_CHOICES: { value: ReplayStocks; label: string }[] = [
  { value: "STRATEGY", label: "The strategy's stocks" }, { value: "BROADER", label: "A broader list (S&P 500 + TSX 60)" },
];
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

function Trades({ replayId, when, label }: { replayId: number; when: string; label: "day" | "month" }) {
  const q = useQuery({
    queryKey: ["replay-trades", label, replayId, when],
    queryFn: () => (label === "day" ? getReplayDay(replayId, when) : getReplayMonth(replayId, when)),
  });
  if (q.isPending) return <p className="muted small">Loading…</p>;
  if (q.isError) return <p className="error" role="alert">{q.error.message}</p>;
  if (q.data.length === 0) return <p className="muted small">No trades this {label}.</p>;
  return (
    <ul className="plain small" aria-label={label === "month" ? `Trades in ${when}` : `Trades on ${when}`}>
      {q.data.map((t) => (
        <li key={t.id}>
          {label === "month" && t.date ? `${day(t.date)} ` : ""}{t.time ?? (label === "month" ? "" : "—")} {t.side === "BUY" ? "Bought" : "Sold"} {t.ticker} {qty(t.shares)} at {price(t.price, t.currency)}
          {t.pnl != null && ` · ${gain(t.pnl, t.currency)}`}{t.reason && ` · ${t.reason}`}
        </li>
      ))}
    </ul>
  );
}

/** The replay's value line and its buy-and-hold line, drawn by the chart Compare uses. List rows
 * leave the lines out, so they come from the single replay. */
function ReplayChart({ r }: { r: ReplayRow }) {
  const q = useQuery({ queryKey: ["replays", "one", r.id, r.status, r.finished_at], queryFn: () => getReplay(r.id) });
  if (q.isPending) return <p className="muted small">Loading chart…</p>;
  if (q.isError) return <p className="error" role="alert">Could not load the chart: {q.error.message}</p>;
  const line = (account_id: number, name: string, series: { date: string; return_pct: string }[]) =>
    ({ account_id, name, series, strategies: [], auto_trade: true, return_pct: null, max_drawdown_pct: null, invested_pct: null } as unknown as CompareRow);
  const rows = [line(1, "Replay", q.data.series ?? []), line(2, "Buy and hold", q.data.buy_and_hold?.series ?? [])];
  if (rows.every((x) => x.series.length < 2)) return <p className="muted small">No chart yet.</p>;
  return <CompareChart rows={rows} range="ALL" label="Replay and buy and hold, cumulative return" />;
}

function Result({ r }: { r: ReplayRow }) {
  const [open, setOpen] = useState<string | null>(null);
  const invest = r.kind === "INVESTING";
  const bh = r.buy_and_hold;
  return (
    <section aria-label={`Replay ${r.start} to ${r.end}`}>
      <p className="strat-meta"><b>Replay (estimate)</b> · {day(r.start)} to {day(r.end)} · {invest ? `${r.months} months requested` : `${r.days_requested} days requested`} · {STATUS_TEXT[r.status] ?? r.status}</p>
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
      {invest && (r.status === "DONE" || (r.status === "STOPPED" && (r.months_rows ?? []).length > 0)) && (
        <>
          <p className="strat-meta">
            Return {dash(r.return_pct, pctPoints)} · Largest drop {dash(r.largest_drop_pct, pctPoints)}
            {" "}· Buy and hold {dash(bh?.return_pct, pctPoints)} · Largest drop {dash(bh?.largest_drop_pct, pctPoints)}
          </p>
          <p className="strat-meta">
            {r.closed_trades} closed · Win rate {dash(r.win_rate, (v) => `${Math.round(Number(v))}%`)} · Avg win {dash(r.avg_win_pct, pctPoints)}
            · Avg loss {dash(r.avg_loss_pct, pctPoints)} · {dash(r.trades_per_month, (v) => `${v} trades a month`)}
          </p>
          <ReplayChart r={r} />
          <div className="cmp-table-wrap">
            <table className="cmp-table" aria-label="Replay months">
              <thead><tr><th scope="col">Month</th><th scope="col">Buys</th><th scope="col">Result (CAD)</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
              <tbody>
                {(r.months_rows ?? []).flatMap((m) => [
                  <tr key={m.month}>
                    <td>{m.month}</td><td>{m.trades}</td><td>{gain(m.pnl_cad)}</td>
                    <td>
                      <button type="button" className="link" aria-expanded={open === m.month} aria-label={`Trades in ${m.month}`}
                        onClick={() => setOpen(open === m.month ? null : m.month)}><Icon name="chevron" />{open === m.month ? "Hide" : "Trades"}</button>
                    </td>
                  </tr>,
                  open === m.month && <tr key={`${m.month}-t`}><td colSpan={4}><Trades replayId={r.id} when={m.month} label="month" /></td></tr>,
                ])}
              </tbody>
            </table>
          </div>
          <p className="note">Estimate. Dividends are left out of both.</p>
        </>
      )}
      {!invest && (r.status === "DONE" || (r.status === "STOPPED" && r.days.length > 0)) && (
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
                  open === d.date && <tr key={`${d.date}-t`}><td colSpan={4}><Trades replayId={r.id} when={d.date} label="day" /></td></tr>,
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
export default function ReplayPanel({ strategyId, kind, useScan = false }: { strategyId: number; kind: "DAY" | "INVESTING"; useScan?: boolean }) {
  const qc = useQueryClient();
  const [days, setDays] = useState("20");
  const [picked, setPicked] = useState<number | null>(null);
  const [asking, setAsking] = useState(false);
  const [months, setMonths] = useState("6");
  const [cashCad, setCashCad] = useState("25000");
  const [cashUsd, setCashUsd] = useState("25000");
  const [from, setFrom] = useState("");
  const [stocks, setStocks] = useState<ReplayStocks>(kind === "DAY" && useScan ? "BROADER" : "STRATEGY");
  const invest = kind === "INVESTING";
  const daysId = useId();
  const monthsId = useId();
  const cadId = useId();
  const usdId = useId();
  const fromId = useId();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts, enabled: invest });
  const settingsFrom = (accounts.data ?? []).filter((a) => a.kind === "INVESTING");
  const q = useQuery({
    queryKey: ["replays", kind], queryFn: () => getReplays(kind),
    refetchInterval: (query) => ((query.state.data ?? []).some((r) => BUSY.has(r.status)) ? 2000 : false),
  });
  const every = useQuery({
    queryKey: ["replays", "all"], queryFn: () => getReplays(),
    refetchInterval: (query) => ((query.state.data ?? []).some((r) => BUSY.has(r.status)) ? 2000 : false),
  });
  const all = q.data ?? [];
  const mine = all.filter((r) => r.strategy_id === strategyId);
  const anyBusy = (every.data ?? all).some((r) => BUSY.has(r.status));
  const shown = mine.find((r) => r.id === picked) ?? mine[0] ?? null;
  const n = Number(days);
  const daysOk = /^\d+$/.test(days) && n >= 1 && n <= MAX_DAYS;
  const m = Number(months);
  const monthsOk = /^\d+$/.test(months) && m >= 1 && m <= MAX_MONTHS;
  const cashOk = [cashCad, cashUsd].every((c) => c.trim() !== "" && Number(c) >= 0) && Number(cashCad) + Number(cashUsd) > 0;
  const valid = invest ? monthsOk && cashOk : daysOk;
  const start = useMutation({
    mutationFn: () => startReplay(invest
      ? { strategy_id: strategyId, months: m, stocks, cash_cad: Number(cashCad), cash_usd: Number(cashUsd), ...(from ? { account_id: Number(from) } : {}) }
      : { strategy_id: strategyId, days: n, stocks }),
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
            <button type="button" className="primary" disabled={!valid || anyBusy || start.isPending} onClick={() => start.mutate()}>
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
      {invest ? (
        <>
          <label className="fld" htmlFor={monthsId}>Months to replay
            <input id={monthsId} type="number" min="1" max={MAX_MONTHS} value={months} onChange={(e) => setMonths(e.target.value)} /></label>
          <label className="fld" htmlFor={cadId}>Starting cash (CAD)
            <input id={cadId} type="number" min="0" value={cashCad} onChange={(e) => setCashCad(e.target.value)} /></label>
          <label className="fld" htmlFor={usdId}>Starting cash (USD)
            <input id={usdId} type="number" min="0" value={cashUsd} onChange={(e) => setCashUsd(e.target.value)} /></label>
          {settingsFrom.length > 0 && (
            <label className="fld" htmlFor={fromId}>Copy settings from (optional)
              <select id={fromId} value={from} onChange={(e) => setFrom(e.target.value)}>
                <option value="">Default settings</option>
                {settingsFrom.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select></label>
          )}
        </>
      ) : (
        <label className="fld" htmlFor={daysId}>Trading days to replay
          <input id={daysId} type="number" min="1" max={MAX_DAYS} value={days} onChange={(e) => setDays(e.target.value)} /></label>
      )}
      <fieldset className="fld">
        <legend>Stocks to replay</legend>
        {STOCK_CHOICES.map((c) => (
          <label key={c.value} className="radio">
            <input type="radio" name={`replay-stocks-${strategyId}`} checked={stocks === c.value} onChange={() => setStocks(c.value)} />{c.label}
          </label>
        ))}
      </fieldset>
      <p className="note" style={{ minHeight: "2.6em" }}>
        {stocks === "BROADER" && !invest && !useScan ? "Watching about 560 stocks minute by minute takes much longer."
          : stocks === "BROADER" && invest && monthsOk && m > 3 ? "The broader list is today's index members, so it still favours stocks that survived." : ""}
      </p>
      <p className="note" style={{ minHeight: "2.6em" }}>
        {invest && !valid ? `Choose 1 to ${MAX_MONTHS} months and some starting cash.`
          : !invest && !daysOk ? `Choose 1 to ${MAX_DAYS} days.`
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
