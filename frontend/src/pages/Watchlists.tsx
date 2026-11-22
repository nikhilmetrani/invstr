import { useState, type ChangeEvent, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addWatchlistItem, ApiError, createWatchlist, deleteWatchlist, getWatchlists, importCsv,
  removeWatchlistItem, searchSymbols, type Watchlist,
} from "../api";

function Detail({ wl }: { wl: Watchlist }) {
  const qc = useQueryClient();
  const inval = () => qc.invalidateQueries({ queryKey: ["watchlists"] });
  const [q, setQ] = useState("");
  const [csv, setCsv] = useState("");
  const search = useMutation({ mutationFn: searchSymbols });
  const add = useMutation({ mutationFn: (r: Parameters<typeof addWatchlistItem>[1]) => addWatchlistItem(wl.id, r), onSuccess: inval });
  const remove = useMutation({ mutationFn: (id: number) => removeWatchlistItem(wl.id, id), onSuccess: inval });
  const imp = useMutation({ mutationFn: (text: string) => importCsv(wl.id, text), onSuccess: inval });
  const searchError = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (f) setCsv(await f.text());
  };
  return (
    <div className="card">
      <h3>{wl.name}</h3>
      {wl.items.length === 0 ? <p className="muted">No symbols.</p> : (
        <ul className="plain">
          {wl.items.map((s) => (
            <li className="hrow" key={s.id}>
              <span className="hrow-main static"><span className="t">{s.ticker} <span className="s">{s.exchange || "?"} · {s.currency}</span></span></span>
              <button className="link" onClick={() => remove.mutate(s.id)}>Remove</button></li>
          ))}
        </ul>
      )}
      {remove.isError && <p className="error">{remove.error.message}</p>}

      <form className="row" onSubmit={(e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); }}>
        <label>Search symbols <input aria-label="Search symbols" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <button className="pill" type="submit">Search</button>
      </form>
      {searchError && <p className="error">{searchError}</p>}
      <ul className="plain">
        {(search.data ?? []).map((r) => (
          <li className="hrow" key={`${r.ticker}-${r.currency}-${r.exchange}`}>
            <span className="hrow-main static"><span className="t">{r.ticker} <span className="s">{r.exchange} · {r.currency}</span></span></span>
            <button className="pill" onClick={() => add.mutate(r)}>Add</button></li>
        ))}
      </ul>
      {add.isError && <p className="error">{add.error.message}</p>}

      <h4>Import CSV</h4>
      <p className="muted small">Header: ticker,currency[,exchange]</p>
      <textarea aria-label="CSV text" rows={5} value={csv} onChange={(e) => setCsv(e.target.value)} />
      <div className="row">
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={onFile} />
        <button className="primary" disabled={!csv || imp.isPending} onClick={() => imp.mutate(csv)}>Import</button>
      </div>
      {imp.isError && <p className="error">{imp.error.message}</p>}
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

export default function Watchlists() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const inval = () => qc.invalidateQueries({ queryKey: ["watchlists"] });
  const [name, setName] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const create = useMutation({ mutationFn: createWatchlist, onSuccess: () => { setName(""); inval(); } });
  const del = useMutation({ mutationFn: deleteWatchlist, onSuccess: inval });

  if (q.isPending) return <p className="muted">Loading…</p>;
  if (q.isError) return <p className="error" role="alert">Could not load watchlists: {q.error.message}</p>;
  const open = q.data.find((w) => w.id === openId);

  return (
    <div>
      <h2>Watchlists</h2>
      <ul className="plain">
        {q.data.map((w) => (
          <li className="hrow" key={w.id}>
            <button className="hrow-main" onClick={() => setOpenId(w.id)}>
              <span className="t">{w.name}</span><span className="s">{w.items.length} symbols</span></button>
            <button className="link" onClick={() => { if (confirm(`Delete "${w.name}"?`)) del.mutate(w.id); }}>Delete</button>
          </li>
        ))}
      </ul>
      {del.isError && <p className="error">{del.error.message}</p>}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate(name.trim()); }}>
        <label>New watchlist <input aria-label="New watchlist name" value={name} onChange={(e) => setName(e.target.value)} /></label>
        <button className="primary" type="submit">Create</button>
      </form>
      {create.isError && <p className="error">{create.error.message}</p>}
      {open && <Detail key={open.id} wl={open} />}
    </div>
  );
}
