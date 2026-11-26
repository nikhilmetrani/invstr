import { useId, useState, type ChangeEvent, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addWatchlistItem, ApiError, createWatchlist, deleteWatchlist, getWatchlists, getWatchlistStocks, importCsv,
  removeWatchlistItem, searchSymbols, type SymbolRef, type Watchlist, type WatchlistStock,
} from "../api";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { Button, Empty, IconButton, Notice, OverflowMenu, Row, SectionHead, Skeleton, Tag } from "../components/ui";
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

function Detail({ wl, onDeleted }: { wl: Watchlist; onDeleted: () => void }) {
  const qc = useQueryClient();
  const inval = () => {
    void qc.invalidateQueries({ queryKey: ["watchlists"] });
    void qc.invalidateQueries({ queryKey: ["watchlist-stocks", wl.id] });
  };
  const [q, setQ] = useState("");
  const [importing, setImporting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const stocks = useQuery({ queryKey: ["watchlist-stocks", wl.id], queryFn: () => getWatchlistStocks(wl.id) });
  const search = useMutation({ mutationFn: searchSymbols });
  const add = useMutation({ mutationFn: (r: SymbolRef) => addWatchlistItem(wl.id, r), onSuccess: inval });
  const remove = useMutation({ mutationFn: (id: number) => removeWatchlistItem(wl.id, id), onSuccess: inval });
  const del = useMutation({ mutationFn: () => deleteWatchlist(wl.id), onSuccess: () => { void qc.invalidateQueries({ queryKey: ["watchlists"] }); onDeleted(); } });
  const searchError = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  const count = wl.items.length;
  const rows = stocks.data?.stocks ?? [];
  const usedBy = stocks.data?.used_by ?? [];
  return (
    <div className="sec">
      <SectionHead title={wl.name} count={plural(count, "stock")}>
        <form className="wl-search" onSubmit={(e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); }}>
          <input aria-label="Search symbols" placeholder="Add a stock" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" size="sm" icon="search">Search</Button>
        </form>
        <OverflowMenu label={`More for ${wl.name}`} items={[
          { label: "Import CSV", icon: "upload", onSelect: () => setImporting(true) },
          "sep",
          { label: "Delete…", icon: "trash", danger: true, onSelect: () => setConfirmDelete(true) },
        ]} />
      </SectionHead>
      {confirmDelete && (
        <Notice tone="warn" title={`Delete "${wl.name}"?`} action={(
          <span className="wl-confirm">
            <Button kind="danger" size="sm" disabled={del.isPending} onClick={() => del.mutate()}>Delete {wl.name}</Button>
            <Button size="sm" onClick={() => setConfirmDelete(false)}>Cancel</Button>
          </span>
        )}>Accounts that chose it stop buying from it. The stocks stay in your other lists.</Notice>
      )}
      {del.isError && <p className="error">{del.error.message}</p>}
      {searchError && <p className="error">{searchError}</p>}
      {(search.data ?? []).length > 0 && (
        <ul className="plain wl-results">
          {search.data!.map((r) => (
            <li className="hrow" key={`${r.ticker}-${r.currency}-${r.exchange}`}>
              <span className="hrow-main static"><span className="t">{r.ticker} <span className="s">{r.exchange} · {r.currency}</span></span></span>
              <Button size="sm" icon="plus" aria-label={`Add ${r.ticker}`} onClick={() => add.mutate(r)}>Add</Button>
            </li>
          ))}
        </ul>
      )}
      {add.isError && <p className="error">{add.error.message}</p>}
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
        <p className="row-meta wl-used">{usedBy.length === 0 ? "No account uses this list yet." : `Used by ${names(usedBy)}.`}</p>
      )}
      {importing && (
        <Drawer title={`Import CSV into ${wl.name}`} onClose={() => setImporting(false)}>
          <ImportCsv wl={wl} onInvalidate={inval} />
        </Drawer>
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

export default function Watchlists() {
  const q = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const [pickedId, setPickedId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const lists = q.data ?? [];
  const open = lists.find((w) => w.id === pickedId) ?? lists[0];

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
            <div className="sec wl-lists">
              <SectionHead title="Lists" count={lists.length} />
              {lists.map((w) => (
                <Row key={w.id} compact selected={w.id === open?.id} title={w.name}
                  meta={[plural(w.items.length, "stock")]} openLabel={w.name} onOpen={() => setPickedId(w.id)} />
              ))}
            </div>
            <select className="wl-pick" aria-label="Watchlist" value={open?.id} onChange={(e) => setPickedId(Number(e.target.value))}>
              {lists.map((w) => <option key={w.id} value={w.id}>{w.name} ({w.items.length})</option>)}
            </select>
            {open && <Detail key={open.id} wl={open} onDeleted={() => setPickedId(null)} />}
          </div>
        )}
      {creating && (
        <Drawer title="New watchlist" onClose={() => setCreating(false)}>
          <NewWatchlist onDone={(id) => { setCreating(false); setPickedId(id); }} />
        </Drawer>
      )}
    </div>
  );
}
