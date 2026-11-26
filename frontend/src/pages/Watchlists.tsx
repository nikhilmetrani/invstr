import { useEffect, useId, useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addWatchlistItem, ApiError, createWatchlist, deleteWatchlist, getWatchlists, getWatchlistStocks, importCsv,
  removeWatchlistItem, searchSymbols, type SymbolRef, type Watchlist, type WatchlistStock,
} from "../api";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { Button, Empty, IconButton, Notice, OverflowMenu, Skeleton, Row, Tag, usePopover } from "../components/ui";
import { pctPoints, plural, priceIn } from "../format";

function ImportCsv({ wl, onInvalidate }: { wl: Watchlist; onInvalidate: () => void }) {
  const [csv, setCsv] = useState("");
  const imp = useMutation({ mutationFn: (text: string) => importCsv(wl.id, text), onSuccess: onInvalidate });
  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (f) setCsv(await f.text());
  };
  return (
    <div>
      <DrawerActions>
        <Button kind="primary" icon="upload" disabled={!csv || imp.isPending} onClick={() => imp.mutate(csv)}>Import</Button>
      </DrawerActions>
      {imp.isError && <p className="error">{imp.error.message}</p>}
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

/** "A", "A and B", "A, B and C". */
const names = (xs: string[]) => xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

function StockRow({ s, onRemove, busy }: { s: WatchlistStock; onRemove: () => void; busy: boolean }) {
  const move = s.change_pct;
  return (
    <tr>
      <td>{s.ticker} <span className="faint">{s.exchange || "?"}</span></td>
      <td className="n">{s.price != null ? priceIn(s.price, s.currency) : "-"}</td>
      <td className={`n ${move == null ? "" : move < 0 ? "dn" : "up"}`}>{move != null ? pctPoints(String(move)) : "-"}</td>
      <td>{s.buy_signals > 0 && <Tag tone="up">{s.buy_signals > 1 ? `Buy · ${s.buy_signals}` : "Buy"}</Tag>}</td>
      <td>{s.held_in.length > 0 && <Tag tone="line" title={`Held in ${names(s.held_in)}`}>Held</Tag>}</td>
      <td className="n"><IconButton icon="x" label={`Remove ${s.ticker}`} disabled={busy} onClick={onRemove} /></td>
    </tr>
  );
}

/** Add-stock combobox: searches as you type, results float over the table. */
function AddStock({ wl, have, onAdded }: { wl: Watchlist; have: Set<string>; onAdded: () => void }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SymbolRef[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const wrap = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const seq = useRef(0);
  const last = useRef("");
  const [none, setNone] = useState<string | null>(null);
  const listId = useId();
  const key = (r: SymbolRef) => `${r.ticker}|${r.currency}`;
  const run = (text: string) => {
    const term = text.trim();
    if (!term) return;
    const n = ++seq.current;
    last.current = term;
    searchSymbols(term).then((r) => {
      if (n !== seq.current) return;
      setResults(r); setError(null); setNone(r.length === 0 ? term : null); setActive(-1); setOpen(true);
    }, (e: unknown) => {
      if (n !== seq.current) return;
      setResults([]); setNone(null);
      setError(e instanceof ApiError && e.status === 503 ? "IBKR not connected, search unavailable" : e instanceof Error ? e.message : "Search failed");
      setOpen(true);
    });
  };
  useEffect(() => {
    if (!q.trim() || q.trim() === last.current) return;
    const t = setTimeout(() => { if (q.trim() !== last.current) run(q); }, 300);
    return () => clearTimeout(t);
  }, [q]);
  const close = (refocus: boolean) => { setOpen(false); setActive(-1); if (refocus) input.current?.focus(); };
  usePopover(open, close, [wrap]);
  const add = useMutation({ mutationFn: (r: SymbolRef) => addWatchlistItem(wl.id, r), onSuccess: () => {
    seq.current++; last.current = "";
    setQ(""); setResults([]); setNone(null); setOpen(false); setActive(-1);
    onAdded();
    input.current?.focus();
  } });
  const pick = (r: SymbolRef) => { if (!have.has(key(r)) && !add.isPending) add.mutate(r); };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!results.length) return;
      e.preventDefault();
      setOpen(true);
      setActive((a) => e.key === "ArrowDown" ? (a + 1) % results.length : (a <= 0 ? results.length - 1 : a - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (open && active >= 0 && results[active]) pick(results[active]);
      else run(q);
    }
  };
  const showPop = open && (error !== null || results.length > 0 || none !== null);
  return (
    <div className="wl-toolbar">
      <div className="wl-combo" ref={wrap}>
        <input ref={input} role="combobox" aria-label="Add a stock" aria-autocomplete="list" placeholder="Add a stock"
          aria-expanded={showPop} aria-controls={results.length > 0 ? listId : undefined} aria-activedescendant={showPop && active >= 0 ? `${listId}-${active}` : undefined}
          value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value.trim()) { seq.current++; last.current = ""; setResults([]); setError(null); setNone(null); setOpen(false); } }}
          onKeyDown={onKey} onFocus={() => { if (results.length || error || none) setOpen(true); }} />
        {showPop && (
          <div className="wl-pop" onMouseDown={(e) => e.preventDefault()}>
            {error && <p className="error" role="status">{error}</p>}
            {!error && none !== null && results.length === 0 && <p className="wl-none" role="status">No matches for "{none}"</p>}
            {results.length > 0 && <div role="listbox" id={listId} aria-label="Search results">
              {results.map((r, i) => {
                const added = have.has(key(r));
                return (
                  <div key={`${r.ticker}-${r.currency}-${r.exchange}-${r.con_id ?? i}`} id={`${listId}-${i}`} role="option" aria-selected={i === active}
                    aria-disabled={added || undefined} className={["wl-opt", i === active && "on", added && "off"].filter(Boolean).join(" ")}
                    onClick={() => pick(r)}>
                    <b>{r.ticker}</b><span className="faint">{r.exchange} · {r.currency}</span>
                    <span className="wl-opt-act">{added ? "Added" : "Add"}</span>
                  </div>
                );
              })}
            </div>}
          </div>
        )}
      </div>
      {add.isError && <p className="error">{add.error.message}</p>}
    </div>
  );
}

function Detail({ wl, confirming, onCancel, onDelete, deleting, deleteError }: {
  wl: Watchlist; confirming: boolean; onCancel: () => void; onDelete: () => void; deleting: boolean; deleteError: string | null;
}) {
  const qc = useQueryClient();
  const inval = () => {
    void qc.invalidateQueries({ queryKey: ["watchlists"] });
    void qc.invalidateQueries({ queryKey: ["watchlist-stocks", wl.id] });
  };
  const stocks = useQuery({ queryKey: ["watchlist-stocks", wl.id], queryFn: () => getWatchlistStocks(wl.id) });
  const remove = useMutation({ mutationFn: (id: number) => removeWatchlistItem(wl.id, id), onSuccess: inval });
  const rows = stocks.data?.stocks ?? [];
  const usedBy = stocks.data?.used_by ?? [];
  const have = new Set(wl.items.map((i) => `${i.ticker}|${i.currency}`));
  return (
    <div className="sec">
      {confirming && (
        <Notice tone="warn" title={`Delete "${wl.name}"?`} action={(
          <span className="wl-confirm">
            <Button kind="danger" size="sm" disabled={deleting} onClick={onDelete}>Delete {wl.name}</Button>
            <Button size="sm" onClick={onCancel}>Cancel</Button>
          </span>
        )}>Accounts that chose it stop buying from it. The stocks stay in your other lists.</Notice>
      )}
      {deleteError && <p className="error">{deleteError}</p>}
      <AddStock wl={wl} have={have} onAdded={inval} />
      {remove.isError && <p className="error">{remove.error.message}</p>}
      {stocks.isError ? <p className="error" role="alert">Could not load the stocks: {stocks.error.message}</p>
        : stocks.isPending ? <Skeleton lines={4} />
        : rows.length === 0 ? <Empty title="No stocks yet">Search above to add some, or import a CSV.</Empty>
        : (
          <div className="tbl-wrap">
            <table className="tbl wl-tbl">
              <thead><tr><th>Stock</th><th className="n">Price</th><th className="n">Today</th><th>Signals</th><th>Held</th><th><span className="sr-only">Remove</span></th></tr></thead>
              <tbody>
                {rows.map((s) => <StockRow key={s.symbol_id} s={s} busy={remove.isPending} onRemove={() => remove.mutate(s.symbol_id)} />)}
              </tbody>
            </table>
          </div>
        )}
      {stocks.data && (
        <p className="row-meta wl-used">
          {plural(rows.length, "stock")} · {usedBy.length === 0 ? "Not used by any account" : `Used by ${names(usedBy)}.`}
        </p>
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
        <Button kind="primary" type="submit" form={formId} disabled={!name.trim() || create.isPending}><Icon name="plus" />Create</Button>
      </DrawerActions>
      {create.isError && <p className="error">{create.error.message}</p>}
      <label className="fld">Name <input aria-label="New watchlist name" value={name} onChange={(e) => setName(e.target.value)} /></label>
    </form>
  );
}

function useNarrow(): boolean {
  const Q = "(max-width: 699.98px)";
  const get = () => typeof window.matchMedia === "function" && window.matchMedia(Q).matches;
  const [on, setOn] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(Q);
    const h = () => setOn(mq.matches);
    mq.addEventListener?.("change", h);
    return () => mq.removeEventListener?.("change", h);
  }, []);
  return on;
}

export default function Watchlists() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const [pickedId, setPickedId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const [importing, setImporting] = useState<Watchlist | null>(null);
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const narrow = useNarrow();
  const lists = q.data ?? [];
  const open = lists.find((w) => w.id === pickedId) ?? lists[0];
  const inval = (id: number) => {
    void qc.invalidateQueries({ queryKey: ["watchlists"] });
    void qc.invalidateQueries({ queryKey: ["watchlist-stocks", id] });
  };
  const del = useMutation({ mutationFn: (id: number) => deleteWatchlist(id), onSuccess: (_r, id) => {
    qc.setQueryData<Watchlist[]>(["watchlists"], (old) => old?.filter((w) => w.id !== id));
    void qc.invalidateQueries({ queryKey: ["watchlists"] });
    setConfirmId(null);
    setPickedId(null);
  } });
  const selectList = (id: number) => { setPickedId(id); setConfirmId(null); };
  const menu = (w: Watchlist) => (
    <OverflowMenu label={`More for ${w.name}`} items={[
      { label: "Import CSV", icon: "upload", onSelect: () => { setPickedId(w.id); setImporting(w); } },
      "sep",
      { label: "Delete…", icon: "trash", danger: true, onSelect: () => { setPickedId(w.id); del.reset(); setConfirmId(w.id); } },
    ]} />
  );

  return (
    <div>
      <PageHeader title="Watchlists" sub="Accounts choose which lists their strategies may buy from.">
        <Button kind="primary" icon="plus" onClick={() => setCreating(true)}>New watchlist</Button>
      </PageHeader>
      {q.isPending ? <Skeleton lines={4} />
        : q.isError ? <p className="error" role="alert">Could not load watchlists: {q.error.message}</p>
        : lists.length === 0 ? <Empty title="No watchlists yet">Create one to group the stocks your accounts may buy.</Empty>
        : (
          <div className="wl-grid">
            {narrow ? (
              <div className="wl-pickrow">
                <select className="wl-pick" aria-label="Watchlist" value={open?.id} onChange={(e) => selectList(Number(e.target.value))}>
                  {lists.map((w) => <option key={w.id} value={w.id}>{w.name} ({w.items.length})</option>)}
                </select>
                {open && menu(open)}
              </div>
            ) : (
              <div className="sec wl-lists">
                {lists.map((w) => (
                  <Row key={w.id} compact selected={w.id === open?.id} title={w.name}
                    meta={[plural(w.items.length, "stock")]} openLabel={w.name} onOpen={() => selectList(w.id)} actions={menu(w)} />
                ))}
              </div>
            )}
            {open && (
              <Detail key={open.id} wl={open} confirming={confirmId === open.id} onCancel={() => setConfirmId(null)}
                onDelete={() => del.mutate(open.id)} deleting={del.isPending} deleteError={del.isError ? del.error.message : null} />
            )}
          </div>
        )}
      {importing && (
        <Drawer title={`Import CSV into ${importing.name}`} onClose={() => setImporting(null)}>
          <ImportCsv wl={importing} onInvalidate={() => inval(importing.id)} />
        </Drawer>
      )}
      {creating && (
        <Drawer title="New watchlist" onClose={() => setCreating(false)}>
          <NewWatchlist onDone={(id) => { setCreating(false); setPickedId(id); }} />
        </Drawer>
      )}
    </div>
  );
}
