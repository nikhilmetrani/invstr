import { useState } from "react";
import Icon from "./Icon";
import { useMutation } from "@tanstack/react-query";
import { ApiError, searchSymbols, type SymbolRef } from "../api";

/** Search box with a result list; picking a result hands it to `onPick` and clears the box. */
export default function SymbolSearch({ onPick, label }: { onPick: (r: SymbolRef) => void; label: string }) {
  const [q, setQ] = useState("");
  const search = useMutation({ mutationFn: searchSymbols });
  const err = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message;
  return (
    <div>
      <div className="row">
        <input aria-label={label} value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="button" disabled={!q.trim() || search.isPending} onClick={() => search.mutate(q.trim())}>
          <Icon name="search" />Search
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
