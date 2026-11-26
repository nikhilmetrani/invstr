import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "./ui";
import { useQuery } from "@tanstack/react-query";
import { getLatestResearch, type ResearchNote as Note } from "../api";
import { copyResearchRequest } from "./copyRequest";
import ResearchNote from "./ResearchNote";

/** What a list needs to show research: the latest notes by symbol id and the two actions. */
export interface ResearchApi {
  latest: Record<string, Note>;
  open: (symbolId: number, ticker: string) => void;
  copy: (symbolId: number) => void;
}

/** Copies a research request and shows the toast (or the text, if the clipboard is unavailable). */
export function useCopyRequest(accountId: number): { copy: (symbolId: number) => void; ui: ReactNode } {
  const [toast, setToast] = useState<number | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const copy = (symbolId: number) => {
    void copyResearchRequest(symbolId, accountId).then((r) => {
      if (!r.copied) { setText(r.text); return; }
      setText(null); setFailed(null);
      if (timer.current) clearTimeout(timer.current);
      setToast(symbolId);
      timer.current = setTimeout(() => setToast(null), 3000);
    }).catch((e) => {
      setText(null); setToast(null);
      setFailed(e instanceof Error ? e.message : "Could not copy the research request");
    });
  };
  const ui = (
    <>
      {failed != null && (
        <div className="toast wide" role="alert">
          {failed} <Button kind="quiet" size="sm" onClick={() => setFailed(null)}>Close</Button>
        </div>
      )}
      {toast != null && <div className="toast" role="status">Copied. Paste it into Claude Desktop.</div>}
      {text != null && (
        <div className="toast wide">
          <label>Copy this and paste it into Claude Desktop
            <textarea readOnly rows={6} value={text} onFocus={(e) => e.currentTarget.select()} /></label>
          <Button kind="quiet" size="sm" onClick={() => setText(null)}>Close</Button>
        </div>
      )}
    </>
  );
  return { copy, ui };
}

/** One latest-notes query for a list of stocks, plus the note drawer and the copy toast. */
export function useResearch(accountId: number, symbolIds: number[]): { api: ResearchApi; ui: ReactNode } {
  const ids = [...new Set(symbolIds)].sort((a, b) => a - b);
  const q = useQuery({
    queryKey: ["research-latest", ids], queryFn: () => getLatestResearch(ids), enabled: ids.length > 0, retry: false,
  });
  const [open, setOpen] = useState<{ symbolId: number; ticker: string } | null>(null);
  const { copy, ui: copyUi } = useCopyRequest(accountId);
  const api: ResearchApi = {
    latest: q.data ?? {}, open: (symbolId, ticker) => setOpen({ symbolId, ticker }), copy,
  };
  return {
    api,
    ui: (
      <>
        {open && <ResearchNote symbolId={open.symbolId} ticker={open.ticker} onCopy={() => copy(open.symbolId)} onClose={() => setOpen(null)} />}
        {copyUi}
      </>
    ),
  };
}
