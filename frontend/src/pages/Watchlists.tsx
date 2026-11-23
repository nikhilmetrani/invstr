import { useId, useState, type ChangeEvent, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addWatchlistItem, ApiError, createWatchlist, deleteWatchlist, getWatchlists, importCsv,
  removeWatchlistItem, searchSymbols, type Watchlist,
} from "../api";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";

function Detail({ wl, onDeleted }: { wl: Watchlist; onDeleted: () => void }) {
  const qc = useQueryClient();
  const inval = () => qc.invalidateQueries({ queryKey: ["watchlists"] });
  const [q, setQ] = useState("");
  const [csv, setCsv] = useState("");
  const search = useMutation({ mutationFn: searchSymbols });
  const add = useMutation({ mutationFn: (r: Parameters<typeof addWatchlistItem>[1]) => addWatchlistItem(wl.id, r), onSuccess: inval });
  const remove = useMutation({ mutationFn: (id: number) => removeWatchlistItem(wl.id, id), onSuccess: inval });
  const imp = useMutation({ mutationFn: (text: string) => importCsv(wl.id, text), onSuccess: inval });
  const del = useMutation({ mutationFn: () => deleteWatchlist(wl.id), onSuccess: () => { void inval(); onDeleted(); } });
  const searchError = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (f) setCsv(await f.text());
  };
  return (
    <div>
      <DrawerActions>
        <button type="button" className="primary" disabled={!csv || imp.isPending}
          onClick={() => imp.mutate(csv)}><Icon name="upload" />Import</button>
        <span className="spacer">
          <button type="button" className="danger-link" disabled={del.isPending}
            onClick={() => { if (confirm(`Delete "${wl.name}"?`)) del.mutate(); }}><Icon name="trash" />Delete watchlist</button>
        </span>
      </DrawerActions>
      {del.isError && <p className="error">{del.error.message}</p>}
      {imp.isError && <p className="error">{imp.error.message}</p>}
      {wl.items.length === 0 ? <p className="muted">No stocks yet. Search below to add some.</p> : (
        <ul className="plain">
          {wl.items.map((s) => (
            <li className="hrow" key={s.id}>
              <span className="hrow-main static"><span className="t">{s.ticker} <span className="s">{s.exchange || "?"} · {s.currency}</span></span></span>
              <button className="link" onClick={() => remove.mutate(s.id)}><Icon name="x" />Remove</button></li>
          ))}
        </ul>
      )}
      {remove.isError && <p className="error">{remove.error.message}</p>}

      <form className="row" onSubmit={(e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); }}>
        <input aria-label="Search symbols" placeholder="Add a stock" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="pill" type="submit"><Icon name="search" />Search</button>
      </form>
      {searchError && <p className="error">{searchError}</p>}
      <ul className="plain">
        {(search.data ?? []).map((r) => (
          <li className="hrow" key={`${r.ticker}-${r.currency}-${r.exchange}`}>
            <span className="hrow-main static"><span className="t">{r.ticker} <span className="s">{r.exchange} · {r.currency}</span></span></span>
            <button className="pill" onClick={() => add.mutate(r)}><Icon name="plus" />Add</button></li>
        ))}
      </ul>
      {add.isError && <p className="error">{add.error.message}</p>}

      <h4 className="gap">Import CSV</h4>
      <p className="muted small">Header: ticker,currency[,exchange]</p>
      <textarea aria-label="CSV text" rows={5} value={csv} onChange={(e) => setCsv(e.target.value)} />
      <div className="row">
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={onFile} />
      </div>
      {imp.data && (
        <div>
          <p>Added {imp.data.added}, skipped {imp.data.skipped.length}.</p>
          <ul className="plain">
            {imp.data.skipped.map((s) => <li key={s.row}>Row {s.row}: {s.reason}</li>)}
          </ul>
        </div>
      )}

    </div>
  );
}

function NewWatchlist({ onDone }: { onDone: (id: number) => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const formId = useId();
  const create = useMutation({
    mutationFn: createWatchlist,
    onSuccess: (wl) => { void qc.invalidateQueries({ queryKey: ["watchlists"] }); onDone(wl.id); },
  });
  return (
    <form id={formId} onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate(name.trim()); }}>
      <DrawerActions>
        <button className="primary" type="submit" form={formId} disabled={!name.trim() || create.isPending}><Icon name="plus" />Create</button>
      </DrawerActions>
      {create.isError && <p className="error">{create.error.message}</p>}
      <label className="fld">Name <input aria-label="New watchlist name" value={name} onChange={(e) => setName(e.target.value)} /></label>
    </form>
  );
}

const MAX_CHIPS = 8;

export default function Watchlists() {
  const q = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const [openId, setOpenId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const open = q.data?.find((w) => w.id === openId);

  return (
    <div>
      <PageHeader title="Watchlists" sub="Strategies look for signals in the stocks on these lists.">
        <button type="button" className="primary" onClick={() => setCreating(true)}><Icon name="plus" />New watchlist</button>
      </PageHeader>
      {q.isPending ? <p className="muted">Loading…</p>
        : q.isError ? <p className="error" role="alert">Could not load watchlists: {q.error.message}</p>
        : q.data.length === 0 ? <p className="muted">No watchlists yet.</p>
        : (
          <ul className="plain">
            {q.data.map((w) => (
              <li className="hrow" key={w.id}>
                <button className="hrow-main" onClick={() => setOpenId(w.id)}>
                  <span>
                    <span className="t">{w.name}</span>
                    {w.items.length === 0 ? <span className="s">Empty</span> : (
                      <span className="chips">
                        {w.items.slice(0, MAX_CHIPS).map((s) => <span key={s.id} className="tag">{s.ticker}</span>)}
                        {w.items.length > MAX_CHIPS && <span className="tag">+{w.items.length - MAX_CHIPS}</span>}
                      </span>
                    )}
                  </span>
                  <span className="s">{w.items.length} {w.items.length === 1 ? "stock" : "stocks"}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      {creating && (
        <Drawer title="New watchlist" onClose={() => setCreating(false)}>
          <NewWatchlist onDone={(id) => { setCreating(false); setOpenId(id); }} />
        </Drawer>
      )}
      {open && (
        <Drawer title={open.name} onClose={() => setOpenId(null)}>
          <Detail key={open.id} wl={open} onDeleted={() => setOpenId(null)} />
        </Drawer>
      )}
    </div>
  );
}
