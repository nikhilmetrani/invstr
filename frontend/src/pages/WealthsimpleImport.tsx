import { useState, type ChangeEvent } from "react";
import { Button, Notice, Tag } from "../components/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  importWealthsimpleFile, isWealthsimpleCsv, previewWealthsimpleFile, upsertSymbol,
  type ImportPreviewRow, type SymbolRef, type WsBulkItem, type WsFileAccount,
} from "../api";
import Drawer from "../components/Drawer";
import Icon from "../components/Icon";
import { qty } from "../format";
import PageHeader from "../components/PageHeader";
import StockSearch from "../components/StockSearch";

interface Row { key: number; p: ImportPreviewRow; symbolId: number | null; label?: string; excluded: boolean }
interface Acct {
  src: WsFileAccount; include: boolean; name: string; cad: string; usd: string; rows: Row[];
}

const BADGE: Record<string, string> = { OK: "OK", FLOORED: "Rounded", UNMATCHED: "Unmatched", INVALID: "Invalid" };

function toAcct(a: WsFileAccount): Acct {
  return {
    src: a, include: true, name: a.default_name, cad: a.cash.CAD ?? "0", usd: a.cash.USD ?? "0",
    rows: a.preview.map((p, key) => ({ key, p, symbolId: p.symbol_id, excluded: p.status === "INVALID" })),
  };
}

/** What stops this account from importing, or null. */
function blocker(a: Acct): string | null {
  if (a.rows.some((r) => !r.excluded && r.symbolId == null && r.p.status !== "INVALID"))
    return "Resolve or exclude the unmatched stocks.";
  if (Number(a.cad) < 0 || Number(a.usd) < 0) return "Cash can't be negative.";
  if (!a.src.linked && !a.name.trim()) return "Give the new account a name.";
  return null;
}

function item(a: Acct): WsBulkItem {
  const rows = a.rows.filter((r) => !r.excluded && r.symbolId != null && r.p.status !== "INVALID")
    .map((r) => ({ symbol_id: r.symbolId!, shares: r.p.shares, avg_cost: r.p.row.avg_cost }));
  const cash = { CAD: a.cad || "0", USD: a.usd || "0" };
  return a.src.linked
    ? { ref: a.src.ref, account_id: a.src.linked.id, replace: true, rows, cash }
    : { ref: a.src.ref, name: a.name.trim(), rows, cash };
}

function AccountCard({ a, set }: { a: Acct; set: (patch: Partial<Acct>) => void }) {
  const resolve = useMutation({
    mutationFn: ({ key, ref }: { key: number; ref: SymbolRef }) => upsertSymbol(ref).then((s) => ({ key, ref, id: s.id })),
    onSuccess: ({ key, ref, id }) => set({
      rows: a.rows.map((r) => (r.key === key ? { ...r, symbolId: id, label: `${ref.ticker} ${ref.exchange}` } : r)),
    }),
  });
  const setRow = (key: number, patch: Partial<Row>) => set({ rows: a.rows.map((r) => (r.key === key ? { ...r, ...patch } : r)) });
  const problem = a.include ? blocker(a) : null;
  const negative = Number(a.cad) < 0 || Number(a.usd) < 0;
  return (
    <section className={a.include ? "ws-card" : "ws-card off"} aria-label={a.src.label}>
      <div className="ws-head">
        <label className="ws-pick">
          <input type="checkbox" checked={a.include} onChange={(e) => set({ include: e.target.checked })}
            aria-label={`Import ${a.src.label}`} />
          <span><b>{a.src.label}</b>
            <span className="s">
              {a.src.linked
                ? `Replaces ${a.src.linked.name}${a.src.linked.empty ? "" : " (its holdings and cash are replaced)"}`
                : "Creates a new paper account"}
            </span>
          </span>
        </label>
        {!a.src.linked && a.include && (
          <label className="ws-name">Name
            <input aria-label={`Name for ${a.src.label}`} value={a.name} onChange={(e) => set({ name: e.target.value })} />
          </label>
        )}
      </div>
      {a.include && (
        <>
          {a.rows.length === 0 ? <p className="muted small">No holdings in this account.</p> : (
            <div className="scroll">
              <table>
                <thead><tr><th>Stock</th><th>Shares</th><th>Avg cost</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {a.rows.map((r) => {
                    const unmatched = r.p.status === "UNMATCHED" && r.symbolId == null;
                    const floored = r.p.status !== "INVALID" && Number(r.p.row.shares) !== Number(r.p.shares);
                    const status = unmatched ? "UNMATCHED" : floored ? "FLOORED" : r.p.status === "UNMATCHED" ? "OK" : r.p.status;
                    return (
                      <tr key={r.key} style={r.excluded ? { opacity: 0.5 } : undefined}>
                        <td>{r.p.row.ticker} <span className="muted small">{r.label ?? r.p.row.exchange} {r.p.row.currency}</span></td>
                        <td>{qty(r.p.shares)}{floored && <span className="muted small"> of {Number(r.p.row.shares)}</span>}</td>
                        <td>{r.p.row.avg_cost}</td>
                        <td>
                          <Tag>{BADGE[status]}</Tag>
                          {r.p.status === "INVALID" && <span className="muted small"> {r.p.note}</span>}
                          {unmatched && !r.excluded && (
                            <StockSearch actionLabel="Use" width="full" label={`Resolve ${r.p.row.ticker}`} onPick={(ref) => resolve.mutate({ key: r.key, ref })} />
                          )}
                        </td>
                        <td>{r.p.status !== "INVALID" && (
                          <Button kind="quiet" size="sm" onClick={() => setRow(r.key, { excluded: !r.excluded })}>
                            <Icon name={r.excluded ? "plus" : "x"} />{r.excluded ? "Include" : "Exclude"}<span className="sr-only"> {r.p.row.ticker}</span>
                          </Button>
                        )}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <div className="ws-cash">
            <label>Cash CAD <input type="number" aria-label={`Cash CAD for ${a.src.label}`} value={a.cad}
              onChange={(e) => set({ cad: e.target.value })} /></label>
            <label>Cash USD <input type="number" aria-label={`Cash USD for ${a.src.label}`} value={a.usd}
              onChange={(e) => set({ usd: e.target.value })} /></label>
          </div>
          {negative && <p className="error small">Cash came out negative, so earlier deposits are missing from the file.
            Export the full history, or correct the cash.</p>}
          {a.src.notes.length > 0 && <ul className="note">{a.src.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          {resolve.isError && <p className="error small">{resolve.error.message}</p>}
          {problem && !negative && <p className="hint">{problem}</p>}
        </>
      )}
    </section>
  );
}

export default function WealthsimpleImport() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [accts, setAccts] = useState<Acct[] | null>(null);
  const [error, setError] = useState("");
  const [over, setOver] = useState(false);
  const [confirming, setConfirming] = useState(false);

  const load = useMutation({
    mutationFn: previewWealthsimpleFile,
    onSuccess: (r) => setAccts(r.accounts.map(toAcct)),
    onError: (e) => setError(e.message),
  });
  const commit = useMutation({
    mutationFn: () => importWealthsimpleFile((accts ?? []).filter((a) => a.include).map(item)),
    onSuccess: async () => { setConfirming(false); await qc.invalidateQueries(); nav("/accounts"); },
    onError: (e) => { setConfirming(false); setError(e.message); },
  });

  const readFile = async (f: File | undefined) => {
    if (!f) return;
    setError(""); setAccts(null);
    const text = await f.text();
    if (!isWealthsimpleCsv(text)) { setError("This isn't a Wealthsimple activities export."); return; }
    load.mutate(text);
  };
  const setAcct = (ref: string, patch: Partial<Acct>) =>
    setAccts((cur) => cur && cur.map((a) => (a.src.ref === ref ? { ...a, ...patch } : a)));

  const chosen = (accts ?? []).filter((a) => a.include);
  const blocked = chosen.some((a) => blocker(a) !== null);
  const replacing = chosen.filter((a) => a.src.linked && !a.src.linked.empty).map((a) => a.src.linked!.name);
  const start = () => { setError(""); if (replacing.length > 0) setConfirming(true); else commit.mutate(); };

  return (
    <div>
      <PageHeader title="Import Wealthsimple accounts"
        sub="Every account in the export becomes a paper account. Accounts imported before are replaced. Nothing is ordered.">
        <Link className="btn btn-secondary" to="/accounts"><Icon name="x" />Cancel</Link>
        {accts && (
          <Button kind="primary" disabled={chosen.length === 0 || blocked || commit.isPending}
            onClick={start}>
            <Icon name="upload" />{commit.isPending ? "Importing…" : `Import ${chosen.length} ${chosen.length === 1 ? "account" : "accounts"}`}
          </Button>
        )}
      </PageHeader>

      {error && <p className="error" role="alert">{error}</p>}

      {!accts && (
        <>
          <label className={over ? "dropzone over" : "dropzone"}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); void readFile(e.dataTransfer.files?.[0]); }}>
            <input type="file" aria-label="Wealthsimple file" accept=".csv,text/csv"
              onChange={(e: ChangeEvent<HTMLInputElement>) => void readFile(e.target.files?.[0])} />
            <b>{load.isPending ? "Reading…" : "Choose the Wealthsimple activities export"}</b>or drop it here
          </label>
          <p className="note">In Wealthsimple, export activity for all the accounts you want, from when each was
            opened, so holdings and cash add up.</p>
        </>
      )}

      {accts && (
        <>
          <Notice tone="warn" title="Built from the activity in this file.">
            {" "}Holdings and cash are only complete if the export starts
            when each account was opened. Check them against Wealthsimple before importing.
          </Notice>
          {accts.length === 0 && <p className="muted">No accounts found in this file.</p>}
          {accts.map((a) => <AccountCard key={a.src.ref} a={a} set={(p) => setAcct(a.src.ref, p)} />)}
        </>
      )}

      {confirming && (
        <Drawer title="Replace accounts?" onClose={() => setConfirming(false)} actions={<>
          <Button kind="primary" disabled={commit.isPending} onClick={() => commit.mutate()}>
            <Icon name="upload" />Replace and import</Button>
          <Button kind="quiet" size="sm" onClick={() => setConfirming(false)}><Icon name="x" />Cancel</Button>
        </>}>
          <p>These were imported before. Their holdings and cash are replaced, and pending orders are cancelled.
            Trade history is kept.</p>
          <ul>{replacing.map((n) => <li key={n}>{n}</li>)}</ul>
        </Drawer>
      )}
    </div>
  );
}
