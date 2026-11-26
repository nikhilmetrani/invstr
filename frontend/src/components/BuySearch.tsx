import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { ApiError, searchSymbols, upsertSymbol, type SymbolRef } from "../api";
import Drawer from "./Drawer";
import type { TicketSymbol } from "./OrderTicket";
import { Button } from "./ui";

/** "Buy a stock": search by name or ticker, pick a result, and the caller opens the order ticket for it. */
export default function BuySearch({ onPick, onClose, initialQuery = "" }: {
  onPick: (symbol: TicketSymbol) => void; onClose: () => void; initialQuery?: string;
}) {
  const [q, setQ] = useState(initialQuery);
  const search = useMutation({ mutationFn: searchSymbols });
  const pick = useMutation({
    mutationFn: (r: SymbolRef) => upsertSymbol(r),
    onSuccess: (s) => onPick({ id: s.id, ticker: s.ticker, currency: s.currency, exchange: s.exchange, last_close: null }),
  });
  const ran = useRef(false);
  useEffect(() => {
    if (ran.current || !initialQuery.trim()) return;
    ran.current = true;
    search.mutate(initialQuery.trim());
  }, [initialQuery, search]);
  const error = search.error instanceof ApiError && search.error.status === 503
    ? "IBKR not connected, search unavailable" : search.error?.message ?? pick.error?.message;
  const submit = (e: FormEvent) => { e.preventDefault(); if (q.trim()) search.mutate(q.trim()); };
  return (
    <Drawer title="Buy a stock" onClose={onClose}>
      <form className="buy-search" role="search" onSubmit={submit}>
        <input type="search" aria-label="Search stocks" placeholder="Search stocks" value={q} autoFocus
          onChange={(e) => setQ(e.target.value)} />
        <Button type="submit" kind="primary" icon="search" disabled={!q.trim() || search.isPending}>Search</Button>
      </form>
      {error && <p className="error small" role="alert">{error}</p>}
      {search.data?.length === 0 && <p className="muted small">No matches.</p>}
      {search.data && search.data.length > 0 && (
        <div className="results">
          {search.data.map((r) => (
            <button type="button" key={`${r.ticker}-${r.currency}-${r.exchange}`} className="result"
              disabled={pick.isPending} onClick={() => pick.mutate(r)}>
              <b>{r.ticker}</b> <span className="muted">{r.exchange} · {r.currency}</span>
            </button>
          ))}
        </div>
      )}
    </Drawer>
  );
}
