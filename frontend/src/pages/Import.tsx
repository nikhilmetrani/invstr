import { useState, type ChangeEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import {
  ApiError, getAccountSettings, getDashboard, importCommit, importIbkr, importPreview, importWealthsimple,
  isWealthsimpleCsv, type WsAccount,
  searchSymbols, upsertSymbol, type ImportPreviewRow, type ImportRowIn, type SymbolRef,
} from "../api";

type Tab = "ibkr" | "csv" | "manual";
interface Item { key: number; p: ImportPreviewRow; symbolId: number | null; label?: string; excluded: boolean }
interface Typed { key: number; ref: SymbolRef | null; symbolId: number | null; shares: string; avg_cost: string }

const TEMPLATE = "ticker,exchange,currency,shares,avg_cost\nAAPL,NASDAQ,USD,10,150.00\n";
const TEMPLATE_HREF = `data:text/csv;charset=utf-8,${encodeURIComponent(TEMPLATE)}`;
const BADGE: Record<ImportPreviewRow["status"], string> = {
  OK: "OK", FLOORED: "Floored", UNMATCHED: "Unmatched", INVALID: "Invalid",
};

function SymbolSearch({ onPick, label }: { onPick: (r: SymbolRef) => void; label: string }) {
  const [q, setQ] = useState("");
  const search = useMutation({ mutationFn: searchSymbols });
  const err = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  return (
    <div>
      <div className="row">
        <input aria-label={label} value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="button" disabled={!q.trim() || search.isPending} onClick={() => search.mutate(q.trim())}>
          Search
        </button>
      </div>
      {err && <p className="error" role="alert">{err}</p>}
      {search.data && (
        <div className="results">
          {search.data.length === 0 && <span className="muted small">No matches.</span>}
          {search.data.map((r) => (
            <button type="button" className="result" key={`${r.ticker}.${r.exchange}.${r.currency}`}
              onClick={() => { onPick(r); setQ(""); search.reset(); }}>
              {r.ticker} <span className="muted small">{r.exchange} · {r.currency}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function Import() {
  const accountId = Number(useParams().accountId);
  const nav = useNavigate();
  const qc = useQueryClient();
  const dash = useQuery({ queryKey: ["dashboard", accountId], queryFn: () => getDashboard(accountId) });
  const settings = useQuery({ queryKey: ["settings", accountId], queryFn: () => getAccountSettings(accountId) });
  const [picked, setTab] = useState<Tab | null>(null);
  const [over, setOver] = useState(false);
  const [items, setItems] = useState<Item[] | null>(null);
  const [cad, setCad] = useState("0");
  const [usd, setUsd] = useState("0");
  const [typed, setTyped] = useState<Typed[]>([{ key: 0, ref: null, symbolId: null, shares: "", avg_cost: "" }]);
  // Cash that came with the rows (IBKR, Wealthsimple) belongs to them, not to a later CSV or typed import.
  const [cashFromSource, setCashFromSource] = useState(false);
  const [wsCsv, setWsCsv] = useState("");
  const [wsAccounts, setWsAccounts] = useState<WsAccount[]>([]);
  const [wsAccount, setWsAccount] = useState("");
  const [wsNotes, setWsNotes] = useState<string[] | null>(null);
  const [ibkrAccounts, setIbkrAccounts] = useState<string[]>([]);
  const [code, setCode] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");

  const show = (rows: ImportPreviewRow[]) => {
    setItems(rows.map((p, key) => ({ key, p, symbolId: p.symbol_id, excluded: p.status === "INVALID" })));
    setConfirming(false);
  };
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));

  const preview = useMutation({
    mutationFn: (body: { csv: string } | { rows: ImportRowIn[] }) => importPreview(accountId, body),
    onSuccess: (rows) => {
      show(rows);
      if (cashFromSource) { setCad("0"); setUsd("0"); setCashFromSource(false); }
      setWsNotes(null);
    },
    onError: fail,
  });
  const ibkr = useMutation({
    mutationFn: (c?: string) => importIbkr(accountId, c),
    onSuccess: (r) => {
      setIbkrAccounts(r.accounts);
      if (r.preview.length === 0 && r.accounts.length > 1) { setItems(null); return; }
      show(r.preview);
      setCad(r.cash.CAD ?? "0"); setUsd(r.cash.USD ?? "0"); setCashFromSource(true); setWsNotes(null);
    },
    onError: (e) => fail(e instanceof ApiError && e.status === 503 ? "IBKR gateway not connected" : e),
  });
  const ws = useMutation({
    mutationFn: ({ csv, account }: { csv: string; account?: string }) => importWealthsimple(accountId, csv, account),
    onSuccess: (r) => {
      setWsAccounts(r.accounts);
      if (r.account === null) { setItems(null); setWsNotes(null); return; }
      setWsAccount(r.account);
      show(r.preview);
      setCad(r.cash.CAD ?? "0"); setUsd(r.cash.USD ?? "0"); setCashFromSource(true);
      setWsNotes(r.notes);
    },
    onError: fail,
  });
  const resolve = useMutation({
    mutationFn: ({ key, ref }: { key: number; ref: SymbolRef }) => upsertSymbol(ref).then((s) => ({ key, ref, id: s.id })),
    onSuccess: ({ key, ref, id }) => setItems((cur) => cur && cur.map((it) =>
      it.key === key ? { ...it, symbolId: id, label: `${ref.ticker} ${ref.exchange}` } : it)),
    onError: fail,
  });

  // A typed row's search result is resolved to a symbol once, here, so the preview matches it.
  const pickTyped = useMutation({
    mutationFn: ({ key, ref }: { key: number; ref: SymbolRef }) => upsertSymbol(ref).then((s) => ({ key, ref, id: s.id })),
    onSuccess: ({ key, ref, id }) => setTyped((cur) => cur.map((r) => (r.key === key ? { ...r, ref, symbolId: id } : r))),
    onError: fail,
  });

  const startsEmpty = dash.data
    ? dash.data.positions.length === 0 && Number(dash.data.account.cad_cash) === 0 && Number(dash.data.account.usd_cash) === 0
    : false;
  const importable = (items ?? []).filter((it) => !it.excluded && it.symbolId != null && it.p.status !== "INVALID");
  const negativeCash = Number(cad) < 0 || Number(usd) < 0;
  const pending = (items ?? []).filter((it) => !it.excluded && it.symbolId == null && it.p.status !== "INVALID");

  const commit = useMutation({
    mutationFn: (replace: boolean) => importCommit(accountId, {
      rows: importable.map((it) => ({ symbol_id: it.symbolId!, shares: it.p.shares, avg_cost: it.p.row.avg_cost })),
      cash: { CAD: cad || "0", USD: usd || "0" }, replace,
    }),
    onSuccess: async () => {
      await qc.invalidateQueries();
      nav(`/a/${accountId}`);
    },
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409) setConfirming(true); else fail(e);
    },
  });

  const onImport = () => {
    setError("");
    if (!startsEmpty && dash.data) setConfirming(true); else commit.mutate(false);
  };
  const readFile = async (f: File | undefined) => {
    if (!f) return;
    setError("");
    const text = await f.text();
    setWsAccounts([]); setWsAccount("");
    if (isWealthsimpleCsv(text)) { setWsCsv(text); ws.mutate({ csv: text }); }
    else { setWsCsv(""); preview.mutate({ csv: text }); }
  };
  const onFile = (e: ChangeEvent<HTMLInputElement>) => readFile(e.target.files?.[0]);
  const setItem = (key: number, patch: Partial<Item>) =>
    setItems((cur) => cur && cur.map((it) => (it.key === key ? { ...it, ...patch } : it)));
  const setRow = (key: number, patch: Partial<Typed>) =>
    setTyped((cur) => cur.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const typedReady = typed.filter((r) => r.ref && r.symbolId != null && r.shares && r.avg_cost);
  const reviewTyped = () => {
    setError("");
    preview.mutate({ rows: typedReady.map((r) => ({
      ticker: r.ref!.ticker, exchange: r.ref!.exchange, currency: r.ref!.currency,
      shares: r.shares, avg_cost: r.avg_cost, symbol_id: r.symbolId! })) });
  };

  const name = settings.data?.name ?? "this account";
  const ibkrOff = dash.data && !dash.data.ibkr_enabled;
  // Open on IBKR when the gateway is in use, else on the CSV file.
  const tab: Tab = picked ?? (dash.data?.ibkr_enabled ? "ibkr" : "csv");

  return (
    <div>
      <PageHeader title={`Import holdings into ${name}`}
        sub="Copies your real holdings and cash into this paper account to try strategies. Nothing is ordered.">
        <Link className="ghost" to="/accounts">Back to accounts</Link>
      </PageHeader>
      <div className="tabs" role="tablist">
        {([["ibkr", "From IBKR"], ["csv", "CSV file"], ["manual", "Type in"]] as const).map(([t, l]) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""}
            onClick={() => setTab(t)}>{l}</button>
        ))}
      </div>

      {tab === "ibkr" && (
        <div>
          {ibkrOff ? <p className="muted">IBKR is not enabled</p> : (
            <div className="row">
              {ibkrAccounts.length > 1 && (
                <select aria-label="IBKR account" value={code} onChange={(e) => setCode(e.target.value)}>
                  <option value="">Choose an account</option>
                  {ibkrAccounts.map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              )}
              <button className="primary" disabled={ibkr.isPending || (ibkrAccounts.length > 1 && !code)}
                onClick={() => { setError(""); ibkr.mutate(code || undefined); }}>
                {ibkrAccounts.length > 1 ? "Load account" : "Load from IBKR"}
              </button>
            </div>
          )}
        </div>
      )}

      {tab === "csv" && (
        <div>
          <label className={over ? "dropzone over" : "dropzone"}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); void readFile(e.dataTransfer.files?.[0]); }}>
            <input type="file" aria-label="CSV file" accept=".csv,text/csv" onChange={onFile} />
            <b>Choose a CSV file</b>or drop it here
          </label>
          <p className="note"><a href={TEMPLATE_HREF} download="invstr-import-template.csv">Download the template</a></p>
          <p className="note">Accepts a Wealthsimple activities export, or the template with columns
            ticker, exchange, currency, shares, avg_cost.</p>
          {wsAccounts.length > 1 && (
            <div className="row">
              <select aria-label="Wealthsimple account" value={wsAccount} onChange={(e) => setWsAccount(e.target.value)}>
                <option value="">Choose an account</option>
                {wsAccounts.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
              </select>
              <button className="primary" disabled={!wsAccount || ws.isPending}
                onClick={() => { setError(""); ws.mutate({ csv: wsCsv, account: wsAccount }); }}>Load account</button>
            </div>
          )}
        </div>
      )}

      {tab === "manual" && (
        <div>
          {typed.map((r) => (
            <div key={r.key} className="row">
              {r.ref ? (
                <span><b>{r.ref.ticker}</b> <span className="muted small">{r.ref.exchange}</span>{" "}
                  <button type="button" className="link" onClick={() => setRow(r.key, { ref: null, symbolId: null })}>change</button></span>
              ) : <SymbolSearch label={`Search symbol ${r.key + 1}`} onPick={(ref) => pickTyped.mutate({ key: r.key, ref })} />}
              <input type="number" aria-label={`Shares ${r.key + 1}`} placeholder="Shares" value={r.shares}
                onChange={(e) => setRow(r.key, { shares: e.target.value })} />
              <input type="number" aria-label={`Avg cost ${r.key + 1}`} placeholder="Avg cost" value={r.avg_cost}
                onChange={(e) => setRow(r.key, { avg_cost: e.target.value })} />
              <span className="muted small">{r.ref?.currency ?? ""}</span>
            </div>
          ))}
          <div className="row">
            <button type="button" onClick={() => setTyped((c) => [...c, { key: c.length, ref: null, symbolId: null, shares: "", avg_cost: "" }])}>
              Add row
            </button>
            <button type="button" className="primary" disabled={typedReady.length === 0 || preview.isPending}
              onClick={reviewTyped}>Review</button>
          </div>
        </div>
      )}

      {error && <p className="error" role="alert">{error}</p>}

      {items && (
        <section aria-label="Review">
          <h3>Review</h3>
          {wsNotes && (
            <div className="banner" role="note">
              <b>Built from the activity in this file.</b> Holdings and cash are only complete if the export
              starts when the account was opened. Check them against Wealthsimple before importing.
              {(Number(cad) < 0 || Number(usd) < 0) && (
                <p className="error">Cash came out negative, so earlier deposits are missing from the file.
                  Export the full history, or correct the cash below.</p>
              )}
              {wsNotes.length > 0 && <ul>{wsNotes.map((n) => <li key={n}>{n}</li>)}</ul>}
            </div>
          )}
          {items.length === 0 && <p className="muted">No holdings found.</p>}
          <div className="scroll">
            <table>
              <thead><tr><th>Symbol</th><th>Shares</th><th>Avg cost</th><th>Status</th><th /></tr></thead>
              <tbody>
                {items.map((it) => {
                  const unmatched = it.p.status === "UNMATCHED" && it.symbolId == null;
                  // Fractional shares stay reported as floored, also once an unmatched row is resolved.
                  const floored = it.p.status !== "INVALID" && Number(it.p.row.shares) !== it.p.shares;
                  const floorNote = floored ? `${Number(it.p.row.shares)} → ${it.p.shares}` : "";
                  const status = unmatched ? "UNMATCHED" : floored ? "FLOORED" : it.p.status === "UNMATCHED" ? "OK" : it.p.status;
                  const note = it.p.status === "UNMATCHED"
                    ? [unmatched ? it.p.note : "", floorNote].filter(Boolean).join(" · ")
                    : it.p.note || floorNote;
                  return (
                    <tr key={it.key} style={it.excluded ? { opacity: 0.5 } : undefined}>
                      <td>{it.p.row.ticker} <span className="muted small">{it.label ?? it.p.row.exchange} · {it.p.row.currency}</span></td>
                      <td>{it.p.shares}</td>
                      <td>{it.p.row.avg_cost}</td>
                      <td>
                        <span className="tag">{BADGE[status]}</span>{" "}
                        {note && <span className="muted small">{note}</span>}
                        {unmatched && !it.excluded && (
                          <SymbolSearch label={`Resolve ${it.p.row.ticker}`}
                            onPick={(ref) => resolve.mutate({ key: it.key, ref })} />
                        )}
                      </td>
                      <td>
                        {it.p.status === "INVALID" ? <span className="muted small">excluded</span> : (
                          <button type="button" className="link" onClick={() => setItem(it.key, { excluded: !it.excluded })}>
                            {it.excluded ? "Include" : "Exclude"} {it.p.row.ticker}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="form-grid">
            <label>Cash CAD <input type="number" aria-label="Cash CAD" value={cad} onChange={(e) => setCad(e.target.value)} /></label>
            <label>Cash USD <input type="number" aria-label="Cash USD" value={usd} onChange={(e) => setUsd(e.target.value)} /></label>
          </div>
          {pending.length > 0 && <p className="hint">Resolve or exclude the unmatched rows to continue.</p>}
          {negativeCash && <p className="error small">Cash can't be negative. Correct it to continue.</p>}
          {confirming ? (
            <div className="banner" role="alertdialog" aria-label="Confirm replace">
              <p>This replaces all holdings and cash in {name}. Pending orders are cancelled. Trade history is kept.</p>
              <div className="row">
                <button className="primary" disabled={commit.isPending} onClick={() => commit.mutate(true)}>Replace and import</button>
                <button className="link" onClick={() => setConfirming(false)}>Cancel</button>
              </div>
            </div>
          ) : (
            <button className="primary" disabled={pending.length > 0 || negativeCash || commit.isPending || dash.isPending || (importable.length === 0 && Number(cad) === 0 && Number(usd) === 0)}
              onClick={onImport}>Import</button>
          )}
        </section>
      )}
    </div>
  );
}
