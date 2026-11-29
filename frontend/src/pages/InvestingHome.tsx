import { useEffect, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  cancelOrder, getAccounts, getDashboard, getHistory, setStop, skipSignal,
  type HistoryRange, type OrderSide, type OrderView,
} from "../api";
import TickerLink from "../components/TickerLink";
import Shell from "../components/Shell";
import OrderTicket, { type TicketSymbol } from "../components/OrderTicket";
import ValueChart from "../components/ValueChart";
import { Button, Notice, Range, Row, SectionHead, Skeleton, StatStrip, Stat } from "../components/ui";
import SignalList from "../components/SignalList";
import HoldingsList from "../components/HoldingsList";
import { useResearch } from "../components/useResearch";
import AccountPanel from "../components/AccountPanel";
import Drawer from "../components/Drawer";
import PageHeader from "../components/PageHeader";
import PlanCard, { type PlanBuy } from "../components/PlanCard";
import PlanEditor from "../components/PlanEditor";
import ScanStrip, { useScanTabInfo } from "../components/ScanStrip";
import HomeTabs, { useHomeTab } from "../components/home/HomeTabs";
import RecentActivity from "../components/home/RecentActivity";
import { Change } from "../components/valueBits";
import { price, qty } from "../format";
import AccountTrades from "../components/AccountTrades";

const usd = (v: string) => `US${price(v)}`;
const SIDE_LABEL: Record<OrderSide, string> = { BUY: "Buy", SELL: "Sell", SHORT: "Short", COVER: "Cover" };

interface Ticket { symbol: TicketSymbol; side?: OrderSide; signalId?: number | null; positionId?: number | null; key: string;
  initialShares?: string; initialStop?: string; planStepId?: number | null }

function shortDate(iso: string) {
  const d = new Date(`${iso}T00:00:00Z`);
  return `${d.getUTCDate()} ${d.toLocaleString("en-US", { month: "short", timeZone: "UTC" })}`;
}

function OpenOrders({ orders, busy, onCancel }: { orders: OrderView[]; busy: boolean; onCancel: (o: OrderView) => void }) {
  return (
    <div className="sec">
      <SectionHead title="Open orders" count={orders.length} />
      {orders.map((o) => (
        <Row key={o.id}
          title={<>{o.ticker ? <TickerLink symbolId={o.symbol_id} ticker={o.ticker} currency={o.currency} /> : "?"} · {SIDE_LABEL[o.side]} {qty(o.shares)}</>}
          meta={[o.order_type === "LIMIT" && o.limit_price ? `Limit ${price(o.limit_price)}` : "Market",
            o.tif === "GTC" ? "good till cancelled" : "day order"]}
          actions={<Button kind="quiet" size="sm" aria-label={`Cancel order ${o.ticker ?? ""}`} disabled={busy}
            onClick={() => onCancel(o)}>Cancel</Button>} />
      ))}
    </div>
  );
}

export default function InvestingHome() {
  const accountId = Number(useParams().accountId);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [range, setRange] = useState<HistoryRange>("1M");
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [skipped, setSkipped] = useState<Set<number>>(new Set());
  const [notice, setNotice] = useState<string | null>(null);
  const [planFor, setPlanFor] = useState<{ symbolId: number; ticker: string } | null>(null);

  const dash = useQuery({ queryKey: ["dashboard", accountId], queryFn: () => getDashboard(accountId) });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const history = useQuery({ queryKey: ["history", accountId, range], queryFn: () => getHistory(accountId, range) });
  // A notification can link to #holding-<symbol_id>: open the Open tab, scroll to the row and flash it.
  const { hash } = useLocation();
  const loaded = dash.isSuccess;
  const scanInfo = useScanTabInfo(accountId);
  const dd = dash.data;
  const nextCount = dd ? dd.plan_attention.length + dd.buy_signals.length + dd.sell_signals.length + dd.pending_orders.length : 0;
  const [tab, setTab] = useHomeTab(accountId, nextCount, !loaded ? null : hash.startsWith("#holding-") ? "open" : null, loaded);
  useEffect(() => {
    if (!loaded || tab !== "open" || !hash.startsWith("#holding-")) return;
    const el = document.getElementById(hash.slice(1));
    if (!el) return;
    el.scrollIntoView?.({ block: "center" });
    el.classList.add("flash");
    const t = setTimeout(() => el.classList.remove("flash"), 2000);
    return () => { clearTimeout(t); el.classList.remove("flash"); };
  }, [hash, loaded, tab]);
  const refresh = () => qc.invalidateQueries({ queryKey: ["dashboard", accountId] });
  const refreshAll = () => Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["history", accountId] }),
    qc.invalidateQueries({ queryKey: ["plans", accountId] })]);

  const skip = useMutation({
    mutationFn: (id: number) => skipSignal(accountId, id),
    onSuccess: (_r, id) => { setSkipped((s) => new Set(s).add(id)); void refresh(); },
  });
  const cancel = useMutation({ mutationFn: (id: number) => cancelOrder(accountId, id), onSuccess: () => void refresh() });
  const stop = useMutation({
    mutationFn: (v: { id: number; price: string | null }) => setStop(accountId, v.id, v.price),
    onSuccess: () => void refresh(),
  });
  const investing = (accounts.data?.find((x) => x.id === accountId)?.kind ?? "INVESTING") === "INVESTING";
  const holdResearch = useResearch(accountId, investing ? (dash.data?.positions ?? []).map((p) => p.symbol_id) : []);
  const sigResearch = useResearch(accountId,
    investing ? [...(dash.data?.buy_signals ?? []), ...(dash.data?.sell_signals ?? [])].map((s) => s.symbol_id) : []);

  if (!Number.isInteger(accountId)) return <Shell><p className="error" role="alert">Unknown account.</p></Shell>;
  if (dash.isPending) return <Shell><Skeleton lines={6} /></Shell>;
  if (dash.isError) return <Shell><Notice tone="bad" title="Could not load the account">{dash.error.message}</Notice></Shell>;

  const d = dash.data;
  const a = d.account;
  const signals = [...d.buy_signals, ...d.sell_signals].filter((s) => !skipped.has(s.id));
  const me = accounts.data?.find((x) => x.id === accountId);
  const actionError = skip.error ?? cancel.error;
  const shorts = Number(a.short_cad ?? 0) !== 0;
  // With shorts, total minus cash would count the collateral as invested: show the longs' value.
  const invested = shorts ? Number(a.long_cad) : Math.round((Number(a.total_cad) - Number(a.cad_cash) - Number(a.usd_cash) * Number(a.usd_cad)) * 100) / 100 + 0;

  const done = () => { setTicket(null); void refreshAll(); };
  const buyPlanStep = (b: PlanBuy) => setTicket({
    symbol: { id: b.symbolId, ticker: b.ticker, currency: b.currency, exchange: "", last_close: null },
    side: "BUY", key: `plan-step-${b.stepId}`, initialShares: b.shares, initialStop: b.stop, planStepId: b.stepId,
  });
  const sellPlanStock = (symbolId: number) => {
    // Plans are long only: a short in the stock is never sold from a plan exit.
    const held = d.positions.filter((p) => p.symbol_id === symbolId && p.direction === "LONG");
    if (held.length === 0) { setNotice("You no longer hold that stock, so there is nothing to sell."); return; }
    setNotice(null);
    const p = held[0];
    setTicket({
      symbol: { id: p.symbol_id, ticker: p.ticker, currency: p.currency, exchange: p.exchange, last_close: p.last_price },
      side: "SELL", positionId: held.length === 1 ? p.id : null, key: `plan-exit-${symbolId}`,
    });
  };
  const selectedSignal = ticket?.signalId ?? null;
  const selectedPosition = ticket && ticket.signalId == null ? ticket.positionId ?? null : null;

  return (
    <Shell>
      <PageHeader title={me?.name ?? "Account"}
        sub={me?.platform ? `${me.platform} · paper copy, nothing is really traded` : "Paper trading, nothing is really traded"}>
        <Button disabled={!me} onClick={() => setSettingsOpen(true)}>Settings</Button>
      </PageHeader>

      <div className="home">
      <div className="hero-head">
        <div>
          <div className="hero-value">{price(a.total_cad)}</div>
          <div className="hero-sub">
            <Change cad={a.since_start_cad} suffix={` (${Number(a.change_pct) < 0 ? "-" : "+"}${Math.abs(Number(a.change_pct)).toFixed(2)}%) since start`} />
            {" "}
            <span className="mute"><Change cad={a.today_change_cad} />{" today"}</span>
          </div>
        </div>
        <Range value={range} onChange={setRange} />
      </div>
      {history.data && history.data.length > 1
        ? <ValueChart points={history.data} />
        : <div className="chart-empty">The chart fills in after a few daily price updates.</div>}

      <StatStrip>
        <Stat label="Buying power" value={price(a.buying_power.CAD)} sub={usd(a.buying_power.USD)} />
        <Stat label="CAD cash" value={price(a.cad_cash)} />
        <Stat label="USD cash" value={usd(a.usd_cash)} />
        <Stat label="Invested" value={price(String(invested))}
          sub={`${d.positions.length} ${d.positions.length === 1 ? "holding" : "holdings"} · FX fees ${price(a.fx_fees_cad)}`} />
        {shorts && <Stat label="Shorts" value={price(a.short_cad)} sub="to buy back" />}
        {shorts && <Stat label="Collateral held" value={price(a.collateral_cad)} sub="not spendable" />}
      </StatStrip>

      {notice && <p className="muted small" role="status">{notice}</p>}
      {actionError && <p className="error small" role="status">{actionError.message}</p>}

      <HomeTabs value={tab} onChange={setTab} info={{
        open: { count: d.positions.length },
        next: { count: d.plan_attention.length + signals.length + d.pending_orders.length },
        scan: scanInfo,
      }}>
        {tab === "open" && (
          <HoldingsList bare research={investing ? holdResearch.api : undefined} positions={d.positions} selectedId={selectedPosition} planSymbolIds={d.plan_symbol_ids}
            onPlan={(p) => setPlanFor({ symbolId: p.symbol_id, ticker: p.ticker })}
            onSaveStop={(p, price) => stop.mutateAsync({ id: p.id, price })}
            onSell={(p) => setTicket({
              symbol: { id: p.symbol_id, ticker: p.ticker, currency: p.currency, exchange: p.exchange, last_close: p.last_price },
              side: "SELL", positionId: p.id, key: `pos-${p.id}`,
            })}
            onCover={(p) => setTicket({
              symbol: { id: p.symbol_id, ticker: p.ticker, currency: p.currency, exchange: p.exchange, last_close: p.last_price },
              side: "COVER", positionId: p.id, key: `pos-${p.id}`,
            })} />
        )}
        {tab === "next" && (
          <div className="stack">
            <PlanCard accountId={accountId} items={d.plan_attention} usdCad={a.usd_cad}
              onBuy={buyPlanStep} onSell={sellPlanStock} />
            {a.auto_trade && (
              <p className="muted small">Trades its signals automatically. Signals left here weren't bought (not enough cash or room).</p>
            )}
            <SignalList runDate={d.last_run?.market_date} research={investing ? sigResearch.api : undefined} signals={signals}
              heading={`${signals.length}${d.last_run ? ` · ${shortDate(d.last_run.market_date)}` : ""}`}
              selectedId={selectedSignal} busy={skip.isPending}
              onSkip={(s) => skip.mutate(s.id)}
              onOpen={(s) => setTicket({
                symbol: { id: s.symbol_id, ticker: s.ticker, currency: s.currency, exchange: s.exchange, last_close: s.close },
                side: s.side, signalId: s.id, positionId: s.position_id, key: `sig-${s.id}`,
              })} />
            {d.pending_orders.length > 0 && (
              <OpenOrders orders={d.pending_orders} busy={cancel.isPending} onCancel={(o) => cancel.mutate(o.id)} />
            )}
          </div>
        )}
        {tab === "activity" && <RecentActivity accountId={accountId} lastRun={d.last_run} />}
        {tab === "trades" && <AccountTrades accountId={accountId} kind="INVESTING" />}
        {tab === "scan" && (
          <ScanStrip accountId={accountId} onSettings={() => setSettingsOpen(true)} empty
            onPick={(symbol, side) => setTicket({ symbol, side, key: `scan-${symbol.id}` })} />
        )}
      </HomeTabs>
      </div>
      {planFor && <PlanEditor accountId={accountId} symbolId={planFor.symbolId} ticker={planFor.ticker}
        onClose={() => setPlanFor(null)}
        positions={d.positions.filter((p) => p.symbol_id === planFor.symbolId)}
        onExit={() => { const id = planFor.symbolId; setPlanFor(null); sellPlanStock(id); }} />}
      {ticket && (
        <OrderTicket key={ticket.key} accountId={accountId} symbol={ticket.symbol} side={ticket.side}
          signalId={ticket.signalId} positionId={ticket.positionId}
          initialShares={ticket.initialShares} initialStop={ticket.initialStop} planStepId={ticket.planStepId} onDone={done} onClose={() => setTicket(null)} />
      )}
      {holdResearch.ui}
      {sigResearch.ui}
      {settingsOpen && (
        <Drawer title={`${me?.name ?? "Account"} settings`} onClose={() => setSettingsOpen(false)}>
          <AccountPanel id={accountId} name={me?.name ?? "Account"} kind={me?.kind ?? "INVESTING"}
            onDeleted={() => { setSettingsOpen(false); navigate("/"); }} />
        </Drawer>
      )}
    </Shell>
  );
}
