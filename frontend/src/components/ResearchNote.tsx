import { useState } from "react";
import { Button, Tag } from "./ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteResearch, getSymbolResearch, type ResearchNote as Note } from "../api";
import Drawer from "./Drawer";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const asDate = (iso: string) => new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);

/** "25 Nov 2026, 9:58" in local time. */
export function noteWhen(iso: string): string {
  const d = asDate(iso);
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}, ${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;
}
/** "3 Dec" from a YYYY-MM-DD date; other text is left as is. */
const keyDate = (s: string) => {
  const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s);
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : s;
};
const TONE = { BULLISH: "up", NEUTRAL: "neutral", BEARISH: "down" } as const;
const STANCE = { BULLISH: "Bullish", NEUTRAL: "Neutral", BEARISH: "Bearish" } as const;

/** Only http(s) links are made clickable. */
export const safeUrl = (u: string) => (/^https?:\/\//i.test(u) ? u : undefined);

function Body({ n }: { n: Note }) {
  return (
    <>
      <p><Tag tone={TONE[n.stance]}>{STANCE[n.stance]}</Tag></p>
      <p className="research-summary">{n.summary}</p>
      {n.key_dates.length > 0 && (
        <>
          <h4>Key dates</h4>
          <ul>{n.key_dates.map((k, i) => <li key={i}>{keyDate(k.date)} · {k.text}</li>)}</ul>
        </>
      )}
      {n.risks.length > 0 && (
        <>
          <h4>Risks</h4>
          <ul>{n.risks.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </>
      )}
      {n.sources.length > 0 && (
        <>
          <h4>Sources</h4>
          <ul>{n.sources.map((s, i) => (
            <li key={i}>{safeUrl(s.url)
              ? <a href={s.url} target="_blank" rel="noopener noreferrer">{s.title || s.url}</a>
              : (s.title || s.url)}</li>
          ))}</ul>
        </>
      )}
    </>
  );
}

/** The research notes of a stock: the newest in full, earlier ones on demand. `onEmpty` runs after the last note is deleted. */
export function ResearchContent({ symbolId, onCopy, onEmpty }: {
  symbolId: number; onCopy: () => void; onEmpty?: () => void;
}) {
  const qc = useQueryClient();
  const notes = useQuery({ queryKey: ["research-history", symbolId], queryFn: () => getSymbolResearch(symbolId) });
  const [earlier, setEarlier] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const remove = useMutation({
    mutationFn: (id: number) => deleteResearch(id),
    onSuccess: async () => {
      setConfirming(false);
      await Promise.all([qc.invalidateQueries({ queryKey: ["research-latest"] }),
        qc.invalidateQueries({ queryKey: ["research-history", symbolId] })]);
      const left = await qc.fetchQuery({ queryKey: ["research-history", symbolId], queryFn: () => getSymbolResearch(symbolId), staleTime: 0 });
      if (left.length === 0) onEmpty?.();
    },
  });
  const list = notes.data ?? [];
  const [latest, ...older] = list;
  return (
    <>
      {notes.isPending && <p className="muted">Loading…</p>}
      {notes.isError && <p className="error small" role="alert">Could not load the research: {notes.error.message}</p>}
      {notes.isSuccess && !latest && (
        <>
          <p className="muted">No research notes for this stock.</p>
          <div className="research-actions">
            <Button kind="quiet" size="sm" onClick={onCopy}>Copy research request</Button>
          </div>
        </>
      )}
      {latest && (
        <>
          <p className="muted small">Research by Claude · {noteWhen(latest.created_at)}{latest.context ? ` · for ${latest.context}` : ""}</p>
          <Body n={latest} />
          <div className="research-actions">
            {older.length > 0 && (
              <Button kind="quiet" size="sm" aria-expanded={earlier} onClick={() => setEarlier(!earlier)}>
                Earlier notes ({older.length})</Button>
            )}
            <Button kind="quiet" size="sm" onClick={onCopy}>Copy research request</Button>
            {!confirming && <Button kind="quiet" size="sm" onClick={() => setConfirming(true)}>Delete note</Button>}
          </div>
          {confirming && (
            <div className="research-confirm" role="alert">
              <span>Delete this note? It can't be undone.</span>
              <Button kind="danger" disabled={remove.isPending} onClick={() => remove.mutate(latest.id)}>Delete</Button>
              <Button kind="quiet" size="sm" onClick={() => setConfirming(false)}>Cancel</Button>
              {remove.isError && <span className="error small">Could not delete: {remove.error.message}</span>}
            </div>
          )}
          {earlier && older.map((o) => (
            <div key={o.id} className="research-earlier">
              <p className="muted small">{noteWhen(o.created_at)} · {STANCE[o.stance]}</p>
              <p>{o.summary}</p>
            </div>
          ))}
        </>
      )}
    </>
  );
}

/** The research notes of a stock in a drawer. */
export default function ResearchNote({ symbolId, ticker, onCopy, onClose }: {
  symbolId: number; ticker: string; onCopy: () => void; onClose: () => void;
}) {
  return (
    <Drawer title={`${ticker} research`} onClose={onClose}>
      <ResearchContent symbolId={symbolId} onCopy={onCopy} onEmpty={onClose} />
    </Drawer>
  );
}
