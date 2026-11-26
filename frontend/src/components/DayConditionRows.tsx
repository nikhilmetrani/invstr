import type { DayCondition, DayIndicator, DayOp, DayOperand } from "../api";
import { Button } from "./ui";
import { DAY_LABELS, DAY_OP_LABELS, DAY_PARAMS } from "../dayStrategyText";
import Icon from "./Icon";

const INDICATORS = Object.keys(DAY_LABELS) as DayIndicator[];
const OPS = Object.keys(DAY_OP_LABELS) as DayOp[];
const MAX_ROWS = 5;

// Day condition rows as typed strings until Save.
export interface DayOperandForm {
  kind: "indicator" | "number"; indicator: DayIndicator; param: string; value: string; scale: string; barsAgo: string;
}
export interface DayCondForm { left: DayOperandForm; op: DayOp; right: DayOperandForm; bars: string }

export const dInd = (indicator: DayIndicator): DayOperandForm =>
  ({ kind: "indicator", indicator, param: String(DAY_PARAMS[indicator]?.def ?? ""), value: "", scale: "1", barsAgo: "0" });
export const dNum = (value: string): DayOperandForm => ({ ...dInd("close"), kind: "number", value });
export const newDayBuy = (): DayCondForm => ({ left: dInd("close"), op: "above", right: dInd("vwap"), bars: "3" });
export const newDaySell = (): DayCondForm => ({ left: dInd("close"), op: "below", right: dInd("vwap"), bars: "3" });

const toOperandForm = (o: DayOperand): DayOperandForm => ({
  kind: o.kind, indicator: o.indicator ?? "close", value: o.kind === "number" ? String(o.value ?? "") : "",
  param: o.indicator ? String(Object.values(o.params ?? {})[0] ?? DAY_PARAMS[o.indicator]?.def ?? "") : "",
  scale: String(o.scale ?? 1), barsAgo: String(o.bars_ago ?? 0),
});
export const toDayCondForm = (c: DayCondition): DayCondForm => ({
  left: toOperandForm(c.left), op: c.op, right: c.right ? toOperandForm(c.right) : dInd("vwap"), bars: String(c.bars ?? 3),
});

const whole = (v: string) => /^\d+$/.test(v.trim());

export function dayOperandError(o: DayOperandForm): string | null {
  if (o.kind === "number") {
    if (o.value.trim() === "" || !Number.isFinite(Number(o.value))) return "Enter a number for each rule";
  } else {
    const p = DAY_PARAMS[o.indicator];
    if (p && !(whole(o.param) && Number(o.param) >= p.min && Number(o.param) <= p.max))
      return `${DAY_LABELS[o.indicator]} ${p.name} must be a whole number from ${p.min} to ${p.max}`;
  }
  const scale = Number(o.scale);
  if (o.scale.trim() === "" || !(scale > 0 && scale <= 10)) return "Scale must be above 0 and at most 10";
  if (!whole(o.barsAgo) || Number(o.barsAgo) > 60) return "Bars ago must be a whole number from 0 to 60";
  return null;
}

export function dayCondError(c: DayCondForm): string | null {
  const trend = c.op === "rising" || c.op === "falling";
  if (trend && !(whole(c.bars) && Number(c.bars) >= 2 && Number(c.bars) <= 20)) return "Rising and falling need 2 to 20 bars";
  return dayOperandError(c.left) ?? (trend ? null : dayOperandError(c.right));
}

function operandBody(o: DayOperandForm): DayOperand {
  const base = { scale: Number(o.scale), bars_ago: Number(o.barsAgo) };
  if (o.kind === "number") return { kind: "number", params: {}, value: Number(o.value), ...base };
  const p = DAY_PARAMS[o.indicator];
  return { kind: "indicator", indicator: o.indicator, params: p ? { [p.name]: Number(o.param) } : {}, ...base };
}
export const dayCondBody = (c: DayCondForm): DayCondition =>
  c.op === "rising" || c.op === "falling"
    ? { left: operandBody(c.left), op: c.op, bars: Number(c.bars) }
    : { left: operandBody(c.left), op: c.op, right: operandBody(c.right) };

function OperandEditor({ label, o, set, allowNumber }: {
  label: string; o: DayOperandForm; set: (o: DayOperandForm) => void; allowNumber: boolean;
}) {
  const p = o.kind === "indicator" ? DAY_PARAMS[o.indicator] : undefined;
  return (
    <>
      <select aria-label={label} value={o.kind === "number" ? "number" : o.indicator} onChange={(e) => {
        const v = e.target.value;
        set(v === "number" ? { ...o, kind: "number" }
          : { ...o, kind: "indicator", indicator: v as DayIndicator, param: String(DAY_PARAMS[v as DayIndicator]?.def ?? "") });
      }}>
        {allowNumber && <option value="number">Number</option>}
        {INDICATORS.map((i) => <option key={i} value={i}>{DAY_LABELS[i]}</option>)}
      </select>
      {o.kind === "number"
        ? <input type="number" step="any" aria-label={`${label} value`} value={o.value} onChange={(e) => set({ ...o, value: e.target.value })} />
        : p && <input type="number" min={p.min} max={p.max} aria-label={`${label} ${p.name}`} title={p.name}
            value={o.param} onChange={(e) => set({ ...o, param: e.target.value })} />}
      <input type="number" step="any" min="0" max="10" className="mini" aria-label={`${label} scale`} title="Multiply by"
        value={o.scale} onChange={(e) => set({ ...o, scale: e.target.value })} />
      <input type="number" min="0" max="60" className="mini" aria-label={`${label} bars ago`} title="Bars ago"
        value={o.barsAgo} onChange={(e) => set({ ...o, barsAgo: e.target.value })} />
    </>
  );
}

export function DayRules({ title, prefix, rows, set, fresh }: {
  title: string; prefix: string; rows: DayCondForm[]; set: (r: DayCondForm[]) => void; fresh: () => DayCondForm;
}) {
  const patch = (i: number, c: DayCondForm) => set(rows.map((r, j) => (j === i ? c : r)));
  return (
    <div role="group" aria-label={title}>
      <h4>{title}</h4>
      <p className="muted small">Each value can be multiplied (x) and read a number of bars ago.</p>
      {rows.map((c, i) => {
        const n = `${prefix} ${i + 1}`;
        const trend = c.op === "rising" || c.op === "falling";
        return (
          <div className="cond" key={i}>
            <OperandEditor label={`${n} left`} o={c.left} allowNumber={false} set={(left) => patch(i, { ...c, left })} />
            <select aria-label={`${n} operator`} value={c.op} onChange={(e) => patch(i, { ...c, op: e.target.value as DayOp })}>
              {OPS.map((o) => <option key={o} value={o}>{DAY_OP_LABELS[o]}</option>)}
            </select>
            {trend
              ? <><span className="muted small">over</span>
                  <input type="number" min="2" max="20" aria-label={`${n} bars`} value={c.bars}
                    onChange={(e) => patch(i, { ...c, bars: e.target.value })} /><span className="muted small">bars</span></>
              : <OperandEditor label={`${n} right`} o={c.right} allowNumber set={(right) => patch(i, { ...c, right })} />}
            <Button kind="quiet" size="sm" aria-label={`Remove ${prefix.toLowerCase()} rule ${i + 1}`}
              onClick={() => set(rows.filter((_, j) => j !== i))}><Icon name="x" />Remove</Button>
          </div>
        );
      })}
      {rows.length < MAX_ROWS &&
        <Button kind="quiet" size="sm" onClick={() => set([...rows, fresh()])}><Icon name="plus" />Add {prefix.toLowerCase()} rule</Button>}
    </div>
  );
}
