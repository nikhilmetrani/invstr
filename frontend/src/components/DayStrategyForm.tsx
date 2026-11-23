import { useId, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  createDayStrategy, updateDayStrategy, type DayStrategyDef, type DayStrategyRow, type StopSpec, type TargetSpec, type Watchlist,
} from "../api";
import { LEVELS, describeDayStrategy } from "../dayStrategyText";
import {
  DayRules, dayCondBody, dayCondError, newDayBuy, newDaySell, toDayCondForm, type DayCondForm,
} from "./DayConditionRows";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";

type Market = "US" | "CA";
interface DayForm {
  name: string; markets: Market[]; useScan: boolean; topN: string; barMinutes: "1" | "5"; from: string; until: string;
  buy: DayCondForm[]; sell: DayCondForm[];
  stopKind: StopSpec["kind"]; stopPct: string; stopLevel: string; stopPrice: string; stopBuffer: string;
  targetKind: TargetSpec["kind"]; targetPct: string; targetR: string; targetLevel: string; targetPrice: string;
  allLists: boolean; lists: number[];
}

function fromRow(r: DayStrategyRow | null, watchlists: Watchlist[]): DayForm {
  const blank: DayForm = {
    name: "", markets: ["US", "CA"], useScan: true, topN: "20", barMinutes: "1", from: "09:35", until: "15:30",
    buy: [newDayBuy()], sell: [],
    stopKind: "PCT", stopPct: "1", stopLevel: "", stopPrice: "", stopBuffer: "0",
    targetKind: "NONE", targetPct: "2", targetR: "2", targetLevel: "", targetPrice: "",
    allLists: true, lists: [],
  };
  if (!r) return blank;
  const d = r.definition;
  const known = new Set(watchlists.map((w) => w.id));
  return {
    ...blank, name: r.name, markets: d.markets, useScan: d.use_scan, topN: String(d.top_n), barMinutes: String(d.bar_minutes) as "1" | "5",
    from: d.entry_from, until: d.entry_until, buy: d.buy_all.map(toDayCondForm), sell: d.sell_any.map(toDayCondForm),
    stopKind: d.stop.kind,
    stopPct: d.stop.kind === "PCT" ? String(d.stop.pct) : blank.stopPct,
    stopLevel: d.stop.kind === "LEVEL" ? d.stop.level : "",
    stopPrice: d.stop.kind === "PRICE" ? String(d.stop.price) : "",
    stopBuffer: d.stop.kind === "LEVEL" ? String(d.stop.buffer_pct ?? 0) : "0",
    targetKind: d.target.kind,
    targetPct: d.target.kind === "PCT" ? String(d.target.pct) : blank.targetPct,
    targetR: d.target.kind === "R" ? String(d.target.r) : blank.targetR,
    targetLevel: d.target.kind === "LEVEL" ? d.target.level : "",
    targetPrice: d.target.kind === "PRICE" ? String(d.target.price) : "",
    allLists: r.watchlist_ids.length === 0, lists: r.watchlist_ids.filter((id) => known.has(id)),
  };
}

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
const inRange = (v: string, lo: number, hi: number, loOpen = false) =>
  v.trim() !== "" && Number.isFinite(Number(v)) && (loOpen ? Number(v) > lo : Number(v) >= lo) && Number(v) <= hi;

export function validateDay(f: DayForm, rules: boolean): string | null {
  if (!f.name.trim()) return "Name is required";
  if (!f.allLists && f.lists.length === 0) return "Pick at least one watchlist, or choose All watchlists";
  if (!rules) return null;
  if (f.markets.length === 0) return "Pick at least one market";
  if (f.useScan && !(/^\d+$/.test(f.topN) && Number(f.topN) >= 1 && Number(f.topN) <= 50)) return "Top N must be a whole number from 1 to 50";
  if (!HHMM.test(f.from) || !HHMM.test(f.until)) return "Entry times must look like 09:35";
  if (f.from < "09:30") return "Entries can start at 09:30 at the earliest";
  if (f.until > "15:59") return "Entries must end by 15:59";
  if (f.until <= f.from) return "The entry window must end after it starts";
  if (f.buy.length === 0) return "Add at least one buy rule";
  for (const c of [...f.buy, ...f.sell]) {
    const e = dayCondError(c);
    if (e) return e;
  }
  if (f.stopKind === "PCT" && !inRange(f.stopPct, 0, 50, true)) return "Stop % must be above 0 and at most 50";
  if (f.stopKind === "LEVEL") {
    if (!f.stopLevel) return "Choose the level for the stop";
    if (!inRange(f.stopBuffer, 0, 5)) return "Stop buffer % must be from 0 to 5";
  }
  if (f.stopKind === "PRICE" && !inRange(f.stopPrice, 0, Infinity, true)) return "Enter a stop price above 0";
  if (f.targetKind === "PCT" && !inRange(f.targetPct, 0, 100, true)) return "Target % must be above 0 and at most 100";
  if (f.targetKind === "R" && !inRange(f.targetR, 0.5, 10)) return "Target multiple must be from 0.5 to 10";
  if (f.targetKind === "LEVEL" && !f.targetLevel) return "Choose the level for the target";
  if (f.targetKind === "PRICE" && !inRange(f.targetPrice, 0, Infinity, true)) return "Enter a target price above 0";
  return null;
}

function stopOf(f: DayForm): StopSpec {
  if (f.stopKind === "PCT") return { kind: "PCT", pct: Number(f.stopPct) };
  if (f.stopKind === "PRICE") return { kind: "PRICE", price: Number(f.stopPrice) };
  return { kind: "LEVEL", level: f.stopLevel as "or_low" | "vwap" | "day_low", buffer_pct: Number(f.stopBuffer) };
}
function targetOf(f: DayForm): TargetSpec {
  switch (f.targetKind) {
    case "PCT": return { kind: "PCT", pct: Number(f.targetPct) };
    case "R": return { kind: "R", r: Number(f.targetR) };
    case "PRICE": return { kind: "PRICE", price: Number(f.targetPrice) };
    case "LEVEL": return { kind: "LEVEL", level: f.targetLevel as "vwap" | "day_high" | "or_high" };
    default: return { kind: "NONE" };
  }
}
export const dayDefinitionOf = (f: DayForm): DayStrategyDef => ({
  markets: f.markets, use_scan: f.useScan, top_n: Number(f.topN) || 20, bar_minutes: Number(f.barMinutes) as 1 | 5,
  entry_from: f.from, entry_until: f.until, buy_all: f.buy.map(dayCondBody), sell_any: f.sell.map(dayCondBody),
  stop: stopOf(f), target: targetOf(f),
});

const levelOptions = (keys: string[]) => [
  <option key="" value="">Choose a level</option>,
  ...keys.map((k) => <option key={k} value={k}>{LEVELS[k]}</option>),
];

export default function DayStrategyForm({ row, watchlists, onDone }: {
  row: DayStrategyRow | null; watchlists: Watchlist[]; onDone: () => void;
}) {
  const qc = useQueryClient();
  const locked = row?.locked ?? false;
  const [f, setF] = useState(() => fromRow(row, watchlists));
  const [localError, setLocalError] = useState<string | null>(null);
  const formId = useId();
  const set = (patch: Partial<DayForm>) => setF({ ...f, ...patch });
  const save = useMutation({
    mutationFn: () => {
      const watchlist_ids = f.allLists ? [] : f.lists;
      if (!row) return createDayStrategy({ name: f.name.trim(), definition: dayDefinitionOf(f), watchlist_ids });
      if (locked) return updateDayStrategy(row.id, { name: f.name.trim(), watchlist_ids });
      return updateDayStrategy(row.id, { name: f.name.trim(), definition: dayDefinitionOf(f), watchlist_ids });
    },
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["strategies"] }); onDone(); },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const err = validateDay(f, !locked);
    setLocalError(err);
    if (!err) save.mutate();
  };
  const toggleMarket = (m: Market) =>
    set({ markets: f.markets.includes(m) ? f.markets.filter((x) => x !== m) : [...f.markets, m] });
  const toggleList = (id: number) => set({ lists: f.lists.includes(id) ? f.lists.filter((x) => x !== id) : [...f.lists, id] });
  const words = !locked && validateDay({ ...f, name: "x", allLists: true }, true) === null
    ? describeDayStrategy(dayDefinitionOf(f)) : null;
  return (
    <form id={formId} className="builder" onSubmit={submit}>
      <DrawerActions>
        <button className="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save</button>
      </DrawerActions>
      {localError && <p className="error" role="alert">{localError}</p>}
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
      <label className="fld">Name
        <input type="text" value={f.name} onChange={(e) => set({ name: e.target.value })} /></label>
      {locked ? (
        <p className="note">Rules locked — duplicate to change. You can still rename it and change its stock lists.</p>
      ) : (
        <>
          <div role="group" aria-label="Markets">
            <h4>Markets</h4>
            <label className="chk"><input type="checkbox" checked={f.markets.includes("US")} onChange={() => toggleMarket("US")} /> US</label>
            <label className="chk"><input type="checkbox" checked={f.markets.includes("CA")} onChange={() => toggleMarket("CA")} /> TSX</label>
            <label className="chk"><input type="checkbox" checked={f.useScan} onChange={(e) => set({ useScan: e.target.checked })} /> Use the morning scan</label>
            {f.useScan && (
              <label className="fld">Top N from the scan
                <input type="number" min="1" max="50" aria-label="Top N" value={f.topN} onChange={(e) => set({ topN: e.target.value })} /></label>
            )}
          </div>
          <label className="fld">Bar size
            <select aria-label="Bar size" value={f.barMinutes} onChange={(e) => set({ barMinutes: e.target.value as "1" | "5" })}>
              <option value="1">1 minute</option><option value="5">5 minutes</option></select></label>
          <label className="fld">Buy from (Toronto time)
            <input type="text" aria-label="Entry from" value={f.from} placeholder="09:35" onChange={(e) => set({ from: e.target.value })} /></label>
          <label className="fld">Buy until
            <input type="text" aria-label="Entry until" value={f.until} placeholder="15:30" onChange={(e) => set({ until: e.target.value })} /></label>
          <DayRules title="Buy when all of" prefix="Buy" rows={f.buy} set={(buy) => set({ buy })} fresh={newDayBuy} />
          <p className="muted small">Signals are ranked by how far past the first buy rule the stock is.</p>
          <DayRules title="Sell when any of (optional)" prefix="Sell" rows={f.sell} set={(sell) => set({ sell })} fresh={newDaySell} />
          <div role="group" aria-label="Stop">
            <h4>Stop</h4>
            <label className="fld">Stop type
              <select aria-label="Stop type" value={f.stopKind} onChange={(e) => set({ stopKind: e.target.value as StopSpec["kind"] })}>
                <option value="PCT">Percent below entry</option><option value="LEVEL">A level</option><option value="PRICE">A fixed price</option></select></label>
            {f.stopKind === "PCT" && (
              <label className="fld">Stop %
                <input type="number" step="any" min="0" max="50" aria-label="Stop %" value={f.stopPct} onChange={(e) => set({ stopPct: e.target.value })} /></label>
            )}
            {f.stopKind === "LEVEL" && (
              <>
                <label className="fld">Stop level
                  <select aria-label="Stop level" value={f.stopLevel} onChange={(e) => set({ stopLevel: e.target.value })}>
                    {levelOptions(["or_low", "vwap", "day_low"])}</select></label>
                <label className="fld">Buffer below the level, %
                  <input type="number" step="any" min="0" max="5" aria-label="Stop buffer %" value={f.stopBuffer}
                    onChange={(e) => set({ stopBuffer: e.target.value })} /></label>
              </>
            )}
            {f.stopKind === "PRICE" && (
              <label className="fld">Stop price
                <input type="number" step="any" min="0" aria-label="Stop price" value={f.stopPrice} onChange={(e) => set({ stopPrice: e.target.value })} /></label>
            )}
          </div>
          <div role="group" aria-label="Target">
            <h4>Target</h4>
            <label className="fld">Target type
              <select aria-label="Target type" value={f.targetKind} onChange={(e) => set({ targetKind: e.target.value as TargetSpec["kind"] })}>
                <option value="NONE">No target</option><option value="PCT">Percent above entry</option>
                <option value="R">A multiple of the risk</option><option value="LEVEL">A level</option>
                <option value="PRICE">A fixed price</option></select></label>
            {f.targetKind === "PCT" && (
              <label className="fld">Target %
                <input type="number" step="any" min="0" max="100" aria-label="Target %" value={f.targetPct} onChange={(e) => set({ targetPct: e.target.value })} /></label>
            )}
            {f.targetKind === "R" && (
              <label className="fld">Times the risk
                <input type="number" step="any" min="0.5" max="10" aria-label="Target multiple" value={f.targetR} onChange={(e) => set({ targetR: e.target.value })} /></label>
            )}
            {f.targetKind === "LEVEL" && (
              <label className="fld">Target level
                <select aria-label="Target level" value={f.targetLevel} onChange={(e) => set({ targetLevel: e.target.value })}>
                  {levelOptions(["vwap", "day_high", "or_high"])}</select></label>
            )}
            {f.targetKind === "PRICE" && (
              <label className="fld">Target price
                <input type="number" step="any" min="0" aria-label="Target price" value={f.targetPrice} onChange={(e) => set({ targetPrice: e.target.value })} /></label>
            )}
          </div>
          <p className="note" aria-live="polite" style={{ minHeight: "3em" }}>{words ?? "The rules in words appear here once they are complete."}</p>
        </>
      )}
      <div role="group" aria-label="Stocks to scan">
        <h4>Also watch</h4>
        <label className="chk"><input type="checkbox" checked={f.allLists} onChange={(e) => set({ allLists: e.target.checked })} /> All watchlists</label>
        {!f.allLists && watchlists.map((w) => (
          <label className="chk" key={w.id}>
            <input type="checkbox" checked={f.lists.includes(w.id)} onChange={() => toggleList(w.id)} /> {w.name}
          </label>
        ))}
      </div>
    </form>
  );
}
