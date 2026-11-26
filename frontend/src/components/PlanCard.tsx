import { useState } from "react";
import { Button, Row } from "./ui";
import TickerLink from "./TickerLink";
import Icon from "./Icon";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  closePlanReview, getPlans, previewOrder, skipPlanStep,
  type Currency, type HoldingPlan, type PlanAttention,
} from "../api";
import { price, qty } from "../format";

/** What the Home ticket needs to buy a READY plan step. */
export interface PlanBuy {
  symbolId: number; ticker: string; currency: Currency; shares: string; stop?: string; stepId: number;
}
type StepItem = Extract<PlanAttention, { kind: "STEP" }>;
type ReviewItem = Extract<PlanAttention, { kind: "REVIEW" }>;

const floor4 = (n: number) => Math.floor(n * 1e4 + 1e-6) / 1e4;
const shortDate = (iso: string) => {
  const d = new Date(`${iso}T00:00:00Z`);
  return `${d.getUTCDate()} ${d.toLocaleString("en-US", { month: "short", timeZone: "UTC" })}`;
};

function ReviewRow({ item, busy, onClose }: { item: ReviewItem; busy: boolean; onClose: (outcome: string) => void }) {
  const [outcome, setOutcome] = useState("");
  return (
    <Row title={<><TickerLink symbolId={item.symbol_id} ticker={item.ticker} /> · review due {shortDate(item.on)}</>} meta={item.note ? [item.note] : undefined}
      actions={<>
        <input type="text" aria-label={`Outcome for ${item.ticker} review`} placeholder="Outcome" value={outcome}
          onChange={(e) => setOutcome(e.target.value)} maxLength={200} />
        <Button kind="quiet" size="sm" aria-label={`Close review ${item.ticker}`}
          disabled={busy || !outcome.trim()} onClick={() => onClose(outcome.trim())}><Icon name="check" />Close review</Button>
      </>} />
  );
}

/** Home card: what needs a decision across the account's holding plans. Hidden when empty. */
export default function PlanCard({ accountId, items, usdCad, onBuy, onSell }: {
  accountId: number; items: PlanAttention[]; usdCad: string | null;
  onBuy: (b: PlanBuy) => void; onSell: (symbolId: number) => void;
}) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [buying, setBuying] = useState<number | null>(null);
  const plans = useQuery({ queryKey: ["plans", accountId], queryFn: () => getPlans(accountId) });
  const refresh = () => Promise.all([
    qc.invalidateQueries({ queryKey: ["plans", accountId] }),
    qc.invalidateQueries({ queryKey: ["dashboard", accountId] }),
  ]);
  const skip = useMutation({
    mutationFn: (i: StepItem) => skipPlanStep(accountId, i.plan_id, i.step_id),
    onSuccess: () => void refresh(), onError: (e) => setError(e.message),
  });
  const close = useMutation({
    mutationFn: (v: { i: ReviewItem; outcome: string }) => closePlanReview(accountId, v.i.plan_id, v.i.review_id, v.outcome),
    onSuccess: () => void refresh(), onError: (e) => setError(e.message),
  });

  if (items.length === 0) return null;

  const buy = async (i: StepItem) => {
    setError(null); setBuying(i.step_id);
    try {
      const plan: HoldingPlan | undefined = plans.data?.find((p) => p.id === i.plan_id);
      if (!plan) throw new Error("Plan not loaded yet, try again");
      // The last close in the stock's currency, from a preview of one share.
      const pv = await previewOrder(accountId, { side: "BUY", symbol_id: i.symbol_id, shares: "1" });
      const fx = pv.currency === "USD" ? Number(usdCad) : 1;
      if (!(fx > 0)) throw new Error("No USD/CAD rate yet, try again later");
      const perShare = Number(pv.price_basis) * fx;
      let n = i.amount_kind === "SHARES" ? Number(i.amount) : floor4(Number(i.amount) / perShare);
      if (plan.room_cad != null) n = Math.min(n, floor4(Number(plan.room_cad) / perShare));
      if (!(n > 0)) throw new Error(`${i.ticker}: over your plan cap, nothing to buy`);
      onBuy({
        symbolId: i.symbol_id, ticker: i.ticker, currency: pv.currency, shares: String(n),
        stop: plan.exit_price ?? undefined, stepId: i.step_id,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not prepare the order");
    } finally { setBuying(null); }
  };

  return (
    <section aria-label="Plans" className="plan-card">
      <h4>Plans</h4>
      {items.some((i) => i.kind === "STEP") && (
        <p className="muted small">Cancelling a plan order sends the step back to Ready; use Skip to drop it.</p>
      )}
      {items.map((i) => {
        if (i.kind === "EXIT") return (
          <Row key={`e${i.exit_id}`} title={<><TickerLink symbolId={i.symbol_id} ticker={i.ticker} /> · thesis exit hit</>} meta={[`${i.text} · ${shortDate(i.hit_on)}`]}
            actions={<Button kind="quiet" size="sm" aria-label={`Exit now ${i.ticker}`} onClick={() => onSell(i.symbol_id)}><Icon name="logout" />Exit now</Button>} />
        );
        if (i.kind === "STEP") {
          const n = i.position + 1;
          return (
            <Row key={`s${i.step_id}`} title={<><TickerLink symbolId={i.symbol_id} ticker={i.ticker} /> · step {n} is ready</>}
              meta={[`Buy ${i.amount_kind === "SHARES" ? `${qty(i.amount)} shares` : price(i.amount)}`]}
              actions={<>
                <Button kind="quiet" size="sm" aria-label={`Buy ${i.ticker} step ${n}`}
                  disabled={buying === i.step_id} onClick={() => void buy(i)}><Icon name="buy" />Buy</Button>
                <Button kind="quiet" size="sm" aria-label={`Skip ${i.ticker} step ${n}`}
                  disabled={skip.isPending} onClick={() => skip.mutate(i)}><Icon name="skip" />Skip</Button>
              </>} />
          );
        }
        return <ReviewRow key={`r${i.review_id}`} item={i} busy={close.isPending}
          onClose={(outcome) => close.mutate({ i, outcome })} />;
      })}
      {error && <p className="error small" role="alert">{error}</p>}
    </section>
  );
}
