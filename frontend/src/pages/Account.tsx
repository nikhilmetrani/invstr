import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addWatchlistItem, convert, deposit, getAccount, getHistory, getLedger, getWatchlists,
  placeOrder, searchSymbols, ApiError,
  type Currency, type PositionView, type SymbolRef,
} from "../api";
import { gain, money, price } from "../format";
import AccountChart from "../components/AccountChart";

function daysHeld(opened: string): number {
  return Math.max(0, Math.floor((Date.now() - new Date(opened).getTime()) / 86_400_000));
}

function Holdings({ ccy, rows, onSell, busy }: {
  ccy: Currency; rows: PositionView[]; onSell: (p: PositionView) => void; busy: boolean;
}) {
  return (
    <>
      <h3>{ccy} holdings</h3>
      {rows.length === 0 ? <p className="muted">None.</p> : (
        <div className="scroll">
          <table>
            <thead><tr><th>Stock</th><th>Shares</th><th>Avg cost</th><th>Last</th><th>Stop</th>
              <th>Gain/loss ({ccy})</th><th>Days held</th><th>Strategy</th><th></th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id}>
                  <td>{p.ticker}</td><td>{p.shares}</td>
                  <td>{price(p.avg_cost, ccy)}</td>
                  <td>{p.last_price ? price(p.last_price, ccy) : "–"}</td>
                  <td>{price(p.stop_price, ccy)}</td>
                  <td>{p.unrealized_pnl ? gain(p.unrealized_pnl, ccy) : "–"}</td>
                  <td>{daysHeld(p.opened_on)}</td>
                  <td>{p.strategy_name ?? "Manual"}</td>
                  <td><button className="link" disabled={busy} onClick={() => onSell(p)}>Sell</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function BuyForm() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [watchlistId, setWatchlistId] = useState("");
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const search = useMutation({ mutationFn: searchSymbols });
  // The order API needs a symbol id; a watchlist add is what creates the symbol row.
  const buy = useMutation({
    mutationFn: async (ref: SymbolRef) => {
      const id = Number(watchlistId || lists.data?.[0]?.id);
      if (!id) throw new Error("Create a watchlist first; the symbol is added to it.");
      const wl = await addWatchlistItem(id, ref);
      const sym = wl.items.find((s) => s.ticker === ref.ticker.toUpperCase() && s.currency === ref.currency);
      if (!sym) throw new Error("Symbol could not be resolved");
      await placeOrder({ symbol_id: sym.id, side: "BUY" });
    },
    onSettled: () => { qc.invalidateQueries({ queryKey: ["watchlists"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); },
  });
  const searchError = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  const submit = (e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); };
  return (
    <section>
      <h3>Manual buy</h3>
      <form onSubmit={submit} className="row">
        <label>Search symbol <input aria-label="Buy symbol search" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <button className="primary" type="submit">Search</button>
        <label>Add to watchlist{" "}
          <select value={watchlistId} onChange={(e) => setWatchlistId(e.target.value)}>
            {(lists.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </label>
      </form>
      {searchError && <p className="error">{searchError}</p>}
      <ul className="plain">
        {(search.data ?? []).map((r) => (
          <li key={`${r.ticker}-${r.currency}-${r.exchange}`}>
            {r.ticker} · {r.exchange} · {r.currency}{" "}
            <button className="link" disabled={buy.isPending} onClick={() => buy.mutate(r)}>Buy</button>
          </li>
        ))}
      </ul>
      <p className="muted small">Buying adds the symbol to the chosen watchlist. The order fills at the next open.</p>
      {buy.isError && <p className="error">{buy.error.message}</p>}
      {buy.isSuccess && <p className="muted">Buy order placed.</p>}
    </section>
  );
}

export default function Account() {
  const qc = useQueryClient();
  const acct = useQuery({ queryKey: ["account"], queryFn: getAccount });
  const ledger = useQuery({ queryKey: ["ledger"], queryFn: getLedger });
  const history = useQuery({ queryKey: ["history"], queryFn: getHistory });
  const refresh = () => {
    for (const k of ["account", "ledger", "history", "dashboard"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const [amount, setAmount] = useState("");
  const dep = useMutation({ mutationFn: deposit, onSuccess: () => { setAmount(""); refresh(); } });
  const [conv, setConv] = useState({ from_ccy: "CAD" as Currency, to_ccy: "USD" as Currency, amount: "", amount_is: "from" as "from" | "to" });
  const cv = useMutation({ mutationFn: convert, onSuccess: () => { setConv({ ...conv, amount: "" }); refresh(); } });
  const sell = useMutation({
    mutationFn: (p: PositionView) => placeOrder({ symbol_id: p.symbol_id, side: "SELL", position_id: p.id }),
    onSettled: refresh,
  });

  if (acct.isPending) return <p className="muted">Loading…</p>;
  if (acct.isError) return <p className="error" role="alert">Could not load account: {acct.error.message}</p>;
  const a = acct.data;

  return (
    <div>
      <h2>Paper account</h2>
      <div className="cards">
        <div className="card"><div className="label">Total value</div>{money(a.total_cad, "CAD")}</div>
        <div className="card"><div className="label">CAD cash</div>{money(a.cad_cash, "CAD")}</div>
        <div className="card"><div className="label">USD cash</div>{money(a.usd_cash, "USD")}</div>
        <div className="card"><div className="label">FX charges paid to date</div>{price(a.fx_charges_total, "CAD")}</div>
      </div>
      {a.stale_fx && <p className="error">FX rate is stale; CAD totals may be off.</p>}

      <h3>Account value (CAD)</h3>
      {history.data && <AccountChart points={history.data} />}

      <Holdings ccy="CAD" rows={a.positions.CAD} onSell={(p) => sell.mutate(p)} busy={sell.isPending} />
      <Holdings ccy="USD" rows={a.positions.USD} onSell={(p) => sell.mutate(p)} busy={sell.isPending} />
      {sell.isError && <p className="error">{sell.error.message}</p>}
      {sell.isSuccess && <p className="muted">Sell order placed; it fills at the next open.</p>}

      <h3>Deposit</h3>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (amount) dep.mutate(amount); }}>
        <label>Deposit amount (CAD) <input aria-label="Deposit amount (CAD)" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <button className="primary" type="submit" disabled={dep.isPending}>Deposit</button>
      </form>
      {dep.isError && <p className="error">{dep.error.message}</p>}

      <h3>Convert currency</h3>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (conv.amount) cv.mutate(conv); }}>
        <label>From <select value={conv.from_ccy} onChange={(e) => setConv({ ...conv, from_ccy: e.target.value as Currency })}><option>CAD</option><option>USD</option></select></label>
        <label>To <select value={conv.to_ccy} onChange={(e) => setConv({ ...conv, to_ccy: e.target.value as Currency })}><option>CAD</option><option>USD</option></select></label>
        <label>Amount <input aria-label="Convert amount" inputMode="decimal" value={conv.amount} onChange={(e) => setConv({ ...conv, amount: e.target.value })} /></label>
        <label>Amount is{" "}
          <select value={conv.amount_is} onChange={(e) => setConv({ ...conv, amount_is: e.target.value as "from" | "to" })}>
            <option value="from">from amount</option><option value="to">to amount</option>
          </select>
        </label>
        <button className="primary" type="submit" disabled={cv.isPending}>Convert</button>
      </form>
      <p className="muted small">A 1.5% FX charge applies; it appears in the ledger as FX_CHARGE.</p>
      {cv.isError && <p className="error">{cv.error.message}</p>}

      <BuyForm />

      <h3>Ledger</h3>
      <div className="scroll">
        <table>
          <thead><tr><th>Date</th><th>Kind</th><th>Currency</th><th>Amount</th><th>Note</th></tr></thead>
          <tbody>
            {(ledger.data ?? []).map((r) => (
              <tr key={`${r.type}-${r.id}`} className={r.kind === "FX_CHARGE" ? "fx" : undefined}>
                <td>{r.date}</td>
                <td>{r.type === "cash" ? r.kind : r.side}</td>
                <td>{r.currency}</td>
                <td>{r.type === "cash" ? price(r.amount ?? "0") : `${r.shares} @ ${price(r.price ?? "0")}`}</td>
                <td>{r.type === "cash" ? r.note : `${r.ticker} ${r.reason ?? ""}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
