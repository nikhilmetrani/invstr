import { useId, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  closePlanReview, createPlan, deletePlan, getPlanTemplates, getPlans, hitPlanExit, savePlan, skipPlanStep,
  tickPlanStep, type HoldingPlan, type PlanBody, type PlanTrigger, type PositionView, type StepStatus,
} from "../api";
import { price, qty } from "../format";
import ByClaude from "./ByClaude";
import Drawer, { DrawerActions } from "./Drawer";
import Icon from "./Icon";
import { Rules, condBody, newBuy, operandError, toCondForm, type CondForm } from "./ConditionRows";

const MAX = 5;
type TriggerKind = PlanTrigger["kind"];

interface ExitForm { id?: number; text: string; hit_on: string | null }
interface StepForm {
  id?: number; kind: "SHARES" | "CAD"; amount: string; status?: StepStatus;
  trig: TriggerKind; op: "above" | "below"; value: string; conds: CondForm[]; on: string; text: string;
}
interface ReviewForm { id?: number; on: string; note: string; done_on: string | null; outcome: string }
interface Form {
  maxValue: string; maxLoss: string; exitPrice: string;
  exits: ExitForm[]; steps: StepForm[]; reviews: ReviewForm[];
}

const blankStep = (): StepForm => ({
  kind: "SHARES", amount: "", trig: "PRICE", op: "below", value: "", conds: [newBuy()], on: "", text: "",
});

type StepLike = Pick<HoldingPlan["steps"][number], "amount_kind" | "amount" | "trigger">
  & { id?: number; status?: StepStatus };

function stepFrom(s: StepLike): StepForm {
  const t = s.trigger;
  return {
    ...blankStep(), id: s.id, kind: s.amount_kind, amount: String(s.amount), status: s.status, trig: t.kind,
    ...(t.kind === "PRICE" ? { op: t.op, value: String(t.value) } : {}),
    ...(t.kind === "RULES" ? { conds: t.conditions.map(toCondForm) } : {}),
    ...(t.kind === "DATE" ? { on: t.on } : {}),
    ...(t.kind === "EVENT" ? { text: t.text } : {}),
  };
}

const fromPlan = (p: HoldingPlan | undefined): Form => ({
  maxValue: p?.max_value_cad ?? "", maxLoss: p?.max_loss_cad ?? "", exitPrice: p?.exit_price ?? "",
  exits: (p?.exits ?? []).map((x) => ({ id: x.id, text: x.text, hit_on: x.hit_on })),
  steps: (p?.steps ?? []).map(stepFrom),
  reviews: (p?.reviews ?? []).map((r) => ({ id: r.id, on: r.on, note: r.note, done_on: r.done_on, outcome: r.outcome })),
});

/** A template's body as a fresh form (no ids: everything in it is new). */
const fromBody = (b: PlanBody): Form => ({
  maxValue: b.max_value_cad ?? "", maxLoss: b.max_loss_cad ?? "", exitPrice: b.exit_price ?? "",
  exits: b.exits.map((x) => ({ text: x.text, hit_on: null })),
  steps: b.steps.map((s) => stepFrom({ amount_kind: s.amount_kind, amount: s.amount, trigger: s.trigger })),
  reviews: b.reviews.map((r) => ({ on: r.on, note: r.note, done_on: null, outcome: "" })),
});

function Templates({ accountId, symbolId, onUse }: {
  accountId: number; symbolId: number; onUse: (b: PlanBody) => void;
}) {
  const q = useQuery({ queryKey: ["plan-templates", accountId, symbolId],
    queryFn: () => getPlanTemplates(accountId, symbolId) });
  const [pick, setPick] = useState("");
  const list = Array.isArray(q.data) ? q.data : [];
  if (list.length === 0) return null;
  const chosen = list.find((t) => t.key === pick);
  return (
    <div className="tpl" role="group" aria-label="Templates">
      <label className="tpl-pick">Start from a template
        <select aria-label="Template" value={pick} onChange={(e) => setPick(e.target.value)}>
          <option value="">Choose…</option>
          {list.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
        </select>
      </label>
      {chosen && <p className="tpl-desc">{chosen.description}</p>}
      <div className="tpl-act">
        {chosen && <button type="button" className="ghost" onClick={() => onUse(chosen.body)}><Icon name="check" />Use this template</button>}
        <span className="muted small">Fills in the form from your current holding. Nothing is saved until you press Save plan.</span>
      </div>
    </div>
  );
}

const stepLocked = (s: StepForm) => s.status === "ORDERED" || s.status === "DONE";

function triggerOf(s: StepForm): PlanTrigger {
  switch (s.trig) {
    case "PRICE": return { kind: "PRICE", op: s.op, value: s.value.trim() };
    case "RULES": return { kind: "RULES", conditions: s.conds.map(condBody) };
    case "DATE": return { kind: "DATE", on: s.on };
    case "EVENT": return { kind: "EVENT", text: s.text.trim() };
  }
}

function validate(f: Form): string | null {
  for (const [i, s] of f.steps.entries()) {
    const n = `Step ${i + 1}`;
    if (!(Number(s.amount) > 0)) return `${n}: enter an amount`;
    if (s.trig === "PRICE" && !(Number(s.value) > 0)) return `${n}: enter a price`;
    if (s.trig === "DATE" && !s.on) return `${n}: pick a date`;
    if (s.trig === "EVENT" && !s.text.trim()) return `${n}: describe the event`;
    if (s.trig === "RULES") {
      if (s.conds.length === 0) return `${n}: add at least one rule`;
      for (const c of s.conds) { const e = operandError(c.left) ?? operandError(c.right); if (e) return `${n}: ${e}`; }
    }
  }
  if (f.exits.some((x) => !x.text.trim())) return "A thesis exit needs some text";
  if (f.reviews.some((r) => !r.on)) return "A review needs a date";
  return null;
}

const bodyOf = (f: Form): PlanBody => ({
  max_value_cad: f.maxValue.trim() || null, max_loss_cad: f.maxLoss.trim() || null,
  exit_price: f.exitPrice.trim() || null,
  exits: f.exits.map((x) => ({ ...(x.id != null ? { id: x.id } : {}), text: x.text.trim() })),
  steps: f.steps.map((s) => ({
    ...(s.id != null ? { id: s.id } : {}), amount_kind: s.kind, amount: s.amount.trim(), trigger: triggerOf(s),
  })),
  reviews: f.reviews.map((r) => ({ ...(r.id != null ? { id: r.id } : {}), on: r.on, note: r.note.trim() })),
});

const replace = <T,>(rows: T[], i: number, patch: Partial<T>) => rows.map((r, j) => (j === i ? { ...r, ...patch } : r));
const without = <T,>(rows: T[], i: number) => rows.filter((_, j) => j !== i);

function Figures({ plan }: { plan: HoldingPlan }) {
  const cad = (v: string | null) => (v == null ? "n/a" : price(v, "CAD"));
  return (
    <div className="card" data-testid="plan-figures">
      <div className="fld"><span>Holding</span><span>{plan.shares && Number(plan.shares) > 0 ? `${qty(plan.shares)} sh` : "none"}</span></div>
      <div className="fld"><span>Value now</span><span>{cad(plan.value_cad)}</span></div>
      <div className="fld"><span>Room under the cap</span><span>{plan.max_value_cad ? cad(plan.room_cad) : "no cap"}</span></div>
      <div className="fld"><span>Loss so far</span><span>{cad(plan.loss_cad)}</span></div>
      <div className="fld"><span>Suggested exit price</span>
        <span>{plan.suggested_exit ? price(plan.suggested_exit, plan.currency) : "n/a"}</span></div>
    </div>
  );
}

interface Extra {
  /** Open holdings of this stock (their stops are shown). */
  positions: PositionView[];
  /** Opens a sell for the whole holding, as the Home card's Exit now does. */
  onExit: () => void;
}

function Body({ accountId, symbolId, ticker, initial, onClose, positions, onExit }: {
  accountId: number; symbolId: number; ticker: string; initial: HoldingPlan | undefined; onClose: () => void;
} & Extra) {
  const qc = useQueryClient();
  const [plan, setPlan] = useState(initial);
  const [f, setF] = useState(() => fromPlan(initial));
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const formId = useId();

  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: ["plans", accountId] }),
    qc.invalidateQueries({ queryKey: ["dashboard", accountId] }),
  ]);
  const apply = (p: HoldingPlan, reseed: boolean) => {
    setPlan(p); setError(null);
    if (reseed) setF(fromPlan(p));
    else setF((cur) => ({
      ...cur,
      exits: cur.exits.map((x) => ({ ...x, hit_on: p.exits.find((e) => e.id === x.id)?.hit_on ?? x.hit_on })),
      steps: cur.steps.map((s) => ({ ...s, status: p.steps.find((e) => e.id === s.id)?.status ?? s.status })),
      reviews: cur.reviews.map((r) => {
        const e = p.reviews.find((q) => q.id === r.id);
        return e ? { ...r, done_on: e.done_on, outcome: e.outcome } : r;
      }),
    }));
    void refresh();
  };
  const fail = (e: Error) => setError(e.message);

  const save = useMutation({
    mutationFn: async () => {
      let id = plan?.id;
      if (id == null) {
        // Keep the created plan so a failed save can be retried without a second POST.
        const created = await createPlan(accountId, symbolId);
        id = created.id;
        setPlan(created);
        void refresh();
      }
      return savePlan(accountId, id, bodyOf(f));
    },
    onSuccess: (p) => apply(p, true), onError: fail,
  });
  const remove = useMutation({
    mutationFn: () => deletePlan(accountId, plan!.id),
    onSuccess: async () => { await refresh(); onClose(); }, onError: fail,
  });
  const act = useMutation({ mutationFn: (fn: (id: number) => Promise<HoldingPlan>) => fn(plan!.id),
    onSuccess: (p) => apply(p, false), onError: fail });
  const closeReview = useMutation({
    mutationFn: (v: { id: number; outcome: string }) => closePlanReview(accountId, plan!.id, v.id, v.outcome),
    onSuccess: (p) => apply(p, false), onError: fail,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const err = validate(f);
    setError(err);
    if (!err) save.mutate();
  };
  const cur = plan?.currency;

  return (
    <form id={formId} className="builder plan-editor" onSubmit={submit}>
      <DrawerActions>
        <button className="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save plan</button>
        {plan && (
          <span className="spacer">
            {!confirming
              ? <button type="button" className="link danger-link" onClick={() => setConfirming(true)}><Icon name="trash" />Delete plan</button>
              : (
                <span className="confirm">
                  <p className="small">This deletes the plan and its history. Your holding and its stop stay.</p>
                  <button type="button" className="danger" disabled={remove.isPending} onClick={() => remove.mutate()}><Icon name="trash" />Yes, delete the plan</button>
                  <button type="button" className="link" onClick={() => setConfirming(false)}><Icon name="x" />Keep it</button>
                </span>
              )}
          </span>
        )}
      </DrawerActions>
      {error && <p className="error" role="alert">{error}</p>}
      {plan && <Figures plan={plan} />}
      {positions.length > 0 && (
        <p className="small" data-testid="plan-stops">
          {positions.map((p) => p.stop_price ? `Stop ${price(p.stop_price, p.currency)}` : "No stop").join(" · ")}
          {" "}<span className="muted">(per open {ticker} holding)</span>
        </p>
      )}
      {positions.length > 0 && f.exits.some((x) => x.hit_on) && (
        <button type="button" className="link" onClick={onExit}><Icon name="logout" />Exit now</button>
      )}

      {!f.steps.some(stepLocked) && !f.reviews.some((r) => r.done_on) && !f.exits.some((x) => x.hit_on) && (
        <Templates accountId={accountId} symbolId={symbolId} onUse={(b) => { setF(fromBody(b)); setError(null); }} />
      )}

      <label className="fld">Max value (CAD)
        <input type="number" min="0" step="0.01" value={f.maxValue} onChange={(e) => setF({ ...f, maxValue: e.target.value })} /></label>
      <label className="fld">Max loss (CAD)
        <input type="number" min="0" step="0.01" value={f.maxLoss} onChange={(e) => setF({ ...f, maxLoss: e.target.value })} /></label>
      <label className="fld"><span>Hard exit price{cur ? ` (${cur})` : ""}
        <span className="help">Saved as the stop on every open {ticker} holding. Clearing it leaves existing stops as they are.</span></span>
        <input type="number" min="0" step="0.01" aria-label="Hard exit price" value={f.exitPrice} onChange={(e) => setF({ ...f, exitPrice: e.target.value })} /></label>

      <h4>Thesis exits</h4>
      <p className="muted small">Tick one when it happens; Home then offers to sell the holding.</p>
      {f.exits.map((x, i) => (
        <div className="cond" key={x.id ?? `n${i}`}>
          <input type="text" aria-label={`Thesis exit ${i + 1}`} maxLength={200} value={x.text}
            onChange={(e) => setF({ ...f, exits: replace(f.exits, i, { text: e.target.value }) })} />
          {x.id != null && (
            <button type="button" className="link" disabled={act.isPending}
              aria-label={`${x.hit_on ? "Undo" : "Mark"} thesis exit ${i + 1} hit`}
              onClick={() => act.mutate((id) => hitPlanExit(accountId, id, x.id!, !x.hit_on))}>
              <Icon name={x.hit_on ? "restore" : "check"} />{x.hit_on ? "Undo hit" : "Mark hit"}</button>
          )}
          {x.hit_on && <span className="tag">Hit {x.hit_on}</span>}
          <button type="button" className="link" aria-label={`Remove thesis exit ${i + 1}`}
            onClick={() => setF({ ...f, exits: without(f.exits, i) })}><Icon name="x" />Remove</button>
        </div>
      ))}
      {f.exits.length < MAX && (
        <button type="button" className="link" onClick={() => setF({ ...f, exits: [...f.exits, { text: "", hit_on: null }] })}><Icon name="plus" />Add thesis exit</button>
      )}

      <h4>Add steps</h4>
      <p className="muted small">Cancelling a plan order sends the step back to Ready; use Skip to drop it.</p>
      {f.steps.map((s, i) => {
        const n = i + 1;
        const lock = stepLocked(s);
        const patch = (p: Partial<StepForm>) => setF({ ...f, steps: replace(f.steps, i, p) });
        return (
          <div className="plan-step" role="group" aria-label={`Step ${n}`} key={s.id ?? `n${i}`}>
            <div className="cond">
              <b>Step {n}</b>
              {s.status && <span className="tag">{s.status.toLowerCase()}</span>}
              <input type="number" min="0" step="any" aria-label={`Step ${n} amount`} disabled={lock} value={s.amount}
                onChange={(e) => patch({ amount: e.target.value })} />
              <select aria-label={`Step ${n} amount type`} disabled={lock} value={s.kind}
                onChange={(e) => patch({ kind: e.target.value as "SHARES" | "CAD" })}>
                <option value="SHARES">Shares</option><option value="CAD">CAD</option>
              </select>
            </div>
            <div className="cond">
              <span className="muted small">When</span>
              <select aria-label={`Step ${n} trigger`} disabled={lock} value={s.trig}
                onChange={(e) => patch({ trig: e.target.value as TriggerKind })}>
                <option value="PRICE">Price</option><option value="RULES">Rules</option>
                <option value="DATE">Date</option><option value="EVENT">Event</option>
              </select>
              {s.trig === "PRICE" && (
                <>
                  <select aria-label={`Step ${n} price direction`} disabled={lock} value={s.op}
                    onChange={(e) => patch({ op: e.target.value as "above" | "below" })}>
                    <option value="below">closes below</option><option value="above">closes above</option>
                  </select>
                  <input type="number" min="0" step="0.01" aria-label={`Step ${n} price`} disabled={lock} value={s.value}
                    onChange={(e) => patch({ value: e.target.value })} />
                </>
              )}
              {s.trig === "DATE" && (
                <input type="date" aria-label={`Step ${n} date`} disabled={lock} value={s.on}
                  onChange={(e) => patch({ on: e.target.value })} />
              )}
              {s.trig === "EVENT" && (
                <input type="text" aria-label={`Step ${n} event`} maxLength={200} disabled={lock} value={s.text}
                  onChange={(e) => patch({ text: e.target.value })} />
              )}
            </div>
            {s.trig === "RULES" && (
              lock
                ? <p className="muted small">{s.conds.length} rules, all must hold.</p>
                : <Rules title={`Step ${n} rules (all must hold)`} prefix={`Step ${n} rule`} noun="" rows={s.conds}
                    set={(conds) => patch({ conds })} fresh={newBuy} />
            )}
            <div className="cond">
              {s.id != null && s.trig === "EVENT" && s.status === "WAITING" && (
                <button type="button" className="link" disabled={act.isPending}
                  onClick={() => act.mutate((id) => tickPlanStep(accountId, id, s.id!))}><Icon name="check" />Event happened (step {n})</button>
              )}
              {s.id != null && (s.status === "WAITING" || s.status === "READY") && (
                <button type="button" className="link" disabled={act.isPending}
                  onClick={() => act.mutate((id) => skipPlanStep(accountId, id, s.id!))}><Icon name="skip" />Skip step {n}</button>
              )}
              {!lock && <button type="button" className="link" aria-label={`Remove step ${n}`}
                onClick={() => setF({ ...f, steps: without(f.steps, i) })}><Icon name="x" />Remove</button>}
            </div>
          </div>
        );
      })}
      {f.steps.length < MAX && (
        <button type="button" className="link" onClick={() => setF({ ...f, steps: [...f.steps, blankStep()] })}><Icon name="plus" />Add step</button>
      )}

      <h4>Reviews</h4>
      {f.reviews.map((r, i) => {
        const n = i + 1;
        const lock = r.done_on != null;
        return (
          <div className="plan-step" role="group" aria-label={`Review ${n}`} key={r.id ?? `n${i}`}>
            <div className="cond">
              <input type="date" aria-label={`Review ${n} date`} disabled={lock} value={r.on}
                onChange={(e) => setF({ ...f, reviews: replace(f.reviews, i, { on: e.target.value }) })} />
              <input type="text" aria-label={`Review ${n} note`} maxLength={200} disabled={lock} value={r.note}
                onChange={(e) => setF({ ...f, reviews: replace(f.reviews, i, { note: e.target.value }) })} />
              {!lock && <button type="button" className="link" aria-label={`Remove review ${n}`}
                onClick={() => setF({ ...f, reviews: without(f.reviews, i) })}><Icon name="x" />Remove</button>}
            </div>
            {lock && <p className="muted small">Closed {r.done_on}: {r.outcome}</p>}
            {!lock && r.id != null && (
              <div className="cond">
                <input type="text" aria-label={`Review ${n} outcome`} placeholder="Outcome" maxLength={200} value={r.outcome}
                  onChange={(e) => setF({ ...f, reviews: replace(f.reviews, i, { outcome: e.target.value }) })} />
                <button type="button" className="link" aria-label={`Close review ${n}`}
                  disabled={closeReview.isPending || !r.outcome.trim()}
                  onClick={() => closeReview.mutate({ id: r.id!, outcome: r.outcome.trim() })}><Icon name="check" />Close review</button>
              </div>
            )}
          </div>
        );
      })}
      {f.reviews.length < MAX && (
        <button type="button" className="link"
          onClick={() => setF({ ...f, reviews: [...f.reviews, { on: "", note: "", done_on: null, outcome: "" }] })}><Icon name="plus" />Add review</button>
      )}


      {plan && plan.events.length > 0 && (
        <div className="drawer-sec">
          <h4>History</h4>
          <ul className="plain small">
            {plan.events.map((e) => e.kind === "CLAUDE"
              ? <li key={e.id}>{e.date} · <ByClaude reason={e.text} /> changed the plan{e.text ? `: ${e.text}` : ""}</li>
              : <li key={e.id}>{e.date} · {e.kind}{e.text ? `: ${e.text}` : ""}</li>)}
          </ul>
        </div>
      )}
    </form>
  );
}

/** The holding plan for one stock, in a drawer. Saving creates the plan if there is none yet. */
export default function PlanEditor({ accountId, symbolId, ticker, onClose, positions = [], onExit = () => {} }: {
  accountId: number; symbolId: number; ticker: string; onClose: () => void;
} & Partial<Extra>) {
  const plans = useQuery({ queryKey: ["plans", accountId], queryFn: () => getPlans(accountId) });
  return (
    <Drawer title={`Plan: ${ticker}`} onClose={onClose}>
      {plans.isPending && <p className="muted">Loading…</p>}
      {plans.isError && <p className="error" role="alert">Could not load the plan: {plans.error.message}</p>}
      {plans.data && (
        <Body accountId={accountId} symbolId={symbolId} ticker={ticker} onClose={onClose} positions={positions} onExit={onExit}
          initial={plans.data.find((p) => p.symbol_id === symbolId)} />
      )}
    </Drawer>
  );
}
