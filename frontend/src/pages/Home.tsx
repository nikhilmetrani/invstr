import { useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError, cancelOrder, getDashboard, getHistory, searchSymbols, setStop, skipSignal, upsertSymbol,
  type Dashboard, type HistoryRange, type OrderSide, type OrderView, type SymbolRef,
} from "../api";
import Shell from "../components/Shell";
import OrderTicket, { type TicketSymbol } from "../components/OrderTicket";
import ValueChart from "../components/ValueChart";
import SignalList from "../components/SignalList";
import HoldingsList from "../components/HoldingsList";
import { price } from "../format";

const RANGES: { value: HistoryRange; label: string }[] = [
  { value: "1W", label: "1W" }, { value: "1M", label: "1M" }, { value: "3M", label: "3M" },
  { value: "1Y", label: "1Y" }, { value: "ALL", label: "All" },
];
const SOURCE_NAMES: Record<string, string> = { ibkr: "IBKR", yahoo: "Yahoo" };
const usd = (v: string) => `US${price(v)}`;

interface Ticket { symbol: TicketSymbol; side?: OrderSide; signalId?: number | null; positionId?: number | null; key: string }

function shortDate(iso: string) {
  const d = new Date(`${iso}T00:00:00Z`);
  return `${d.getUTCDate()} ${d.toLocaleString("en-US", { month: "short", timeZone: "UTC" })}`;
}

/** Display only. Since-start dollars from the time-weighted percent: total * p / (100 + p). */
function sinceStartCad(total: string, pctPoints: string): string {
  const t = Number(total), p = Number(pctPoints);
  return String(t * p / (100 + p));
}

function Change({ cad, suffix }: { cad: string; suffix?: string }) {
  const n = Number(cad);
  return <span className={n < 0 ? "dn" : "up"}>{n < 0 ? "▼" : "▲"} {price(String(Math.abs(n)))}{suffix}</span>;
}

function lastRunTile(d: Dashboard) {
  const r = d.last_run;
  if (!r) return { label: "Last run", text: "Not yet", ok: false };
  const label = `Last run · ${shortDate(r.market_date)}`;
  if (r.status !== "OK" || d.problems.length > 0) {
    return { label, text: r.status === "OK" ? "Problems" : r.status === "FAILED" ? "Failed" : "Incomplete", ok: false };
  }
  const names = [...new Set(r.sources.map((s) => SOURCE_NAMES[s.source.toLowerCase()] ?? s.source))];
  return { label, text: ["OK", ...names.length ? [names.join(", ")] : []].join(" · "), ok: true };
}

function Gateway({ g }: { g: NonNullable<Dashboard["gateway"]> }) {
  return (
    <div className="card gateway">
      <h4>IBKR gateway</h4>
      <div className={g.connected ? "up" : "dn"}>{g.connected ? "Connected" : "Not connected"}</div>
      {g.relogin_warning && <div className="s dn">Log in again soon, due {shortDate(g.relogin_due_at.slice(0, 10))}</div>}
    </div>
  );
}

function OpenOrders({ orders, busy, onCancel }: { orders: OrderView[]; busy: boolean; onCancel: (o: OrderView) => void }) {
  return (
    <div>
      {orders.map((o) => (
        <div key={o.id} className="hrow">
          <div className="hrow-main static">
            <span>
              <span className="t">{o.ticker ?? "?"} · {o.side === "BUY" ? "Buy" : "Sell"} {o.shares}</span>
              <span className="s">
                {o.order_type === "LIMIT" && o.limit_price ? `Limit ${price(o.limit_price)}` : "Market"}
                {" · "}{o.tif === "GTC" ? "good till cancelled" : "day order"}
              </span>
            </span>
          </div>
          <button type="button" className="link small" aria-label={`Cancel order ${o.ticker ?? ""}`} disabled={busy}
            onClick={() => onCancel(o)}>Cancel</button>
        </div>
      ))}
    </div>
  );
}

export default function Home() {
  const accountId = Number(useParams().accountId);
  const qc = useQueryClient();
  const [range, setRange] = useState<HistoryRange>("1M");
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [skipped, setSkipped] = useState<Set<number>>(new Set());
  const [q, setQ] = useState("");

  const dash = useQuery({ queryKey: ["dashboard", accountId], queryFn: () => getDashboard(accountId) });
  const history = useQuery({ queryKey: ["history", accountId, range], queryFn: () => getHistory(accountId, range) });
  const refresh = () => qc.invalidateQueries({ queryKey: ["dashboard", accountId] });
  const refreshAll = () => Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["history", accountId] })]);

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

  if (!Number.isInteger(accountId)) return <Shell><p className="error" role="alert">Unknown account.</p></Shell>;
  if (dash.isPending) return <Shell><p className="muted">Loading…</p></Shell>;
  if (dash.isError) return <Shell><p className="error" role="alert">Could not load the account: {dash.error.message}</p></Shell>;

  const d = dash.data;
  const a = d.account;
  const signals = [...d.buy_signals, ...d.sell_signals].filter((s) => !skipped.has(s.id));
  const run = lastRunTile(d);
  const searchError = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  const actionError = skip.error ?? cancel.error ?? pick.error;

  const done = () => { setTicket(null); void refreshAll(); };
  const aside = ticket && (
    <OrderTicket key={ticket.key} accountId={accountId} symbol={ticket.symbol} side={ticket.side}
      signalId={ticket.signalId} positionId={ticket.positionId} onDone={done} onClose={() => setTicket(null)} />
  );
  const selectedSignal = ticket?.signalId ?? null;
  const selectedPosition = ticket && ticket.signalId == null ? ticket.positionId ?? null : null;

  return (
    <Shell aside={aside}>
      <div className="hdr">
        <div>
          <div className="big">{price(a.total_cad)}</div>
          <div className="chg">
            <Change cad={sinceStartCad(a.total_cad, a.change_pct)} suffix={` (${Math.abs(Number(a.change_pct)).toFixed(2)}%)`} />
            {" since start · "}<Change cad={a.today_change_cad} />{" today"}
          </div>
        </div>
        <form className="search" role="search" onSubmit={(e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); }}>
          <input type="search" aria-label="Search stocks" placeholder="Search stocks" value={q}
            onChange={(e) => setQ(e.target.value)} />
        </form>
      </div>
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

      {history.data && history.data.length > 0 && <ValueChart points={history.data} />}
      <div className="tabs" role="group" aria-label="Chart range">
        {RANGES.map((r) => (
          <button key={r.value} type="button" aria-pressed={r.value === range} className={r.value === range ? "on" : undefined}
            onClick={() => setRange(r.value)}>{r.label}</button>
        ))}
      </div>

      {d.problems.length > 0 && (
        <div className="banner" role="alert">
          <b>Needs attention</b>
          <ul className="plain">{d.problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      )}

      <div className="tiles">
        <div className="tile">CAD cash<b>{price(a.cad_cash)}</b></div>
        <div className="tile">USD cash<b>{usd(a.usd_cash)}</b></div>
        <div className="tile">FX fees paid<b>{price(a.fx_fees_cad)}</b></div>
        <div className={run.ok ? "tile ok" : "tile bad"}>{run.label}<b>{run.text}</b></div>
      </div>

      {actionError && <p className="error small" role="status">{actionError.message}</p>}

      <div className="cols">
        <div>
          <h4>Signals{d.last_run ? ` · ${shortDate(d.last_run.market_date)}` : ""}</h4>
          <SignalList signals={signals} selectedId={selectedSignal} busy={skip.isPending}
            onSkip={(s) => skip.mutate(s.id)}
            onOpen={(s) => setTicket({
              symbol: { id: s.symbol_id, ticker: s.ticker, currency: s.currency, exchange: "", last_close: s.close },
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
          <h4>Holdings</h4>
          <HoldingsList positions={d.positions} selectedId={selectedPosition}
            onSaveStop={(p, price) => stop.mutateAsync({ id: p.id, price })}
            onSell={(p) => setTicket({
              symbol: { id: p.symbol_id, ticker: p.ticker, currency: p.currency, exchange: "", last_close: p.last_price },
              side: "SELL", positionId: p.id, key: `pos-${p.id}`,
            })} />
        </div>
      </div>
      {d.ibkr_enabled && d.gateway && <Gateway g={d.gateway} />}
      {d.ibkr_enabled && !d.gateway && <div className="card gateway"><h4>IBKR gateway</h4><div className="muted s">Not checked yet</div></div>}
    </Shell>
  );
}
