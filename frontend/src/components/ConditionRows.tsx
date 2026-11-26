import type { CondOp, Condition, Indicator, Operand } from "../api";
import { Button } from "./ui";
import Icon from "./Icon";
import { INDICATOR_LABELS, NEEDS_PERIOD, OP_LABELS } from "../strategyText";

const INDICATORS = Object.keys(INDICATOR_LABELS) as Indicator[];
const OPS = Object.keys(OP_LABELS) as CondOp[];
const MAX_ROWS = 5;

// Condition rows as typed strings until Save; shared by the strategy builder and the plan editor.
export interface OperandForm { kind: "indicator" | "number"; indicator: Indicator; period: string; value: string }
export interface CondForm { left: OperandForm; op: CondOp; right: OperandForm }

export const ind = (indicator: Indicator, period = "14"): OperandForm => ({ kind: "indicator", indicator, period, value: "" });
export const num = (value: string): OperandForm => ({ kind: "number", indicator: "rsi", period: "14", value });
export const newBuy = (): CondForm => ({ left: ind("rsi"), op: "below", right: num("30") });
export const newSell = (): CondForm => ({ left: ind("rsi"), op: "above", right: num("70") });

const toOperandForm = (o: Operand): OperandForm => o.kind === "number"
  ? num(String(o.value ?? ""))
  : { kind: "indicator", indicator: o.indicator!, period: String(o.params.period ?? 14), value: "" };
export const toCondForm = (c: Condition): CondForm => ({ left: toOperandForm(c.left), op: c.op, right: toOperandForm(c.right) });

const periodOk = (p: string) => /^\d+$/.test(p) && Number(p) >= 2 && Number(p) <= 200;

export function operandError(o: OperandForm): string | null {
  if (o.kind === "number") return o.value.trim() === "" || !Number.isFinite(Number(o.value)) ? "Enter a number for each rule" : null;
  return NEEDS_PERIOD.has(o.indicator) && !periodOk(o.period) ? "Periods must be whole numbers from 2 to 200" : null;
}

function operandBody(o: OperandForm): Operand {
  if (o.kind === "number") return { kind: "number", params: {}, value: Number(o.value) };
  return { kind: "indicator", indicator: o.indicator, params: NEEDS_PERIOD.has(o.indicator) ? { period: Number(o.period) } : {} };
}
export const condBody = (c: CondForm): Condition => ({ left: operandBody(c.left), op: c.op, right: operandBody(c.right) });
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

export function Rules({ title, prefix, noun = " rule", rows, set, fresh }: {
  title: string; prefix: string; noun?: string; rows: CondForm[]; set: (r: CondForm[]) => void; fresh: () => CondForm;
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
            <Button kind="quiet" size="sm" aria-label={`Remove ${prefix.toLowerCase()}${noun} ${i + 1}`}
              onClick={() => set(rows.filter((_, j) => j !== i))}><Icon name="x" />Remove</Button>
          </div>
        );
      })}
      {rows.length < MAX_ROWS &&
        <Button kind="quiet" size="sm" onClick={() => set([...rows, fresh()])}><Icon name="plus" />Add {prefix.toLowerCase()}{noun}</Button>}
    </div>
  );
}

