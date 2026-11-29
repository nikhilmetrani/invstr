import { useId, useState, type FormEvent } from "react";
import { Button, Seg } from "./ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  createDayStrategy, updateDayStrategy, type DayStrategyDef, type Direction, type DayStrategyRow, type StopSpec, type TargetSpec,
} from "../api";
import { LEVELS, describeDayStrategy } from "../dayStrategyText";
import {
  DayRules, dayCondBody, dayCondError, newDayBuy, newDaySell, toDayCondForm, type DayCondForm,
} from "./DayConditionRows";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";
import SinglePick, { type PickOption } from "./SinglePick";

type Market = "US" | "CA";
interface DayForm {
  name: string; direction: Direction; markets: Market[]; barMinutes: "1" | "5"; from: string; until: string;
  buy: DayCondForm[]; sell: DayCondForm[];
  stopKind: StopSpec["kind"]; stopPct: string; stopLevel: string; stopPrice: string; stopBuffer: string;
  targetKind: TargetSpec["kind"]; targetPct: string; targetR: string; targetLevel: string; targetPrice: string;
}

function fromRow(r: DayStrategyRow | null): DayForm {
  const blank: DayForm = {
    name: "", direction: "LONG", markets: ["US", "CA"], barMinutes: "1", from: "09:35", until: "15:30",
    buy: [newDayBuy()], sell: [],
    stopKind: "PCT", stopPct: "1", stopLevel: "", stopPrice: "", stopBuffer: "0",
    targetKind: "NONE", targetPct: "2", targetR: "2", targetLevel: "", targetPrice: "",
  };
  if (!r) return blank;
  const d = r.definition;
  return {
    ...blank, name: r.name, direction: d.direction ?? "LONG", markets: d.markets, barMinutes: String(d.bar_minutes) as "1" | "5",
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
  };
}

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
const inRange = (v: string, lo: number, hi: number, loOpen = false) =>
  v.trim() !== "" && Number.isFinite(Number(v)) && (loOpen ? Number(v) > lo : Number(v) >= lo) && Number(v) <= hi;

export function validateDay(f: DayForm, rules: boolean): string | null {
  if (!f.name.trim()) return "Name is required";
  if (!rules) return null;
  if (f.markets.length === 0) return "Pick at least one market";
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
  return { kind: "LEVEL", level: f.stopLevel as "or_low" | "vwap" | "day_low" | "or_high" | "day_high", buffer_pct: Number(f.stopBuffer) };
}
function targetOf(f: DayForm): TargetSpec {
  switch (f.targetKind) {
    case "PCT": return { kind: "PCT", pct: Number(f.targetPct) };
    case "R": return { kind: "R", r: Number(f.targetR) };
    case "PRICE": return { kind: "PRICE", price: Number(f.targetPrice) };
    case "LEVEL": return { kind: "LEVEL", level: f.targetLevel as "vwap" | "day_high" | "or_high" | "day_low" | "or_low" };
    default: return { kind: "NONE" };
  }
}
export const dayDefinitionOf = (f: DayForm): DayStrategyDef => ({
  markets: f.markets, bar_minutes: Number(f.barMinutes) as 1 | 5,
  entry_from: f.from, entry_until: f.until, buy_all: f.buy.map(dayCondBody), sell_any: f.sell.map(dayCondBody),
  stop: stopOf(f), target: targetOf(f),
  ...(f.direction === "SHORT" ? { direction: "SHORT" as const } : {}),
});

/** A short's stop sits above the entry and its target below; the level choices mirror a long's. */
const STOP_LEVELS = { LONG: ["or_low", "vwap", "day_low"], SHORT: ["or_high", "vwap", "day_high"] };
const TARGET_LEVELS = { LONG: ["vwap", "day_high", "or_high"], SHORT: ["vwap", "day_low", "or_low"] };

const levelOptions = (keys: string[]): PickOption[] => keys.map((k) => ({ value: k, label: LEVELS[k] }));

export default function DayStrategyForm({ row, onDone }: {
  row: DayStrategyRow | null; onDone: () => void;
}) {
  const qc = useQueryClient();
  const locked = row?.locked ?? false;
  const [f, setF] = useState(() => fromRow(row));
  const [localError, setLocalError] = useState<string | null>(null);
  const formId = useId();
  const set = (patch: Partial<DayForm>) => setF({ ...f, ...patch });
  const save = useMutation({
    mutationFn: () => {
      if (!row) return createDayStrategy({ name: f.name.trim(), definition: dayDefinitionOf(f) });
      if (locked) return updateDayStrategy(row.id, { name: f.name.trim() });
      return updateDayStrategy(row.id, { name: f.name.trim(), definition: dayDefinitionOf(f) });
    },
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["strategies"] }); onDone(); },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const err = validateDay(f, !locked);
    setLocalError(err);
    if (!err) save.mutate();
  };
  const short = f.direction === "SHORT";
  const [enter, leave] = short ? ["Short", "Cover"] : ["Buy", "Sell"];
  /** A level of the other direction is no longer on offer, so it is cleared. */
  const setDirection = (direction: Direction) => set({
    direction, stopLevel: STOP_LEVELS[direction].includes(f.stopLevel) ? f.stopLevel : "",
    targetLevel: TARGET_LEVELS[direction].includes(f.targetLevel) ? f.targetLevel : "",
  });
  const toggleMarket = (m: Market) =>
    set({ markets: f.markets.includes(m) ? f.markets.filter((x) => x !== m) : [...f.markets, m] });
  const words = !locked && validateDay({ ...f, name: "x" }, true) === null
    ? describeDayStrategy(dayDefinitionOf(f)) : null;
  return (
    <form id={formId} className="builder" onSubmit={submit}>
      <DrawerActions>
        <Button kind="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save</Button>
      </DrawerActions>
      {localError && <p className="error" role="alert">{localError}</p>}
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
      <label className="fld">Name
        <input type="text" value={f.name} onChange={(e) => set({ name: e.target.value })} /></label>
      <div className="fld">
        <span>Direction</span>
        <Seg label="Direction" value={f.direction} onChange={setDirection} disabled={locked}
          options={[{ value: "LONG", label: "Long" }, { value: "SHORT", label: "Short" }]} />
      </div>
      {locked ? (
        <p className="note">Rules locked — duplicate to change. You can still rename it.</p>
      ) : (
        <>
          <div role="group" aria-label="Markets">
            <h4>Markets</h4>
            <label className="chk"><input type="checkbox" checked={f.markets.includes("US")} onChange={() => toggleMarket("US")} /> US</label>
            <label className="chk"><input type="checkbox" checked={f.markets.includes("CA")} onChange={() => toggleMarket("CA")} /> TSX</label>
          </div>
          <div className="fld"><span>Bar size</span>
            <SinglePick<"1" | "5"> label="Bar size" value={f.barMinutes} onChange={(v) => set({ barMinutes: v })}
              options={[{ value: "1", label: "1 minute" }, { value: "5", label: "5 minutes" }]} /></div>
          <label className="fld">Buy from (Toronto time)
            <input type="text" aria-label="Entry from" value={f.from} placeholder="09:35" onChange={(e) => set({ from: e.target.value })} /></label>
          <label className="fld">Buy until
            <input type="text" aria-label="Entry until" value={f.until} placeholder="15:30" onChange={(e) => set({ until: e.target.value })} /></label>
          <DayRules title={`${enter} when all of`} prefix={enter} rows={f.buy} set={(buy) => set({ buy })} fresh={newDayBuy} />
          <p className="muted small">Signals are ranked by how far past the first {enter.toLowerCase()} rule the stock is.</p>
          <DayRules title={`${leave} when any of (optional)`} prefix={leave} rows={f.sell} set={(sell) => set({ sell })} fresh={newDaySell} />
          <div role="group" aria-label="Stop">
            <h4>{short ? "Stop (above)" : "Stop"}</h4>
            <div className="fld"><span>Stop type</span>
              <SinglePick<StopSpec["kind"]> label="Stop type" value={f.stopKind} onChange={(v) => set({ stopKind: v })}
                options={[{ value: "PCT", label: short ? "Percent above entry" : "Percent below entry" }, { value: "LEVEL", label: "A level" }, { value: "PRICE", label: "A fixed price" }]} /></div>
            {f.stopKind === "PCT" && (
              <label className="fld">Stop %
                <input type="number" step="any" min="0" max="50" aria-label="Stop %" value={f.stopPct} onChange={(e) => set({ stopPct: e.target.value })} /></label>
            )}
            {f.stopKind === "LEVEL" && (
              <>
                <div className="fld"><span>Stop level</span>
                  <SinglePick label="Stop level" placeholder="Choose a level" value={f.stopLevel || null}
                    options={levelOptions(STOP_LEVELS[f.direction])} onChange={(v) => set({ stopLevel: v })} /></div>
                <label className="fld">Buffer {short ? "above" : "below"} the level, %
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
            <h4>{short ? "Target (below)" : "Target"}</h4>
            <div className="fld"><span>Target type</span>
              <SinglePick<TargetSpec["kind"]> label="Target type" value={f.targetKind} onChange={(v) => set({ targetKind: v })}
                options={[{ value: "NONE", label: "No target" }, { value: "PCT", label: short ? "Percent below entry" : "Percent above entry" },
                  { value: "R", label: "A multiple of the risk" }, { value: "LEVEL", label: "A level" }, { value: "PRICE", label: "A fixed price" }]} /></div>
            {f.targetKind === "PCT" && (
              <label className="fld">Target %
                <input type="number" step="any" min="0" max="100" aria-label="Target %" value={f.targetPct} onChange={(e) => set({ targetPct: e.target.value })} /></label>
            )}
            {f.targetKind === "R" && (
              <label className="fld">Times the risk
                <input type="number" step="any" min="0.5" max="10" aria-label="Target multiple" value={f.targetR} onChange={(e) => set({ targetR: e.target.value })} /></label>
            )}
            {f.targetKind === "LEVEL" && (
              <div className="fld"><span>Target level</span>
                <SinglePick label="Target level" placeholder="Choose a level" value={f.targetLevel || null}
                  options={levelOptions(TARGET_LEVELS[f.direction])} onChange={(v) => set({ targetLevel: v })} /></div>
            )}
            {f.targetKind === "PRICE" && (
              <label className="fld">Target price
                <input type="number" step="any" min="0" aria-label="Target price" value={f.targetPrice} onChange={(e) => set({ targetPrice: e.target.value })} /></label>
            )}
          </div>
          <p className="note" aria-live="polite" style={{ minHeight: "3em" }}>{words ?? "The rules in words appear here once they are complete."}</p>
        </>
      )}
    </form>
  );
}
