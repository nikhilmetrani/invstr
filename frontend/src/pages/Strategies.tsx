import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  archiveStrategy, createStrategy, deleteStrategy, duplicateStrategy, getCompare, getStrategiesFull, getWatchlists,
  restoreStrategy, testStrategy, updateStrategy,
  type CompareRow, type CondOp, type Condition, type HistoryRange, type Indicator, type Operand, type StrategyDef, type StrategyRow, type Watchlist,
} from "../api";
import CompareChart from "../components/CompareChart";
import Drawer from "../components/Drawer";
import PageHeader from "../components/PageHeader";
import { gain, money, pctPoints } from "../format";
import { INDICATOR_LABELS, NEEDS_PERIOD, OP_LABELS, describeStrategy } from "../strategyText";

const INDICATORS = Object.keys(INDICATOR_LABELS) as Indicator[];
const OPS = Object.keys(OP_LABELS) as CondOp[];
const MAX_ROWS = 5;

// ---- builder form state (numbers kept as typed strings until Save) ----
interface OperandForm { kind: "indicator" | "number"; indicator: Indicator; period: string; value: string }
interface CondForm { left: OperandForm; op: CondOp; right: OperandForm }
interface BuilderForm {
  name: string; buy: CondForm[]; sell: CondForm[]; stop: string; allLists: boolean; lists: number[];
}

const ind = (indicator: Indicator, period = "14"): OperandForm => ({ kind: "indicator", indicator, period, value: "" });
const num = (value: string): OperandForm => ({ kind: "number", indicator: "rsi", period: "14", value });
const newBuy = (): CondForm => ({ left: ind("rsi"), op: "below", right: num("30") });
const newSell = (): CondForm => ({ left: ind("rsi"), op: "above", right: num("70") });

const toOperandForm = (o: Operand): OperandForm => o.kind === "number"
  ? num(String(o.value ?? ""))
  : { kind: "indicator", indicator: o.indicator!, period: String(o.params.period ?? 14), value: "" };
const toCondForm = (c: Condition): CondForm => ({ left: toOperandForm(c.left), op: c.op, right: toOperandForm(c.right) });

function fromRow(r: StrategyRow | null, watchlists: Watchlist[]): BuilderForm {
  const known = new Set(watchlists.map((w) => w.id));
  if (!r) return { name: "", buy: [newBuy()], sell: [newSell()], stop: "10", allLists: true, lists: [] };
  return {
    name: r.name, buy: r.definition.buy_all.map(toCondForm), sell: r.definition.sell_any.map(toCondForm),
    stop: String(r.definition.stop_pct), allLists: r.watchlist_ids.length === 0, lists: r.watchlist_ids.filter((id) => known.has(id)), // drop lists deleted since
  };
}

const periodOk = (p: string) => /^\d+$/.test(p) && Number(p) >= 2 && Number(p) <= 200;

function operandError(o: OperandForm): string | null {
  if (o.kind === "number") return o.value.trim() === "" || !Number.isFinite(Number(o.value)) ? "Enter a number for each rule" : null;
  return NEEDS_PERIOD.has(o.indicator) && !periodOk(o.period) ? "Periods must be whole numbers from 2 to 200" : null;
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

function operandBody(o: OperandForm): Operand {
  if (o.kind === "number") return { kind: "number", params: {}, value: Number(o.value) };
  return { kind: "indicator", indicator: o.indicator, params: NEEDS_PERIOD.has(o.indicator) ? { period: Number(o.period) } : {} };
}
const condBody = (c: CondForm): Condition => ({ left: operandBody(c.left), op: c.op, right: operandBody(c.right) });
const definitionOf = (f: BuilderForm): StrategyDef => ({
  buy_all: f.buy.map(condBody), sell_any: f.sell.map(condBody), stop_pct: Number(f.stop),
});

function OperandEditor({ label, o, set, allowNumber }: {
  label: string; o: OperandForm; set: (o: OperandForm) => void; allowNumber: boolean;
}) {
  // One select holds "Number" or an indicator; the extra input is its value or period.
  const choice = o.kind === "number" ? "number" : o.indicator;
  return (
    <>
      <select aria-label={label} value={choice} onChange={(e) => {
        const v = e.target.value;
        set(v === "number" ? { ...o, kind: "number" } : { ...o, kind: "indicator", indicator: v as Indicator });
      }}>
        {allowNumber && <option value="number">Number</option>}
        {INDICATORS.map((i) => <option key={i} value={i}>{INDICATOR_LABELS[i]}</option>)}
      </select>
      {o.kind === "number"
        ? <input type="number" step="any" aria-label={`${label.replace(/ type$/, "")} value`} value={o.value}
            onChange={(e) => set({ ...o, value: e.target.value })} />
        : NEEDS_PERIOD.has(o.indicator) &&
          <input type="number" min={2} max={200} aria-label={`${label.replace(/ (type|indicator)$/, "")} period`}
            value={o.period} onChange={(e) => set({ ...o, period: e.target.value })} />}
    </>
  );
}

function Rules({ title, prefix, rows, set, fresh }: {
  title: string; prefix: "Buy" | "Sell"; rows: CondForm[]; set: (r: CondForm[]) => void; fresh: () => CondForm;
}) {
  const patch = (i: number, c: CondForm) => set(rows.map((r, j) => (j === i ? c : r)));
  return (
    <div role="group" aria-label={title}>
      <h4>{title}</h4>
      {rows.map((c, i) => {
        const n = `${prefix} ${i + 1}`;
        return (
          <div className="cond" key={i}>
            <OperandEditor label={`${n} indicator`} o={c.left} allowNumber={false} set={(left) => patch(i, { ...c, left })} />
            <select aria-label={`${n} operator`} value={c.op} onChange={(e) => patch(i, { ...c, op: e.target.value as CondOp })}>
              {OPS.map((o) => <option key={o} value={o}>{OP_LABELS[o]}</option>)}
            </select>
            <OperandEditor label={`${n} right type`} o={c.right} allowNumber set={(right) => patch(i, { ...c, right })} />
            <button type="button" className="link" aria-label={`Remove ${prefix.toLowerCase()} rule ${i + 1}`}
              onClick={() => set(rows.filter((_, j) => j !== i))}>Remove</button>
          </div>
        );
      })}
      {rows.length < MAX_ROWS &&
        <button type="button" className="link" onClick={() => set([...rows, fresh()])}>Add {prefix.toLowerCase()} rule</button>}
    </div>
  );
}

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
  return (
    <form className="builder" onSubmit={submit}>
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
      <div className="actions">
        <button className="primary" type="submit" disabled={save.isPending}>Save</button>
      </div>
      {localError && <p className="error" role="alert">{localError}</p>}
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
    </form>
  );
}

function TestForm({ row, onDone }: { row: StrategyRow; onDone: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(row.name);
  const [cash, setCash] = useState("");
  const start = useMutation({
    mutationFn: () => testStrategy(row.id, {
      ...(name.trim() ? { name: name.trim() } : {}), ...(cash.trim() ? { starting_cash_cad: cash.trim() } : {}),
    }),
    onSuccess: async () => {
      for (const k of ["compare", "strategies", "accounts", "summary"]) void qc.invalidateQueries({ queryKey: [k] });
      onDone();
    },
  });
  return (
    <form onSubmit={(e) => { e.preventDefault(); start.mutate(); }}>
      <p className="muted small">Creates a paper account that trades only this strategy automatically.</p>
      <label className="fld">Account name
        <input aria-label="Account name" value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="fld">Starting cash, CAD
        <input aria-label="Starting cash" type="number" min="0" step="any" value={cash} placeholder="Default"
          onChange={(e) => setCash(e.target.value)} /></label>
      <div className="actions">
        <button className="primary" type="submit" disabled={start.isPending}>Start test</button>
      </div>
      {start.isError && <p className="error" role="alert">{start.error.message}</p>}
    </form>
  );
}

function statsLine(r: StrategyRow): string {
  const s = r.stats;
  if (s.closed === 0) return "No closed trades yet";
  const parts = [`${s.closed} closed`];
  if (s.win_rate != null) parts.push(`${Math.round(Number(s.win_rate))}% won`);
  if (s.avg_gain_pct != null) parts.push(`avg gain ${pctPoints(s.avg_gain_pct)}`);
  if (s.avg_loss_pct != null) parts.push(`avg loss ${pctPoints(s.avg_loss_pct)}`);
  if (s.realized_cad != null) parts.push(`realized ${gain(s.realized_cad, "CAD")}`);
  return parts.join(" · ");
}

function Card({ r, watchlists, onEdit, onTest }: {
  r: StrategyRow; watchlists: Watchlist[]; onEdit: () => void; onTest: () => void;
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
        <h3>{r.name}{!r.active && !r.archived && <span className="tag"> Paused</span>}</h3>
        {!r.archived && (
          <button type="button" role="switch" className="switch" aria-checked={r.active} aria-label={`Pause ${r.name}`}
            onClick={() => act.mutate(() => updateStrategy(r.id, { active: !r.active }))}>
            <i aria-hidden="true" /> {r.active ? "Active" : "Paused"}
          </button>
        )}
      </div>
      {!r.archived && <p className="strat-meta">Pausing or archiving stops new buy signals. Orders already placed still fill.</p>}
      <p className="strat-rules">{describeStrategy(r.definition)}</p>
      <p className="strat-meta">Stocks: {lists}</p>
      <p className="strat-meta">Accounts: {r.accounts.length ? r.accounts.map((a) => a.name).join(", ") : "none"}</p>
      <p className="strat-meta">{statsLine(r)}{r.open_value_cad != null && ` · open ${money(r.open_value_cad, "CAD")}`}</p>
      {r.locked && !r.archived && <p className="strat-meta">Rules locked — duplicate to change</p>}
      {asking ? (
        <div role="group" aria-label="Delete strategy">
          <p>Delete <b>{r.name}</b>? It has never traded; its signals are removed too.</p>
          <div className="strat-actions">
            <button type="button" className="danger" disabled={act.isPending}
              onClick={() => act.mutate(() => deleteStrategy(r.id))}>Delete {r.name}</button>
            <button type="button" className="link" onClick={() => setAsking(false)}>Cancel</button>
          </div>
        </div>
      ) : (
        <div className="strat-actions">
          {r.archived ? (
            <button type="button" className="pill o" onClick={() => act.mutate(() => restoreStrategy(r.id))}>Restore</button>
          ) : (
            <>
              <button type="button" className="pill o" onClick={onEdit}>Edit</button>
              <button type="button" className="link" onClick={() => act.mutate(() => duplicateStrategy(r.id))}>Duplicate</button>
              <button type="button" className="link" onClick={onTest}>Test this strategy</button>
              {r.locked
                ? <button type="button" className="link" title="Orders already placed still fill"
                    onClick={() => act.mutate(() => archiveStrategy(r.id))}>Archive</button>
                : <button type="button" className="danger-link" onClick={() => setAsking(true)}>Delete</button>}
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

function CompareTable({ rows }: { rows: CompareRow[] }) {
  return (
    <div className="cmp-table-wrap">
      <table className="cmp-table">
        <thead><tr>{COMPARE_COLUMNS.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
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
            </tr>
          ))}
        </tbody>
      </table>
    </div>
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
    </section>
  );
}

export default function Strategies() {
  const [archived, setArchived] = useState(false);
  const [editing, setEditing] = useState<StrategyRow | "new" | null>(null);
  const [testing, setTesting] = useState<StrategyRow | null>(null);
  const list = useQuery({
    queryKey: ["strategies", archived ? "archived" : "active"], queryFn: () => getStrategiesFull(archived),
  });
  const wl = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const watchlists = wl.data ?? [];
  return (
    <div>
      <PageHeader title="Strategies" sub="Rules that find buy and sell signals, and can trade automatically in a paper account.">
        <button type="button" className={archived ? "ghost on" : "ghost"} aria-pressed={archived}
          onClick={() => setArchived(!archived)}>Archived</button>
        <button type="button" className="primary" onClick={() => setEditing("new")}>New strategy</button>
      </PageHeader>
      {list.isPending ? <p className="muted">Loading…</p>
        : list.isError ? <p className="error" role="alert">Could not load strategies: {list.error.message}</p>
        : list.data.length === 0 ? <p className="muted">{archived ? "No archived strategies." : "No strategies yet."}</p>
        : list.data.map((r) => (
          <Card key={r.id} r={r} watchlists={watchlists} onEdit={() => setEditing(r)} onTest={() => setTesting(r)} />
        ))}
      <Compare />
      {editing && (
        <Drawer title={editing === "new" ? "New strategy" : "Edit strategy"} onClose={() => setEditing(null)}>
          <Builder row={editing === "new" ? null : editing} watchlists={watchlists} onDone={() => setEditing(null)} />
        </Drawer>
      )}
      {testing && (
        <Drawer title="Test this strategy" onClose={() => setTesting(null)}>
          <TestForm row={testing} onDone={() => setTesting(null)} />
        </Drawer>
      )}
    </div>
  );
}
