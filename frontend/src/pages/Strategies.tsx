import { useId, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import {
  archiveStrategy, createStrategy, deleteStrategy, duplicateStrategy, getCompare, getDayCompare, getDayStrategies, getReplays,
  getScorecard, type Scorecard, getStrategiesFull, getWatchlists,
  restoreStrategy, testStrategy, updateStrategy,
  type CompareRow, type DayStrategyRow, type HistoryRange, type PositionsRecord, type ReplayRow, type StrategyDef, type StrategyRow, type Watchlist,
} from "../api";
import DayStrategyForm from "../components/DayStrategyForm";
import ReplayPanel from "../components/ReplayPanel";
import { describeDayStrategy, describeUniverse } from "../dayStrategyText";
import ByClaude from "../components/ByClaude";
import CompareChart from "../components/CompareChart";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { day, gain, money, pctPoints } from "../format";
import { Rules, condBody, newBuy, newSell, operandError, toCondForm, type CondForm } from "../components/ConditionRows";
import { describeStrategy } from "../strategyText";

interface BuilderForm {
  name: string; buy: CondForm[]; sell: CondForm[]; stop: string; allLists: boolean; lists: number[];
}

function fromRow(r: StrategyRow | null, watchlists: Watchlist[]): BuilderForm {
  const known = new Set(watchlists.map((w) => w.id));
  if (!r) return { name: "", buy: [newBuy()], sell: [newSell()], stop: "10", allLists: true, lists: [] };
  return {
    name: r.name, buy: r.definition.buy_all.map(toCondForm), sell: r.definition.sell_any.map(toCondForm),
    stop: String(r.definition.stop_pct), allLists: r.watchlist_ids.length === 0, lists: r.watchlist_ids.filter((id) => known.has(id)), // drop lists deleted since
  };
}

function validate(f: BuilderForm, rules: boolean): string | null {
  if (!f.name.trim()) return "Name is required";
  if (!f.allLists && f.lists.length === 0) return "Pick at least one watchlist, or choose All watchlists";
  if (!rules) return null;
  if (f.buy.length === 0) return "Add at least one buy rule";
  if (f.sell.length === 0) return "Add at least one sell rule";
  for (const c of [...f.buy, ...f.sell]) {
    const e = operandError(c.left) ?? operandError(c.right);
    if (e) return e;
  }
  const stop = Number(f.stop);
  if (f.stop.trim() === "" || !(stop > 0 && stop < 100)) return "Stop % must be between 0 and 100";
  return null;
}

const definitionOf = (f: BuilderForm): StrategyDef => ({
  buy_all: f.buy.map(condBody), sell_any: f.sell.map(condBody), stop_pct: Number(f.stop),
});

function Builder({ row, watchlists, onDone }: { row: StrategyRow | null; watchlists: Watchlist[]; onDone: () => void }) {
  const qc = useQueryClient();
  const locked = row?.locked ?? false;
  const [f, setF] = useState(() => fromRow(row, watchlists));
  const [localError, setLocalError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const watchlist_ids = f.allLists ? [] : f.lists;
      if (!row) return createStrategy({ name: f.name.trim(), definition: definitionOf(f), watchlist_ids });
      if (locked) return updateStrategy(row.id, { name: f.name.trim(), watchlist_ids });
      return updateStrategy(row.id, { name: f.name.trim(), definition: definitionOf(f), watchlist_ids });
    },
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["strategies"] }); onDone(); },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const err = validate(f, !locked);
    setLocalError(err);
    if (!err) save.mutate();
  };
  const toggleList = (id: number) => setF({
    ...f, lists: f.lists.includes(id) ? f.lists.filter((x) => x !== id) : [...f.lists, id],
  });
  const formId = useId();
  return (
    <form id={formId} className="builder" onSubmit={submit}>
      <DrawerActions>
        <button className="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save</button>
      </DrawerActions>
      {localError && <p className="error" role="alert">{localError}</p>}
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
      <label className="fld">Name
        <input type="text" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      {locked ? (
        <p className="note">Rules locked — duplicate to change. You can still rename it and change its stock lists.</p>
      ) : (
        <>
          <Rules title="Buy when all of" prefix="Buy" rows={f.buy} set={(buy) => setF({ ...f, buy })} fresh={newBuy} />
          <p className="muted small">Signals are ranked by how far past the first buy rule the stock is.</p>
          <p className="muted small">Lowest low and Highest high look at the days before today, so “Low &lt; Lowest low 20” is a
            new 20-day low. Days since low counts days since the lowest low within the period (0 = today).
            Volatility % is the yearly price swing implied by daily moves over the period.</p>
          <Rules title="Sell when any of" prefix="Sell" rows={f.sell} set={(sell) => setF({ ...f, sell })} fresh={newSell} />
          <label className="fld">Stop %
            <input type="number" step="any" min="0" max="100" value={f.stop}
              onChange={(e) => setF({ ...f, stop: e.target.value })} /></label>
        </>
      )}
      <div role="group" aria-label="Stocks to scan">
        <h4>Stocks to scan</h4>
        <label className="chk"><input type="checkbox" checked={f.allLists}
          onChange={(e) => setF({ ...f, allLists: e.target.checked })} /> All watchlists</label>
        {!f.allLists && watchlists.map((w) => (
          <label className="chk" key={w.id}>
            <input type="checkbox" checked={f.lists.includes(w.id)} onChange={() => toggleList(w.id)} /> {w.name}
          </label>
        ))}
      </div>
    </form>
  );
}

function TestForm({ row, onDone, live = false }: {
  row: Pick<StrategyRow, "id" | "name" | "active">; onDone: (accountId: number) => void; live?: boolean;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState(row.name);
  const [cash, setCash] = useState("");
  const formId = useId();
  const start = useMutation({
    mutationFn: () => testStrategy(row.id, {
      ...(name.trim() ? { name: name.trim() } : {}), ...(!live && cash.trim() ? { starting_cash_cad: cash.trim() } : {}),
    }),
    onSuccess: async (r) => {
      for (const k of ["compare", "strategies", "accounts", "summary"]) void qc.invalidateQueries({ queryKey: [k] });
      onDone(r.account_id);
    },
  });
  return (
    <form id={formId} onSubmit={(e) => { e.preventDefault(); start.mutate(); }}>
      <DrawerActions>
        <button className="primary" type="submit" form={formId} disabled={start.isPending}>
          <Icon name={live ? "play" : "flask"} />{live ? "Run it live" : "Start test"}</button>
      </DrawerActions>
      {start.isError && <p className="error" role="alert">{start.error.message}</p>}
      <p className="muted small">{live
        ? "Creates a day-trading paper account with C$25,000 and US$25,000 that trades only this strategy automatically."
        : "Creates a paper account that trades only this strategy automatically."}</p>
      {live && !row.active && <p className="note">This strategy is paused. Running it live resumes it.</p>}
      <label className="fld">Account name
        <input aria-label="Account name" value={name} onChange={(e) => setName(e.target.value)} /></label>
      {!live && (
        <label className="fld">Starting cash, CAD
          <input aria-label="Starting cash" type="number" min="0" step="any" value={cash} placeholder="Default"
            onChange={(e) => setCash(e.target.value)} /></label>
      )}
    </form>
  );
}

function statsLine(r: Omit<StrategyRow, "definition">): string {
  const s = r.stats;
  if (s.closed === 0) return "No closed trades yet";
  const parts = [`${s.closed} closed`];
  if (s.win_rate != null) parts.push(`${Math.round(Number(s.win_rate))}% won`);
  if (s.avg_gain_pct != null) parts.push(`avg gain ${pctPoints(s.avg_gain_pct)}`);
  if (s.avg_loss_pct != null) parts.push(`avg loss ${pctPoints(s.avg_loss_pct)}`);
  if (s.realized_cad != null) parts.push(`realized ${gain(s.realized_cad, "CAD")}`);
  return parts.join(" · ");
}

type CardRow = Omit<StrategyRow, "definition">;

function Card({ r, rules, universe, watchlists, onEdit, onTest, testLabel = "Test this strategy", testIcon = "flask", extra }: {
  r: CardRow; rules: string; universe?: string; watchlists: Watchlist[]; onEdit: () => void; onTest: () => void;
  testLabel?: string; testIcon?: "flask" | "play"; extra?: ReactNode;
}) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["strategies"] });
  const act = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: async () => { setAsking(false); await refresh(); },
  });
  const lists = r.watchlist_ids.length === 0 ? "All watchlists"
    : r.watchlist_ids.map((id) => watchlists.find((w) => w.id === id)?.name ?? `List ${id}`).join(", ");
  return (
    <article className="strat" aria-label={r.name}>
      <div className="strat-head">
        <h3>{r.name}{!r.active && !r.archived && <span className="tag"> Paused</span>}
          {r.created_by === "claude" && <> <ByClaude reason={r.reason} /></>}</h3>
        {!r.archived && (
          <button type="button" role="switch" className="switch" aria-checked={r.active} aria-label={`Pause ${r.name}`}
            onClick={() => act.mutate(() => updateStrategy(r.id, { active: !r.active }))}>
            <i aria-hidden="true" /> {r.active ? "Active" : "Paused"}
          </button>
        )}
      </div>
      <p className="strat-rules">{rules}</p>
      {universe && <p className="strat-meta">Markets: {universe}</p>}
      <p className="strat-meta">Stocks: {lists}</p>
      <p className="strat-meta">Accounts: {r.accounts.length ? r.accounts.map((a) => a.name).join(", ") : "none"}</p>
      <p className="strat-meta">{statsLine(r)}{r.open_value_cad != null && ` · open ${money(r.open_value_cad, "CAD")}`}</p>
      {r.locked && !r.archived && <p className="strat-meta">Rules locked — duplicate to change</p>}
      {asking ? (
        <div role="group" aria-label="Delete strategy">
          <p>Delete <b>{r.name}</b>? It has never traded; its signals are removed too.</p>
          <div className="strat-actions">
            <button type="button" className="danger" disabled={act.isPending}
              onClick={() => act.mutate(() => deleteStrategy(r.id))}><Icon name="trash" />Delete {r.name}</button>
            <button type="button" className="link" onClick={() => setAsking(false)}><Icon name="x" />Cancel</button>
          </div>
        </div>
      ) : (
        <div className="strat-actions">
          {r.archived ? (
            <button type="button" className="pill o" onClick={() => act.mutate(() => restoreStrategy(r.id))}><Icon name="restore" />Restore</button>
          ) : (
            <>
              <button type="button" className="pill o" onClick={onEdit}><Icon name="edit" />Edit</button>
              <button type="button" className="link" onClick={() => act.mutate(() => duplicateStrategy(r.id))}><Icon name="copy" />Duplicate</button>
              {extra}
              <button type="button" className="link" onClick={onTest}><Icon name={testIcon} />{testLabel}</button>
              {r.locked
                ? <button type="button" className="link" title="Orders already placed still fill"
                    onClick={() => act.mutate(() => archiveStrategy(r.id))}><Icon name="archive" />Archive</button>
                : <button type="button" className="danger-link" onClick={() => setAsking(true)}><Icon name="trash" />Delete</button>}
            </>
          )}
        </div>
      )}
      {act.isError && <p className="error" role="alert">{act.error.message}</p>}
    </article>
  );
}

const COMPARE_RANGES: { value: HistoryRange; label: string }[] = [
  { value: "1M", label: "1M" }, { value: "3M", label: "3M" }, { value: "1Y", label: "1Y" }, { value: "ALL", label: "All" },
];
const dash = (v: string | null | undefined, f: (v: string) => string) => (v == null ? "—" : f(v));
const COMPARE_COLUMNS = ["Account", "Strategies", "Return", "Largest drop", "Trades", "Win rate", "Avg gain", "Avg loss", "In holdings"];

function CompareTable({ rows, perDay = false }: { rows: CompareRow[]; perDay?: boolean }) {
  const columns = perDay ? [...COMPARE_COLUMNS, "Trades a day"] : COMPARE_COLUMNS;
  return (
    <div className="cmp-table-wrap">
      <table className="cmp-table">
        <thead><tr>{columns.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.account_id}>
              <td>{r.name}</td>
              <td>{r.strategies.length ? r.strategies.join(", ") : "—"}</td>
              <td>{dash(r.return_pct, pctPoints)}</td>
              <td>{dash(r.max_drawdown_pct, pctPoints)}</td>
              <td>{r.stats.closed}</td>
              <td>{dash(r.stats.win_rate, (v) => `${Math.round(Number(v))}%`)}</td>
              <td>{dash(r.stats.avg_gain_pct, pctPoints)}</td>
              <td>{dash(r.stats.avg_loss_pct, pctPoints)}</td>
              <td>{dash(r.invested_pct, (v) => `${Number(v).toFixed(1)}%`)}</td>
              {perDay && <td>{dash(r.trades_per_day, (v) => Number(v).toFixed(1))}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RecordRow({ who, r }: { who: string; r: PositionsRecord }) {
  return (
    <tr>
      <th scope="row">{who}</th>
      <td>{r.closed}</td>
      <td>{dash(r.win_rate, (v) => `${Math.round(Number(v))}%`)}</td>
      <td>{dash(r.avg_gain_pct, pctPoints)}</td>
      <td>{dash(r.avg_loss_pct, pctPoints)}</td>
      <td>{dash(r.realized_cad, (v) => gain(v))}</td>
      <td>{gain(r.open_pnl_cad)}</td>
    </tr>
  );
}

const hasStrategies = (s: Scorecard) => Object.values(s.strategies).some((rows) => rows.length > 0);

/** Claude's own record next to the owner's: manual holdings vs the ones Claude opened, and test strategies. */
function ScorecardBlock() {
  const q = useQuery({ queryKey: ["claude-scorecard"], queryFn: getScorecard });
  return (
    <section aria-label="Claude scorecard">
      <h3>Claude scorecard</h3>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="muted">Could not load the scorecard: {q.error.message}</p>
        : q.data.since === null && !hasStrategies(q.data) ? <p className="muted">No Claude activity yet</p>
        : (
          <>
            {q.data.since !== null && (
              <>
                <p className="strat-meta">Holdings Claude opened, and your manual ones, since {day(q.data.since)} (CAD).</p>
                <div className="cmp-table-wrap">
                  <table className="cmp-table" aria-label="Positions">
                    <thead><tr>{["", "Closed", "Win rate", "Avg gain", "Avg loss", "Realized", "Open P&L"].map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
                    <tbody>
                      <RecordRow who="Claude" r={q.data.positions.claude} />
                      <RecordRow who="You" r={q.data.positions.owner} />
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {q.data.strategies.claude.length > 0 && (<><h4>Strategies Claude created</h4><CompareTable rows={q.data.strategies.claude} /></>)}
            {q.data.strategies.owner.length > 0 && (<><h4>Your strategies</h4><CompareTable rows={q.data.strategies.owner} /></>)}
            {q.data.strategies.mixed.length > 0 && (<><h4>Tests of both your strategies and Claude's</h4><CompareTable rows={q.data.strategies.mixed} /></>)}
          </>
        )}
    </section>
  );
}

function Compare() {
  const [includeAll, setIncludeAll] = useState(false);
  const [range, setRange] = useState<HistoryRange>("ALL");
  const q = useQuery({ queryKey: ["compare", includeAll], queryFn: () => getCompare(includeAll) });
  return (
    <section aria-label="Compare">
      <div className="cmp-head">
        <h2>Compare</h2>
        <label className="cmp-all">
          <input type="checkbox" checked={includeAll} onChange={(e) => setIncludeAll(e.target.checked)} />
          Include all accounts
        </label>
      </div>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load the comparison: {q.error.message}</p>
        : q.data.length === 0 ? (
          <p className="muted">No strategy tests yet. Use Test this strategy on a strategy to start one.</p>
        ) : (
          <>
            <div className="chart-head">
              <div className="tabs" role="group" aria-label="Compare range">
                {COMPARE_RANGES.map((r) => (
                  <button key={r.value} type="button" aria-pressed={r.value === range}
                    className={r.value === range ? "on" : undefined} onClick={() => setRange(r.value)}>{r.label}</button>
                ))}
              </div>
            </div>
            <CompareChart rows={q.data} range={range} />
            <CompareTable rows={q.data} />
            <p className="strat-meta">Table figures are since each account started.</p>
          </>
        )}
      <ScorecardBlock />
    </section>
  );
}

/** Live day-trading accounts, apart from the investing comparison. */
function DayCompare() {
  const [includeAll, setIncludeAll] = useState(false);
  const [range, setRange] = useState<HistoryRange>("ALL");
  const q = useQuery({ queryKey: ["compare", "day", includeAll], queryFn: () => getDayCompare(includeAll) });
  return (
    <section aria-label="Day trading comparison">
      <div className="cmp-head">
        <h2>Day trading</h2>
        <label className="cmp-all">
          <input type="checkbox" checked={includeAll} onChange={(e) => setIncludeAll(e.target.checked)} />
          Include all accounts
        </label>
      </div>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load the comparison: {q.error.message}</p>
        : q.data.length === 0 ? <p className="muted">No day-trading accounts yet. Use Run it live on a day strategy to start one.</p>
        : (
          <>
            <div className="chart-head">
              <div className="tabs" role="group" aria-label="Day compare range">
                {COMPARE_RANGES.map((r) => (
                  <button key={r.value} type="button" aria-pressed={r.value === range}
                    className={r.value === range ? "on" : undefined} onClick={() => setRange(r.value)}>{r.label}</button>
                ))}
              </div>
            </div>
            <CompareChart rows={q.data} range={range} />
            <CompareTable rows={q.data} perDay />
            <p className="strat-meta">Table figures are since each account started.</p>
          </>
        )}
    </section>
  );
}

const REPLAY_STATUS: Record<string, string> = { QUEUED: "Waiting", RUNNING: "Running", DONE: "Done", FAILED: "Failed", STOPPED: "Stopped" };

/** Replays are estimates from past prices, so they sit apart from live results. */
function ReplayList({ kind }: { kind: "DAY" | "INVESTING" }) {
  const q = useQuery({
    queryKey: ["replays", kind], queryFn: () => getReplays(kind),
    refetchInterval: (query) => ((query.state.data ?? []).some((r) => r.status === "QUEUED" || r.status === "RUNNING") ? 5000 : false),
  });
  const rows: ReplayRow[] = q.data ?? [];
  const invest = kind === "INVESTING";
  return (
    <section aria-label="Replays">
      <h3>Replays (estimates)</h3>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load replays: {q.error.message}</p>
        : rows.length === 0 ? <p className="muted">{invest ? "No replays yet. Use Replay on an investing strategy." : "No replays yet. Use Replay recent days on a day strategy."}</p>
        : (
          <>
            <p className="strat-meta">Replays rebuild past days from stored prices. They are estimates and are not included in the live comparison above.</p>
            <div className="cmp-table-wrap">
              <table className="cmp-table" aria-label="Replays">
                <thead><tr>{(invest ? ["Replay (estimate)", "Strategy", "Months", "Stocks", "Status", "Return", "Buy and hold", "Largest drop", "Win rate"]
                  : ["Replay (estimate)", "Strategy", "Days", "Status", "Return", "Largest drop", "Win rate", "Trades a day"])
                  .map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td>{day(r.start)} to {day(r.end)}</td>
                      <td>{r.strategy ?? "—"}</td>
                      {invest ? (
                        <>
                          <td>{r.months}</td>
                          <td>{r.stocks === "BROADER" ? "Broader list" : "Strategy's stocks"}</td>
                          <td>{REPLAY_STATUS[r.status] ?? r.status}</td>
                          <td>{dash(r.return_pct, pctPoints)}</td>
                          <td>{dash(r.buy_and_hold?.return_pct, pctPoints)}</td>
                          <td>{dash(r.largest_drop_pct, pctPoints)}</td>
                          <td>{dash(r.win_rate, (v) => `${Math.round(Number(v))}%`)}</td>
                        </>
                      ) : (
                        <>
                          <td>{r.days_requested}</td>
                          <td>{REPLAY_STATUS[r.status] ?? r.status}</td>
                          <td>{dash(r.return_pct, pctPoints)}</td>
                          <td>{dash(r.largest_drop_pct, pctPoints)}</td>
                          <td>{dash(r.win_rate, (v) => `${Math.round(Number(v))}%`)}</td>
                          <td>{dash(r.trades_per_day, (v) => Number(v).toFixed(1))}</td>
                        </>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {[...new Set(rows.map((r) => r.source_note).filter(Boolean))].map((n) => <p key={n} className="strat-meta">{n}</p>)}
          </>
        )}
    </section>
  );
}

type Tab = "investing" | "day";
const TAB_KEY = "strategies.tab";
function readTab(): Tab {
  try { return localStorage.getItem(TAB_KEY) === "day" ? "day" : "investing"; } catch { return "investing"; }
}

export default function Strategies() {
  const navigate = useNavigate();
  const [tab, setTabState] = useState<Tab>(readTab);
  const setTab = (t: Tab) => {
    setTabState(t);
    try { localStorage.setItem(TAB_KEY, t); } catch { /* storage unavailable */ }
  };
  const [archived, setArchived] = useState(false);
  const [editing, setEditing] = useState<StrategyRow | DayStrategyRow | "new" | null>(null);
  const [testing, setTesting] = useState<StrategyRow | null>(null);
  const [live, setLive] = useState<DayStrategyRow | null>(null);
  const [replaying, setReplaying] = useState<DayStrategyRow | StrategyRow | null>(null);
  const isDay = tab === "day";
  const list = useQuery({
    queryKey: ["strategies", archived ? "archived" : "active"], queryFn: () => getStrategiesFull(archived), enabled: !isDay,
  });
  const dayList = useQuery({
    queryKey: ["strategies", "day", archived ? "archived" : "active"], queryFn: () => getDayStrategies(archived), enabled: isDay,
  });
  const wl = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const watchlists = wl.data ?? [];
  const cur = isDay ? dayList : list;
  const empty = archived ? "No archived strategies." : "No strategies yet.";
  return (
    <div>
      <PageHeader title="Strategies" sub="Rules that find buy and sell signals, and can trade automatically in a paper account.">
        <button type="button" className={archived ? "ghost on" : "ghost"} aria-pressed={archived}
          onClick={() => setArchived(!archived)}><Icon name="archive" />Archived</button>
        <button type="button" className="primary" onClick={() => setEditing("new")}><Icon name="plus" />New strategy</button>
      </PageHeader>
      <div className="tabs" role="group" aria-label="Kind of strategy">
        <button type="button" aria-pressed={!isDay} className={!isDay ? "on" : undefined} onClick={() => setTab("investing")}>Investing</button>
        <button type="button" aria-pressed={isDay} className={isDay ? "on" : undefined} onClick={() => setTab("day")}>Day trading</button>
      </div>
      {cur.isPending ? <p className="muted">Loading…</p>
        : cur.isError ? <p className="error" role="alert">Could not load strategies: {cur.error.message}</p>
        : cur.data.length === 0 ? <p className="muted">{empty}</p>
        : [!archived && <p key="note" className="strat-meta">Pausing or archiving stops new buy signals. Orders already placed still fill.</p>,
          ...(isDay ? (dayList.data ?? []).map((r) => (
            <Card key={r.id} r={r} rules={r.rules_text ?? describeDayStrategy(r.definition)} universe={describeUniverse(r.definition)}
              watchlists={watchlists} onEdit={() => setEditing(r)} onTest={() => setLive(r)} testLabel="Run it live" testIcon="play"
              extra={<button type="button" className="link" onClick={() => setReplaying(r)}><Icon name="refresh" />Replay recent days</button>} />
          )) : (list.data ?? []).map((r) => (
            <Card key={r.id} r={r} rules={describeStrategy(r.definition)} watchlists={watchlists}
              onEdit={() => setEditing(r)} onTest={() => setTesting(r)}
              extra={<button type="button" className="link" onClick={() => setReplaying(r)}><Icon name="refresh" />Replay</button>} />
          )))]}
      {isDay ? <><DayCompare /><ReplayList kind="DAY" /></> : <><Compare /><ReplayList kind="INVESTING" /></>}
      {editing && (
        <Drawer title={editing === "new" ? "New strategy" : "Edit strategy"} onClose={() => setEditing(null)}>
          {isDay
            ? <DayStrategyForm row={editing === "new" ? null : (editing as DayStrategyRow)} watchlists={watchlists} onDone={() => setEditing(null)} />
            : <Builder row={editing === "new" ? null : (editing as StrategyRow)} watchlists={watchlists} onDone={() => setEditing(null)} />}
        </Drawer>
      )}
      {testing && (
        <Drawer title="Test this strategy" onClose={() => setTesting(null)}>
          <TestForm row={testing} onDone={() => setTesting(null)} />
        </Drawer>
      )}
      {live && (
        <Drawer title="Run it live" onClose={() => setLive(null)}>
          <TestForm row={live} live onDone={(id) => { setLive(null); navigate(`/day/${id}`); }} />
        </Drawer>
      )}
      {replaying && (
        <Drawer title={`Replay ${replaying.name}`} onClose={() => setReplaying(null)}>
          <ReplayPanel strategyId={replaying.id} kind={replaying.kind === "DAY" ? "DAY" : "INVESTING"}
            useScan={replaying.kind === "DAY" && (replaying as DayStrategyRow).definition.use_scan} />
        </Drawer>
      )}
    </div>
  );
}
