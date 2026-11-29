import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { addWatchlistItem, createWatchlist, removeWatchlistItem, type OrderSide, type StockSummary } from "../../api";
import MultiPick from "../MultiPick";
import { copyResearchRequest } from "../copyRequest";
import { sideName } from "../../format";
import { Button, OverflowMenu, Tag } from "../ui";

export interface TradeAction { side: OrderSide; label: string; primary: boolean }

/** The page's trade buttons. One direction per stock: Buy unless a short is held, Short (when the account allows it)
 *  unless shares are held. Sell and Cover close an investing holding; a day position closes from its own row. */
export function tradeActions(s: StockSummary, shortEnabled: boolean): TradeAction[] {
  const day = s.account.kind === "DAY";
  const holdsShort = s.positions.some((p) => p.direction === "SHORT");
  const holdsLong = s.positions.some((p) => p.direction !== "SHORT");
  const sides: OrderSide[] = [
    ...(!holdsShort ? ["BUY" as const] : []),
    ...(holdsShort && !day ? ["COVER" as const] : []),
    ...(holdsLong && !day ? ["SELL" as const] : []),
    ...(shortEnabled && !holdsLong ? ["SHORT" as const] : []),
  ];
  return sides.map((side, i) => ({ side, label: sideName(side), primary: i === 0 }));
}

/** One Button per action: the first is primary. */
export function TradeButtons({ actions, onTrade }: { actions: TradeAction[]; onTrade: (side: OrderSide) => void }) {
  return (
    <>
      {actions.map((a) => (
        <Button key={a.side} kind={a.primary ? "primary" : undefined} icon={a.primary ? (a.side === "BUY" || a.side === "COVER" ? "buy" : "sell") : undefined}
          onClick={() => onTrade(a.side)}>{a.label}</Button>
      ))}
    </>
  );
}

const stanceTone = { BULLISH: "up", BEARISH: "down", NEUTRAL: "info" } as const;

/** The stock's watchlists as one MultiPick: each tick saves at once; a new name creates the list and adds the stock. */
function WatchlistsMenu({ s }: { s: StockSummary }) {
  const qc = useQueryClient();
  const sym = s.symbol;
  const [saved, setSaved] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const ref = { ticker: sym.ticker, currency: sym.currency, exchange: sym.exchange, con_id: null };
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["stock", sym.id] });
    void qc.invalidateQueries({ queryKey: ["watchlists"] });
    setSaved(true); window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setSaved(false), 1500);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const toggle = useMutation({
    mutationFn: (v: { id: number; on: boolean }) => v.on ? addWatchlistItem(v.id, ref) : removeWatchlistItem(v.id, sym.id),
    onSuccess: done,
    onError: () => void qc.invalidateQueries({ queryKey: ["stock", sym.id] }),
  });
  const create = useMutation({
    mutationFn: async (name: string) => { const w = await createWatchlist(name); await addWatchlistItem(w.id, ref); },
    onSuccess: done,
  });
  const err = toggle.error ?? create.error;
  return (
    <MultiPick trigger="button" label="Watchlists" noun="watchlists" sheetTitle={`Watchlists for ${sym.ticker}`}
      items={s.watchlists.map((w) => ({ id: w.id, label: w.name }))}
      selected={s.watchlists.filter((w) => w.member).map((w) => w.id)}
      busy={toggle.isPending || create.isPending}
      onToggle={(id, on) => toggle.mutate({ id, on })}
      onCreate={(name) => create.mutateAsync(name)} createLabel={(name) => `+ Create “${name}” and add ${sym.ticker}`}
      status={err ? <span className="error">{err.message}</span> : saved ? <span className="saved">Saved</span> : undefined} />
  );
}

/** Ticker, tags, name and the page's actions. The trade buttons open the tickets (owned by the page). */
export default function StockHeader({ s, accountId, actions, onTrade, hideTrade = false }: {
  s: StockSummary; accountId: number; actions: TradeAction[]; onTrade: (side: OrderSide) => void; hideTrade?: boolean;
}) {
  const navigate = useNavigate();
  const [copyNote, setCopyNote] = useState<string | null>(null);
  const sym = s.symbol;
  const lists = s.watchlists.filter((w) => w.member).map((w) => w.name);
  const sub = [
    lists.length ? `on ${lists.join(", ")} ${lists.length === 1 ? "watchlist" : "watchlists"}` : null,
    s.scan_markets.length ? `in today's ${s.scan_markets.join(" and ")} scan picks` : null,
  ].filter((x): x is string => x !== null).join(" · ");
  const held = s.positions.length > 0;
  const short = s.positions.some((p) => p.direction === "SHORT");
  const copy = async () => {
    try {
      const r = await copyResearchRequest(sym.id, accountId);
      setCopyNote(r.copied ? "Research request copied." : r.text);
    } catch (e) { setCopyNote(e instanceof Error ? e.message : "Could not copy the request."); }
  };
  return (
    <header className="stock-head">
      <div className="stock-id">
        <h2>{sym.ticker}</h2>
        <Tag tone="line">{[sym.exchange, sym.currency].filter(Boolean).join(" · ")}</Tag>
        {held && (short ? <Tag tone="down">Short</Tag> : <Tag tone="info">Held</Tag>)}
        {s.hints.stance && <Tag tone={stanceTone[s.hints.stance]}>Research · {s.hints.stance.toLowerCase()}</Tag>}
      </div>
      {sym.name?.trim() && sym.name.trim().toUpperCase() !== sym.ticker.toUpperCase() && <div className="stock-name">{sym.name}</div>}
      {sub && <div className="stock-sub muted small">{sub}</div>}
      <div className="stock-actions">
        {!hideTrade && <TradeButtons actions={actions} onTrade={onTrade} />}
        <WatchlistsMenu s={s} />
        <OverflowMenu label="More actions" items={[
          { label: "Copy research request", onSelect: () => void copy() },
          { label: "Replay a strategy on it", onSelect: () => navigate("/replays?new=1") },
          { label: "Open on Yahoo Finance", href: `https://finance.yahoo.com/quote/${encodeURIComponent(sym.yahoo)}` },
        ]} />
      </div>
      {copyNote && <p className="muted small" role="status">{copyNote}</p>}
    </header>
  );
}
