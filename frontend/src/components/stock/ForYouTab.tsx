import { Fragment, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  getStockHistory, sellNow, setStop, type BuyCheck, type PositionView, type StockHistory, type StockStrategy, type StockSummary,
} from "../../api";
import { setLastAccount } from "../../account";
import { gainIn, money, pctPoints, priceIn, qty, sideName } from "../../format";
import { sellCheckLines } from "../HoldingsList";
import { closeNowLabel } from "../day/DayPositions";
import { useDayLive } from "../day/useDayLive";
import { Button, Empty, Notice, OverflowMenu, Row, SectionHead, Skeleton, Tag } from "../ui";

const tone = (v: string | null) => (v == null || Number(v) === 0 ? undefined : Number(v) > 0 ? "up" : "dn");

/** One condition line: "✓ RSI 14 < 30 (now 28.6)" when met, else "needs RSI 14 < 30, now 37.4". */
export function conditionLine(c: { text: string; value: string; met: boolean }): string {
  return c.met ? `✓ ${c.text} (now ${c.value})` : `needs ${c.text}, now ${c.value}`;
}

function PositionRows({ s, accountId, onSell, onPlan, planned }: {
  s: StockSummary; accountId: number; onSell: (p: PositionView) => void; onPlan: () => void; planned: boolean;
}) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<number | null>(null);
  const [stop, setStopText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (v: { id: number; price: string | null }) => setStop(accountId, v.id, v.price),
    onSuccess: () => { setEditing(null); void qc.invalidateQueries({ queryKey: ["stock", s.symbol.id] }); },
    onError: (e) => setError(e instanceof Error ? e.message : "Could not save the stop"),
  });
  return (
    <>
      {s.positions.map((p) => {
        const checks = sellCheckLines(p);
        const cost = Number(p.avg_cost) * Number(p.shares);
        const pnl = p.unrealized_pnl;
        const pct = pnl != null && cost > 0 ? (Number(pnl) / cost) * 100 : null;
        return (
          <Fragment key={p.id}>
            <Row title={<>{p.ticker}{p.direction === "SHORT" && <Tag tone="down">Short</Tag>}{p.source !== "APP" && <Tag>Imported</Tag>}{planned && <Tag>Plan</Tag>}</>}
              meta={[`${qty(p.shares)} sh`, `avg ${priceIn(p.avg_cost, p.currency)}`,
                p.stop_price ? `stop ${priceIn(p.stop_price, p.currency)}` : "no stop"]}
              lines={checks.map((l, k) => <span key={k} className="faint">{l}</span>)}
              num={p.market_value ? priceIn(p.market_value, p.currency) : "n/a"}
              sub={pnl != null ? <span className={tone(pnl)}>{gainIn(pnl, p.currency)}{pct != null && ` · ${pctPoints(String(pct))}`}</span> : undefined}
              actions={<OverflowMenu label={`Menu for ${p.ticker}`} items={[
                p.direction === "SHORT"
                  ? { label: "Cover", icon: "buy", onSelect: () => onSell(p) }
                  : { label: "Sell", icon: "sell", onSelect: () => onSell(p) },
                { label: "Edit stop", icon: "edit", onSelect: () => { setEditing(p.id); setStopText(p.stop_price ?? ""); setError(null); } },
                { label: "Plan", icon: "list", onSelect: onPlan },
              ]} />} />
            {editing === p.id && (
              <form className="stopform" onSubmit={(e) => { e.preventDefault(); save.mutate({ id: p.id, price: stop.trim() || null }); }}>
                <label>Stop price <input type="number" step="0.01" min="0" value={stop} onChange={(e) => setStopText(e.target.value)} /></label>
                <Button type="submit" kind="primary" size="sm" icon="save" disabled={save.isPending}>Save stop</Button>
                {p.stop_price && <Button kind="quiet" size="sm" icon="x" onClick={() => save.mutate({ id: p.id, price: null })}>Remove stop</Button>}
                <Button kind="quiet" size="sm" icon="x" onClick={() => setEditing(null)}>Cancel</Button>
                {error && <span className="error small" role="alert">{error}</span>}
              </form>
            )}
          </Fragment>
        );
      })}
    </>
  );
}

/** A DAY account's position and today's trades in this stock. */
function DayRows({ s, accountId, onBuy }: { s: StockSummary; accountId: number; onBuy: () => void }) {
  const qc = useQueryClient();
  const live = useDayLive(accountId);
  const sell = useMutation({
    mutationFn: (id: number) => sellNow(accountId, id),
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: ["day-live", accountId] }),
      qc.invalidateQueries({ queryKey: ["stock", s.symbol.id] }),
    ]),
  });
  if (live.isPending) return <Skeleton lines={2} />;
  if (live.isError) return <p className="error small" role="alert">{live.error.message}</p>;
  const positions = live.data.positions.filter((p) => p.symbol_id === s.symbol.id);
  const trades = live.data.trades.filter((t) => t.symbol_id === s.symbol.id);
  return (
    <>
      {sell.isError && <p className="error small" role="alert">{sell.error.message}</p>}
      {positions.length === 0 && (
        <Empty title={`You don't hold ${s.symbol.ticker} right now.`} action={<Button size="sm" icon="buy" onClick={onBuy}>Buy</Button>}>
          Day orders are brackets with a stop and a target.
        </Empty>
      )}
      {positions.map((p) => (
        <Row key={p.id} title={<>{p.ticker}{p.direction === "SHORT" && <Tag tone="down">Short</Tag>}</>}
          meta={[`${qty(p.shares)} sh`, `entry ${priceIn(p.entry, p.currency)}`, p.stop ? `stop ${priceIn(p.stop, p.currency)}` : "no stop",
            ...(p.target ? [`target ${priceIn(p.target, p.currency)}`] : [])]}
          num={p.last ? priceIn(p.last, p.currency) : "n/a"}
          sub={p.pnl != null ? <span className={tone(p.pnl)}>{gainIn(p.pnl, p.currency)}</span> : undefined}
          actions={<Button kind="quiet" size="sm" icon={p.direction === "SHORT" ? "buy" : "sell"} aria-label={`${closeNowLabel(p)} ${p.ticker}`}
            disabled={sell.isPending} onClick={() => sell.mutate(p.id)}>{closeNowLabel(p)}</Button>} />
      ))}
      {trades.length > 0 && <SectionHead title="Today's trades" count={trades.length} />}
      {trades.map((t) => (
        <Row key={t.id} compact title={<>{`${t.time ?? ""} ${t.ticker}`.trim()}{t.side === "COVER" && <Tag tone="down">Short</Tag>}</>}
          meta={[`${qty(t.shares)} sh`,
            // A cover's `buy` is the short's entry and `sell` the cover price: entry → exit either way.
            `${t.side === "COVER" ? "shorted" : "bought"} ${t.buy ? priceIn(t.buy, t.currency) : "n/a"} → ${t.side === "COVER" ? "covered" : "sold"} ${priceIn(t.sell, t.currency)}`,
            t.reason.toLowerCase()]}
          num={t.pnl != null ? <span className={tone(t.pnl)}>{gainIn(t.pnl, t.currency)}</span> : "n/a"} />
      ))}
    </>
  );
}

function checkLines(c: BuyCheck): string[] {
  if (c.kind === "rules_only") return [c.text];
  if (c.kind === "no_data") return ["Not enough price history to check"];
  return c.conditions.map(conditionLine);
}

function StrategyRow({ st }: { st: StockStrategy }) {
  const sig = st.signal;
  const allMetNoSignal = st.check.kind === "rule" && st.check.all_met && !sig;
  return (
    <Row title={<>{st.strategy}
      {sig && <Tag tone={sig.side === "BUY" || sig.side === "COVER" ? "up" : "down"}>{sideName(sig.side)} signal</Tag>}
      {sig?.fundable === false && <Tag tone="warn" title={sig.unfundable_reason ?? undefined}>No room</Tag>}
      {!st.assigned && <Tag>Not assigned</Tag>}</>}
      meta={sig?.indicator_value != null ? [`value ${sig.indicator_value}`] : undefined}
      lines={[...checkLines(st.check), ...(allMetNoSignal ? ["All rules are met; no signal on the last run"] : [])]
        .map((l, i) => <span key={i} className="faint">{l}</span>)} />
  );
}

const VERB = { BUY: "Bought", SELL: "Sold", SHORT: "Shorted", COVER: "Covered", IMPORT: "Imported" } as const;

function History({ symbolId }: { symbolId: number }) {
  const h = useQuery<StockHistory>({ queryKey: ["stock-history", symbolId], queryFn: () => getStockHistory(symbolId) });
  if (h.isPending) return <Skeleton lines={2} />;
  if (h.isError) return <p className="error small" role="alert">{h.error.message}</p>;
  const { rows, replays } = h.data;
  if (!rows.length && !replays.length) return <p className="muted small">No trades in this stock yet.</p>;
  return (
    <>
      {rows.map((r, i) => (
        <Row key={i} compact title={`${VERB[r.kind]} ${qty(r.shares)} sh`}
          meta={[r.account_name, r.at, `at ${priceIn(r.price, r.currency)}`]} num={priceIn(r.amount, r.currency)} />
      ))}
      {replays.map((r) => (
        <Row key={`r${r.replay_id}`} compact
          title={<Link to={`/replays/${r.replay_id}`}>{`${r.name} traded it ${r.trades} ${r.trades === 1 ? "time" : "times"} in its ${r.months}-month replay`}</Link>}
          num={r.return_pct != null ? <span className={tone(r.return_pct)}>{pctPoints(r.return_pct)}</span> : undefined} />
      ))}
    </>
  );
}

/** Your position, what your strategies say and your history for this stock. */
export default function ForYouTab({ s, accountId, accountName, all, onAll, onBuy, onSell, onPlan }: {
  s: StockSummary; accountId: number; accountName: string | null; all: boolean; onAll: (v: boolean) => void;
  onBuy: () => void; onSell: (p: PositionView) => void; onPlan: () => void;
}) {
  const navigate = useNavigate();
  const loc = useLocation();
  const [everywhere, setEverywhere] = useState(false);
  const day = s.account.kind === "DAY";
  const sym = s.symbol;
  const plan = s.plan;
  const strategies = [...s.strategies].sort((a, b) => Number(b.assigned) - Number(a.assigned));
  const switchTo = (id: number) => { setLastAccount(id); navigate(`${loc.pathname}${loc.search}`, { replace: true }); };
  const away = s.held_elsewhere;

  return (
    <div className="for-you stack">
      {!day && s.positions.length === 0 && away.length > 0 && (
        <Notice tone="idle" title={`Held in ${away.map((a) => `${a.account_name} (${qty(a.shares)} shares)`).join(", ")}`}
          action={<>{away.map((a) => (
            <Button key={a.account_id} size="sm" onClick={() => switchTo(a.account_id)}>
              {away.length === 1 ? "Switch to that account" : `Switch to ${a.account_name}`}</Button>
          ))}</>}>
          {" "}You don't hold {sym.ticker} in {accountName ?? "this account"}.
        </Notice>
      )}
      <div className="sec">
        <SectionHead title="Your position" count={day ? undefined : s.positions.length}>
          {!day && <label className="small"><input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} /> All accounts</label>}
        </SectionHead>
        {day ? <DayRows s={s} accountId={accountId} onBuy={onBuy} /> : (
          <>
            {s.positions.length === 0 && (
              <Empty title={`You don't hold ${sym.ticker} in ${accountName ?? "this account"}.`}
                action={<Button size="sm" icon="buy" onClick={onBuy}>Buy</Button>} />
            )}
            <PositionRows s={s} accountId={accountId} onSell={onSell} onPlan={onPlan} planned={plan !== null} />
            {everywhere && away.map((a) => (
              <Row key={a.account_id} compact title={a.account_name} meta={[`${qty(a.shares)} sh`]}
                actions={<Link className="btn btn-quiet btn-sm" to={`/a/${a.account_id}#holding-${sym.id}`}
                  aria-label={`Open ${a.account_name} holding`}>Open</Link>} />
            ))}
            {plan && (
              <Row title="Holding plan"
                meta={[plan.max_value_cad ? `cap ${money(plan.max_value_cad, "CAD")}` : "no cap", plan.room_cad ? `room ${money(plan.room_cad, "CAD")}` : "",
                  plan.exit_price ? `hard exit ${priceIn(plan.exit_price, sym.currency)}` : "no hard exit",
                  plan.next_step ? `next: ${plan.next_step.status.toLowerCase()} add of ${plan.next_step.amount_kind === "CAD" ? money(plan.next_step.amount, "CAD") : `${qty(plan.next_step.amount)} sh`}` : "no steps left"].filter(Boolean)}
                actions={<Button kind="quiet" size="sm" icon="list" onClick={onPlan}>Open plan</Button>} />
            )}
          </>
        )}
      </div>
      <div className="sec">
        <SectionHead title="What your strategies say" count={strategies.length}>
          <Button kind="quiet" size="sm" onClick={() => onAll(!all)}>{all ? "Show assigned only" : "Show all strategies"}</Button>
        </SectionHead>
        {strategies.length === 0 && <p className="muted small">No active strategy is assigned to this account.</p>}
        {strategies.map((st) => <StrategyRow key={st.strategy_id} st={st} />)}
      </div>
      <div className="sec">
        <SectionHead title="Your history" />
        <History symbolId={sym.id} />
      </div>
    </div>
  );
}
