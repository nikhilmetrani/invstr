import { useEffect, useState, type FormEvent } from "react";
import Icon from "../components/Icon";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError, cancelOrder, getAccounts, getDashboard, getHistory, searchSymbols, setStop, skipSignal, upsertSymbol,
  type HistoryRange, type OrderSide, type OrderView, type SymbolRef,
} from "../api";
import Shell from "../components/Shell";
import OrderTicket, { type TicketSymbol } from "../components/OrderTicket";
import ValueChart from "../components/ValueChart";
import SignalList from "../components/SignalList";
import HoldingsList from "../components/HoldingsList";
import { useResearch } from "../components/useResearch";
import AccountPanel from "../components/AccountPanel";
import Drawer from "../components/Drawer";
import PageHeader from "../components/PageHeader";
import PlanCard, { type PlanBuy } from "../components/PlanCard";
import PlanEditor from "../components/PlanEditor";
import ScanStrip from "../components/ScanStrip";
import { price, qty } from "../format";

const RANGES: { value: HistoryRange; label: string }[] = [
  { value: "1W", label: "1W" }, { value: "1M", label: "1M" }, { value: "3M", label: "3M" },
  { value: "1Y", label: "1Y" }, { value: "ALL", label: "All" },
];
const usd = (v: string) => `US${price(v)}`;

interface Ticket { symbol: TicketSymbol; side?: OrderSide; signalId?: number | null; positionId?: number | null; key: string;
  initialShares?: string; initialStop?: string; planStepId?: number | null }

function shortDate(iso: string) {
  const d = new Date(`${iso}T00:00:00Z`);
  return `${d.getUTCDate()} ${d.toLocaleString("en-US", { month: "short", timeZone: "UTC" })}`;
}

function Change({ cad, suffix }: { cad: string; suffix?: string }) {
  const n = Number(cad);
  return <span className={n < 0 ? "dn" : "up"}>{n < 0 ? "▼" : "▲"} {price(String(Math.abs(n)))}{suffix}</span>;
}

function OpenOrders({ orders, busy, onCancel }: { orders: OrderView[]; busy: boolean; onCancel: (o: OrderView) => void }) {
  return (
    <div>
      {orders.map((o) => (
        <div key={o.id} className="hrow">
          <div className="hrow-main static">
            <span>
              <span className="t">{o.ticker ?? "?"} · {o.side === "BUY" ? "Buy" : "Sell"} {qty(o.shares)}</span>
              <span className="s">
                {o.order_type === "LIMIT" && o.limit_price ? `Limit ${price(o.limit_price)}` : "Market"}
                {" · "}{o.tif === "GTC" ? "good till cancelled" : "day order"}
              </span>
            </span>
          </div>
          <button type="button" className="link small" aria-label={`Cancel order ${o.ticker ?? ""}`} disabled={busy}
            onClick={() => onCancel(o)}><Icon name="x" />Cancel</button>
        </div>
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
  const [q, setQ] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [planFor, setPlanFor] = useState<{ symbolId: number; ticker: string } | null>(null);

  const dash = useQuery({ queryKey: ["dashboard", accountId], queryFn: () => getDashboard(accountId) });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const history = useQuery({ queryKey: ["history", accountId, range], queryFn: () => getHistory(accountId, range) });
  // A notification can link to #holding-<symbol_id>: scroll to the row and flash it.
  const { hash } = useLocation();
  const loaded = dash.isSuccess;
  useEffect(() => {
    if (!loaded || !hash.startsWith("#holding-")) return;
    const el = document.getElementById(hash.slice(1));
    if (!el) return;
    el.scrollIntoView?.({ block: "center" });
    el.classList.add("flash");
    const t = setTimeout(() => el.classList.remove("flash"), 2000);
    return () => { clearTimeout(t); el.classList.remove("flash"); };
  }, [hash, loaded]);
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
  const search = useMutation({ mutationFn: searchSymbols });
  const pick = useMutation({
    mutationFn: (r: SymbolRef) => upsertSymbol(r),
    onSuccess: (s) => {
      setTicket({ symbol: { id: s.id, ticker: s.ticker, currency: s.currency, exchange: s.exchange, last_close: null },
        side: "BUY", key: `search-${s.id}` });
      search.reset(); setQ("");
    },
  });

  const investing = (accounts.data?.find((x) => x.id === accountId)?.kind ?? "INVESTING") === "INVESTING";
  const holdResearch = useResearch(accountId, investing ? (dash.data?.positions ?? []).map((p) => p.symbol_id) : []);
  const sigResearch = useResearch(accountId,
    investing ? [...(dash.data?.buy_signals ?? []), ...(dash.data?.sell_signals ?? [])].map((s) => s.symbol_id) : []);

  if (!Number.isInteger(accountId)) return <Shell><p className="error" role="alert">Unknown account.</p></Shell>;
  if (dash.isPending) return <Shell><p className="muted">Loading…</p></Shell>;
  if (dash.isError) return <Shell><p className="error" role="alert">Could not load the account: {dash.error.message}</p></Shell>;

  const d = dash.data;
  const a = d.account;
  const signals = [...d.buy_signals, ...d.sell_signals].filter((s) => !skipped.has(s.id));
  const me = accounts.data?.find((x) => x.id === accountId);
  const searchError = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  const actionError = skip.error ?? cancel.error ?? pick.error;

  const done = () => { setTicket(null); void refreshAll(); };
  const buyPlanStep = (b: PlanBuy) => setTicket({
    symbol: { id: b.symbolId, ticker: b.ticker, currency: b.currency, exchange: "", last_close: null },
    side: "BUY", key: `plan-step-${b.stepId}`, initialShares: b.shares, initialStop: b.stop, planStepId: b.stepId,
  });
  const sellPlanStock = (symbolId: number) => {
    const held = d.positions.filter((p) => p.symbol_id === symbolId);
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
        <form className="search" role="search" onSubmit={(e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); }}>
          <input type="search" aria-label="Search stocks" placeholder="Search stocks" value={q}
            onChange={(e) => setQ(e.target.value)} />
        </form>
        <button type="button" className="ghost" disabled={!me} onClick={() => setSettingsOpen(true)}><Icon name="settings" />Settings</button>
      </PageHeader>
      {(searchError || search.data) && (
        <div className="results">
          {searchError && <p className="error small">{searchError}</p>}
          {search.data?.length === 0 && <p className="muted small">No matches.</p>}
          {search.data?.map((r) => (
            <button type="button" key={`${r.ticker}-${r.currency}-${r.exchange}`} className="result"
              disabled={pick.isPending} onClick={() => pick.mutate(r)}>
              <b>{r.ticker}</b> <span className="muted">{r.exchange} · {r.currency}</span>
            </button>
          ))}
        </div>
      )}

      <div className="value">
        <div className="big">{price(a.total_cad)}</div>
        <div className="chg">
          <Change cad={a.since_start_cad} suffix={` (${Number(a.change_pct) < 0 ? "-" : "+"}${Math.abs(Number(a.change_pct)).toFixed(2)}%)`} />
          {" since start · "}<Change cad={a.today_change_cad} />{" today"}
        </div>
      </div>

      <div className="chart-head">
        <div className="tabs" role="group" aria-label="Chart range">
          {RANGES.map((r) => (
            <button key={r.value} type="button" aria-pressed={r.value === range} className={r.value === range ? "on" : undefined}
              onClick={() => setRange(r.value)}>{r.label}</button>
          ))}
        </div>
      </div>
      {history.data && history.data.length > 1
        ? <ValueChart points={history.data} />
        : <div className="chart-empty">The chart fills in after a few daily price updates.</div>}

      <div className="tiles">
        <div className="tile">CAD cash<b>{price(a.cad_cash)}</b></div>
        <div className="tile">USD cash<b>{usd(a.usd_cash)}</b></div>
        <div className="tile">Buying power<b>{price(a.buying_power.CAD)}</b>
          <span className="sub">{usd(a.buying_power.USD)}</span></div>
        <div className="tile">FX fees paid<b>{price(a.fx_fees_cad)}</b></div>
      </div>

      {notice && <p className="muted small" role="status">{notice}</p>}
      {actionError && <p className="error small" role="status">{actionError.message}</p>}

      <div className="cols">
        <div>
          <h4>Signals{d.last_run ? ` · ${shortDate(d.last_run.market_date)}` : ""}</h4>
          {(me?.kind ?? "INVESTING") === "INVESTING" && (
            <ScanStrip accountId={accountId} onSettings={() => setSettingsOpen(true)}
              onPick={(symbol) => setTicket({ symbol, side: "BUY", key: `scan-${symbol.id}` })} />
          )}
          {a.auto_trade && (
            <p className="muted small">Trades its signals automatically. Signals left here weren't bought (not enough cash or room).</p>
          )}
          <SignalList runDate={d.last_run?.market_date} research={investing ? sigResearch.api : undefined} signals={signals} selectedId={selectedSignal} busy={skip.isPending}
            onSkip={(s) => skip.mutate(s.id)}
            onOpen={(s) => setTicket({
              symbol: { id: s.symbol_id, ticker: s.ticker, currency: s.currency, exchange: s.exchange, last_close: s.close },
              side: s.side, signalId: s.id, positionId: s.position_id, key: `sig-${s.id}`,
            })} />
          {d.pending_orders.length > 0 && (
            <>
              <h4 className="gap">Open orders</h4>
              <OpenOrders orders={d.pending_orders} busy={cancel.isPending} onCancel={(o) => cancel.mutate(o.id)} />
            </>
          )}
        </div>
        <div>
          <PlanCard accountId={accountId} items={d.plan_attention} usdCad={a.usd_cad}
            onBuy={buyPlanStep} onSell={sellPlanStock} />
          <h4>Holdings</h4>
          <HoldingsList research={investing ? holdResearch.api : undefined} positions={d.positions} selectedId={selectedPosition} planSymbolIds={d.plan_symbol_ids}
            onPlan={(p) => setPlanFor({ symbolId: p.symbol_id, ticker: p.ticker })}
            onSaveStop={(p, price) => stop.mutateAsync({ id: p.id, price })}
            onSell={(p) => setTicket({
              symbol: { id: p.symbol_id, ticker: p.ticker, currency: p.currency, exchange: p.exchange, last_close: p.last_price },
              side: "SELL", positionId: p.id, key: `pos-${p.id}`,
            })} />
        </div>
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
