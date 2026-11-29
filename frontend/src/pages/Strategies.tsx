import { useId, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import {
  archiveStrategy, createStrategy, deleteStrategy, duplicateStrategy, getCompare, getDayCompare, getDayStrategies,
  getReplays, getScorecard, type Scorecard, getStrategiesFull,
  restoreStrategy, testStrategy, updateStrategy,
  type CompareRow, type DayStrategyRow, type ReplayRow, type Direction, type HistoryRange, type PositionsRecord, type StrategyDef, type StrategyAccount, type StrategyRow,
} from "../api";
import DayStrategyForm from "../components/DayStrategyForm";
import { describeDayStrategy, describeUniverse } from "../dayStrategyText";
import ByClaude from "../components/ByClaude";
import SinglePick from "../components/SinglePick";
import { Button, Empty, FilterBar, OverflowMenu, SectionHead, Seg, Tabs, Tag, type MenuItem } from "../components/ui";
import CompareChart from "../components/CompareChart";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { day, gain, money, pctPoints } from "../format";
import { Rules, condBody, newBuy, newSell, operandError, toCondForm, type CondForm } from "../components/ConditionRows";
import { strategyRules } from "../strategyText";

interface BuilderForm {
  name: string; buy: CondForm[]; sell: CondForm[]; stop: string; direction: Direction;
}

function fromRow(r: StrategyRow | null): BuilderForm {
  if (!r) return { name: "", buy: [newBuy()], sell: [newSell()], stop: "10", direction: "LONG" };
  return {
    name: r.name, buy: r.definition.buy_all.map(toCondForm), sell: r.definition.sell_any.map(toCondForm),
    stop: String(r.definition.stop_pct), direction: r.definition.direction ?? "LONG",
  };
}

function validate(f: BuilderForm, rules: boolean): string | null {
  if (!f.name.trim()) return "Name is required";
  if (!rules) return null;
  const [enter, leave] = f.direction === "SHORT" ? ["short", "cover"] : ["buy", "sell"];
  if (f.buy.length === 0) return `Add at least one ${enter} rule`;
  if (f.sell.length === 0) return `Add at least one ${leave} rule`;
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
  ...(f.direction === "SHORT" ? { direction: "SHORT" as const } : {}),
});

function Builder({ row, onDone }: { row: StrategyRow | null; onDone: () => void }) {
  const qc = useQueryClient();
  const locked = row?.locked ?? false;
  const [f, setF] = useState(() => fromRow(row));
  const [localError, setLocalError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      if (!row) return createStrategy({ name: f.name.trim(), definition: definitionOf(f) });
      if (locked) return updateStrategy(row.id, { name: f.name.trim() });
      return updateStrategy(row.id, { name: f.name.trim(), definition: definitionOf(f) });
    },
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["strategies"] }); onDone(); },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const err = validate(f, !locked);
    setLocalError(err);
    if (!err) save.mutate();
  };
  const formId = useId();
  const short = f.direction === "SHORT";
  return (
    <form id={formId} className="builder" onSubmit={submit}>
      <DrawerActions>
        <Button kind="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save</Button>
      </DrawerActions>
      {localError && <p className="error" role="alert">{localError}</p>}
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
      <label className="fld">Name
        <input type="text" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      <div className="fld">
        <span>Direction</span>
        <Seg label="Direction" value={f.direction} onChange={(direction) => setF({ ...f, direction })} disabled={locked}
          options={[{ value: "LONG", label: "Long" }, { value: "SHORT", label: "Short" }]} />
      </div>
      {locked ? (
        <p className="note">Rules locked — duplicate to change. You can still rename it.</p>
      ) : (
        <>
          <Rules title={short ? "Short when all of" : "Buy when all of"} prefix={short ? "Short" : "Buy"} rows={f.buy}
            set={(buy) => setF({ ...f, buy })} fresh={newBuy} />
          <p className="muted small">Signals are ranked by how far past the first {short ? "short" : "buy"} rule the stock is.</p>
          <p className="muted small">Lowest low and Highest high look at the days before today, so “Low &lt; Lowest low 20” is a
            new 20-day low. Days since low counts days since the lowest low within the period (0 = today).
            Volatility % is the yearly price swing implied by daily moves over the period.</p>
          <Rules title={short ? "Cover when any of" : "Sell when any of"} prefix={short ? "Cover" : "Sell"} rows={f.sell}
            set={(sell) => setF({ ...f, sell })} fresh={newSell} />
          <label className="fld">{short ? "Stop % above entry" : "Stop %"}
            <input type="number" step="any" min="0" max="100" value={f.stop} aria-label={short ? "Stop above entry" : "Stop %"}
              onChange={(e) => setF({ ...f, stop: e.target.value })} /></label>
        </>
      )}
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
        <Button kind="primary" type="submit" form={formId} disabled={start.isPending}>
          <Icon name={live ? "play" : "flask"} />{live ? "Run it live" : "Start test"}</Button>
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

type CardRow = Omit<StrategyRow, "definition">;

/** "Main · 24 stocks + scan": what the account can buy, counts only. */
const accountText = (a: StrategyAccount) => `${a.name} · ${a.stocks} stocks${a.scan_on ? " + scan" : ""}`;

/** A day strategy's one-line text as labelled rules: "Buy when X · Stop at Y" becomes Buy X, Stop at Y. */
function dayRules(text: string): [string, string][] {
  return text.split(" · ").map((part): [string, string] => {
    if (part.startsWith("Short when ")) return ["Short", part.slice(11)];
    if (part.startsWith("Cover when ")) return ["Cover", part.slice(11)];
    if (part.startsWith("Buy when ")) return ["Buy", part.slice(9)];
    if (part.startsWith("Sell when ")) return ["Sell", part.slice(10)];
    if (part.startsWith("Stop ")) return ["Stop", part.slice(5)];
    if (part.startsWith("Target ")) return ["Target", part.slice(7)];
    return ["Window", part];
  });
}

/** The latest finished replay of a strategy. */
type Replayed = { months: number | null; ret: string | null; bh: string | null };

const replayMonths = (r: ReplayRow) =>
  r.months ?? Math.max(1, Math.round((Date.parse(r.end) - Date.parse(r.start)) / (30.4 * 86_400_000)));

function latestReplays(rows: ReplayRow[] | undefined): Map<number, Replayed> {
  const out = new Map<number, ReplayRow>();
  for (const r of rows ?? []) {
    if (r.status !== "DONE" || r.return_pct == null) continue;
    const have = out.get(r.strategy_id);
    if (!have || r.id > have.id) out.set(r.strategy_id, r);
  }
  return new Map([...out].map(([id, r]) => [id, { months: replayMonths(r), ret: r.return_pct, bh: r.buy_and_hold?.return_pct ?? null }]));
}

const tone = (v: string | null) => (v == null ? "" : Number(v) < 0 ? " dn" : " up");

function Card({ r, direction, rules, universe, replay, onEdit, onTest, onReplay, testLabel = "Test in a new account", replayLabel = "Replay" }: {
  r: CardRow; direction?: Direction; rules: [string, string][]; universe?: string; replay?: Replayed; onEdit: () => void; onTest: () => void;
  onReplay: () => void; testLabel?: string; replayLabel?: string;
}) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["strategies"] });
  const act = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: async () => { setAsking(false); await refresh(); },
  });
  const duplicate = () => act.mutate(() => duplicateStrategy(r.id));
  const items: (MenuItem | "sep")[] = r.archived
    ? [{ label: "Restore", icon: "restore", onSelect: () => act.mutate(() => restoreStrategy(r.id)) }]
    : [
      r.locked ? { label: "Rename", icon: "edit", onSelect: onEdit } : { label: "Edit rules", icon: "edit", onSelect: onEdit },
      { label: r.locked ? "Duplicate to change" : "Duplicate", icon: "copy", onSelect: duplicate },
      { label: testLabel, icon: testLabel === "Run it live" ? "play" : "flask", onSelect: onTest },
      "sep",
      { label: "Archive", icon: "archive", onSelect: () => act.mutate(() => archiveStrategy(r.id)) },
      ...(r.locked ? [] : [{ label: "Delete…", icon: "trash" as const, danger: true, onSelect: () => setAsking(true) }]),
    ];
  const traded = r.locked || r.stats.closed > 0 || Number(r.open_value_cad ?? 0) > 0;
  return (
    <article className={r.accounts.length || r.archived ? "strat-card" : "strat-card unused"} aria-label={r.name}>
      <div className="top">
        <h3>{r.name}{r.created_by === "claude" && <ByClaude reason={r.reason} />}</h3>
        <Tag tone={direction === "SHORT" ? "down" : "up"}>{direction === "SHORT" ? "Short" : "Long"}</Tag>
        {!r.archived && (
          <button type="button" role="switch" className="switch" aria-checked={r.active} aria-label={`Pause ${r.name}`}
            onClick={() => act.mutate(() => updateStrategy(r.id, { active: !r.active }))}>
            <i aria-hidden="true" /> {r.active ? "Active" : "Paused"}
          </button>
        )}
        <OverflowMenu label={`More for ${r.name}`} items={items} />
      </div>
      <div className="rules">
        {universe && <div><span>Markets</span>{universe}</div>}
        {rules.map(([k, v]) => <div key={k}><span>{k}</span>{v}</div>)}
      </div>
      <div className="chips">
        {r.accounts.length
          ? r.accounts.map((a) => <Tag key={a.id} tone="line">{accountText(a)}</Tag>)
          : !r.archived && <Tag tone="warn">Not assigned to an account</Tag>}
        {r.locked && !r.archived && <Tag tone="warn">Rules locked</Tag>}
      </div>
      {asking && (
        <div role="group" aria-label="Delete strategy" className="strat-ask">
          <p>Delete <b>{r.name}</b>? It has never traded; its signals are removed too.</p>
          <div className="acts">
            <Button kind="danger" size="sm" icon="trash" disabled={act.isPending}
              onClick={() => act.mutate(() => deleteStrategy(r.id))}>Delete {r.name}</Button>
            <Button kind="quiet" size="sm" icon="x" onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </div>
      )}
      <div className="foot">
        {replay && !traded ? (
          <>
            <span>Replay {replay.months} mo <span className={`num${tone(replay.ret)}`}>{pctPoints(replay.ret!)}</span></span>
            {replay.bh != null && <span>vs buy-and-hold <span className="num">{pctPoints(replay.bh)}</span></span>}
          </>
        ) : (
          <>
            <span>Open <span className="num">{money(r.open_value_cad ?? "0", "CAD")}</span></span>
            <span>Closed trades <span className="num">{r.stats.closed}</span></span>
            {r.stats.win_rate != null && <span>Won <span className="num">{Math.round(Number(r.stats.win_rate))}%</span></span>}
          </>
        )}
        {!r.archived && <Button kind="secondary" size="sm" icon="refresh" className="push" onClick={onReplay}>{replayLabel}</Button>}
      </div>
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
    <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr>{columns.map((c, i) => <th key={c} scope="col" className={i >= 2 ? "n" : undefined}>{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.account_id}>
              <td>{r.name}</td>
              <td>{r.strategies.length ? r.strategies.join(", ") : "—"}</td>
              <td className="n">{dash(r.return_pct, pctPoints)}</td>
              <td className="n">{dash(r.max_drawdown_pct, pctPoints)}</td>
              <td className="n">{r.stats.closed}</td>
              <td className="n">{dash(r.stats.win_rate, (v) => `${Math.round(Number(v))}%`)}</td>
              <td className="n">{dash(r.stats.avg_gain_pct, pctPoints)}</td>
              <td className="n">{dash(r.stats.avg_loss_pct, pctPoints)}</td>
              <td className="n">{dash(r.invested_pct, (v) => `${Number(v).toFixed(1)}%`)}</td>
              {perDay && <td className="n">{dash(r.trades_per_day, (v) => Number(v).toFixed(1))}</td>}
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
      <td className="n">{r.closed}</td>
      <td className="n">{dash(r.win_rate, (v) => `${Math.round(Number(v))}%`)}</td>
      <td className="n">{dash(r.avg_gain_pct, pctPoints)}</td>
      <td className="n">{dash(r.avg_loss_pct, pctPoints)}</td>
      <td className="n">{dash(r.realized_cad, (v) => gain(v))}</td>
      <td className="n">{gain(r.open_pnl_cad)}</td>
    </tr>
  );
}

const hasStrategies = (s: Scorecard) => Object.values(s.strategies).some((rows) => rows.length > 0);

/** Claude's own record next to the owner's: manual holdings vs the ones Claude opened, and test strategies. */
function ScorecardBlock() {
  const q = useQuery({ queryKey: ["claude-scorecard"], queryFn: getScorecard });
  return (
    <section aria-label="Claude scorecard">
      <SectionHead title="Claude scorecard" />
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="muted">Could not load the scorecard: {q.error.message}</p>
        : q.data.since === null && !hasStrategies(q.data) ? <p className="muted">No Claude activity yet</p>
        : (
          <>
            {q.data.since !== null && (
              <>
                <p className="muted small">Holdings Claude opened, and your manual ones, since {day(q.data.since)} (CAD).</p>
                <div className="tbl-wrap">
                  <table className="tbl" aria-label="Positions">
                    <thead><tr>{["", "Closed", "Win rate", "Avg gain", "Avg loss", "Realized", "Open P&L"].map((c, i) => <th key={c} scope="col" className={i ? "n" : undefined}>{c}</th>)}</tr></thead>
                    <tbody>
                      <RecordRow who="Claude" r={q.data.positions.claude} />
                      <RecordRow who="You" r={q.data.positions.owner} />
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {q.data.strategies.claude.length > 0 && (<><h4 className="sub-head">Strategies Claude created</h4><CompareTable rows={q.data.strategies.claude} /></>)}
            {q.data.strategies.owner.length > 0 && (<><h4 className="sub-head">Your strategies</h4><CompareTable rows={q.data.strategies.owner} /></>)}
            {q.data.strategies.mixed.length > 0 && (<><h4 className="sub-head">Tests of both your strategies and Claude's</h4><CompareTable rows={q.data.strategies.mixed} /></>)}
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
      <SectionHead title="Compare">
        <label className="cmp-all">
          <input type="checkbox" checked={includeAll} onChange={(e) => setIncludeAll(e.target.checked)} />
          Include all accounts
        </label>
      </SectionHead>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load the comparison: {q.error.message}</p>
        : q.data.length === 0 ? (
          <p className="muted">No strategy tests yet. Use Test in a new account on a strategy to start one.</p>
        ) : (
          <>
            <div className="chart-head"><Seg label="Compare range" value={range} options={COMPARE_RANGES} onChange={setRange} /></div>
            <CompareChart rows={q.data} range={range} />
            <CompareTable rows={q.data} />
            <p className="muted small">Table figures are since each account started.</p>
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
      <SectionHead title="Day trading">
        <label className="cmp-all">
          <input type="checkbox" checked={includeAll} onChange={(e) => setIncludeAll(e.target.checked)} />
          Include all accounts
        </label>
      </SectionHead>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load the comparison: {q.error.message}</p>
        : q.data.length === 0 ? <p className="muted">No day-trading accounts yet. Use Run it live on a day strategy to start one.</p>
        : (
          <>
            <div className="chart-head"><Seg label="Day compare range" value={range} options={COMPARE_RANGES} onChange={setRange} /></div>
            <CompareChart rows={q.data} range={range} />
            <CompareTable rows={q.data} perDay />
            <p className="muted small">Table figures are since each account started.</p>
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

type Show = "all" | "used" | "unused";

export default function Strategies() {
  const navigate = useNavigate();
  const [tab, setTabState] = useState<Tab>(readTab);
  const setTab = (t: Tab) => {
    setTabState(t);
    try { localStorage.setItem(TAB_KEY, t); } catch { /* storage unavailable */ }
  };
  const [archived, setArchived] = useState(false);
  const [show, setShow] = useState<Show>("all");
  const [editing, setEditing] = useState<StrategyRow | DayStrategyRow | "new" | null>(null);
  const [testing, setTesting] = useState<StrategyRow | null>(null);
  const [live, setLive] = useState<DayStrategyRow | null>(null);
  const isDay = tab === "day";
  const mode = archived ? "archived" : "active";
  const list = useQuery({ queryKey: ["strategies", mode], queryFn: () => getStrategiesFull(archived) });
  const dayList = useQuery({ queryKey: ["strategies", "day", mode], queryFn: () => getDayStrategies(archived) });
  const replays = useQuery({ queryKey: ["replays", "INVESTING"], queryFn: () => getReplays("INVESTING"), enabled: !isDay });
  const latest = latestReplays(replays.data);
  const cur = isDay ? dayList : list;
  const rows: CardRow[] = cur.data ?? [];
  const used = rows.filter((r) => r.accounts.length > 0).length;
  const keep = (r: CardRow) => archived || show === "all" || (show === "used") === (r.accounts.length > 0);
  const shown = rows.filter(keep);
  const empty = archived ? "No archived strategies." : "No strategies yet.";
  const replay = (id: number) => navigate(`/replays?new=1&strategy=${id}`);
  return (
    <div className="strategies">
      <PageHeader title="Strategies" sub="Rules that find buy and sell signals, and can trade automatically in a paper account.">
        <Button aria-pressed={archived} onClick={() => setArchived(!archived)}><Icon name="archive" />Archived</Button>
        <Button kind="primary" onClick={() => setEditing("new")}><Icon name="plus" />New strategy</Button>
      </PageHeader>
      <div className="filters">
        <Tabs label="Kind of strategy" value={tab} onChange={setTab} tabs={[
          { value: "investing", label: <>Investing{list.data && <> <span className="faint">{list.data.length}</span></>}</> },
          { value: "day", label: <>Day trading{dayList.data && <> <span className="faint">{dayList.data.length}</span></>}</> },
        ]} />
        {!archived && <FilterBar><SinglePick size="filter" label="Show" value={show} reset="all" onChange={setShow} options={[
          { value: "all", label: "All", meta: String(rows.length) }, { value: "used", label: "In use", meta: String(used) },
          { value: "unused", label: "Not assigned", meta: String(rows.length - used) },
        ]} /></FilterBar>}
      </div>
      {cur.isPending ? <p className="muted">Loading…</p>
        : cur.isError ? <p className="error" role="alert">Could not load strategies: {cur.error.message}</p>
        : rows.length === 0 ? <Empty title={empty} />
        : (
          <>
            {!archived && <p className="muted small">Pausing or archiving stops new buy signals. Orders already placed still fill.</p>}
            {shown.length === 0 ? <Empty title="No strategies match this filter." /> : (
              <div className="card-grid">
                {isDay ? (dayList.data ?? []).filter(keep).map((r) => (
                  <Card key={r.id} r={r} direction={r.definition.direction} rules={dayRules(r.rules_text ?? describeDayStrategy(r.definition))}
                    universe={describeUniverse(r.definition)} onEdit={() => setEditing(r)} onTest={() => setLive(r)}
                    testLabel="Run it live" replayLabel="Replay recent days" onReplay={() => replay(r.id)} />
                )) : (list.data ?? []).filter(keep).map((r) => (
                  <Card key={r.id} r={r} direction={r.definition.direction} rules={strategyRules(r.definition)} replay={latest.get(r.id)}
                    onEdit={() => setEditing(r)} onTest={() => setTesting(r)} onReplay={() => replay(r.id)} />
                ))}
              </div>
            )}
          </>
        )}
      {isDay ? <DayCompare /> : <Compare />}
      {editing && (
        <Drawer title={editing === "new" ? "New strategy" : "Edit strategy"} onClose={() => setEditing(null)}>
          {isDay
            ? <DayStrategyForm row={editing === "new" ? null : (editing as DayStrategyRow)} onDone={() => setEditing(null)} />
            : <Builder row={editing === "new" ? null : (editing as StrategyRow)} onDone={() => setEditing(null)} />}
        </Drawer>
      )}
      {testing && (
        <Drawer title="Test this strategy" onClose={() => setTesting(null)}>
          <TestForm row={testing} onDone={() => setTesting(null)} />
        </Drawer>
      )}
      {live && (
        <Drawer title="Run it live" onClose={() => setLive(null)}>
          <TestForm row={live} live onDone={(id) => { setLive(null); navigate(`/a/${id}`); }} />
        </Drawer>
      )}
    </div>
  );
}
