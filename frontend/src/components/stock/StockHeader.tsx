import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { addWatchlistItem, removeWatchlistItem, type StockSummary } from "../../api";
import { copyResearchRequest } from "../copyRequest";
import { Button, OverflowMenu, Tag, usePopover } from "../ui";
import BackButton from "./BackButton";

const stanceTone = { BULLISH: "up", BEARISH: "down", NEUTRAL: "info" } as const;

function WatchlistsMenu({ s }: { s: StockSummary }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  usePopover(open, (refocus) => { setOpen(false); if (refocus) trigger.current?.focus(); }, [wrap]);
  const sym = s.symbol;
  const toggle = useMutation({
    mutationFn: (v: { id: number; member: boolean }) => v.member
      ? removeWatchlistItem(v.id, sym.id)
      : addWatchlistItem(v.id, { ticker: sym.ticker, currency: sym.currency, exchange: sym.exchange, con_id: null }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["stock", sym.id] });
      void qc.invalidateQueries({ queryKey: ["watchlists"] });
    },
  });
  return (
    <span className="menu-wrap" ref={wrap}>
      <button type="button" ref={trigger} className="btn btn-secondary" aria-expanded={open} onClick={() => setOpen((o) => !o)}>Watchlists</button>
      {open && (
        <div className="menu wl-menu" role="group" aria-label={`Watchlists for ${sym.ticker}`}>
          {s.watchlists.length === 0 && <div className="muted small wl-menu-empty">No watchlists yet.</div>}
          {s.watchlists.map((w) => (
            <label key={w.id} className="wl-menu-row">
              <input type="checkbox" checked={w.member} disabled={toggle.isPending}
                onChange={() => toggle.mutate({ id: w.id, member: w.member })} />
              {w.name}
            </label>
          ))}
          {toggle.isError && <div className="error small" role="status">{toggle.error.message}</div>}
        </div>
      )}
    </span>
  );
}

/** Ticker, tags, name and the page's actions. Buy and Sell open the tickets (owned by the page). */
export default function StockHeader({ s, accountId, onBuy, onSell, hideTrade = false }: {
  s: StockSummary; accountId: number; onBuy: () => void; onSell: () => void; hideTrade?: boolean;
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
  const canSell = held && s.account.kind !== "DAY";
  const copy = async () => {
    try {
      const r = await copyResearchRequest(sym.id, accountId);
      setCopyNote(r.copied ? "Research request copied." : r.text);
    } catch (e) { setCopyNote(e instanceof Error ? e.message : "Could not copy the request."); }
  };
  return (
    <header className="stock-head">
      <div className="stock-id">
        <BackButton inline />
        <h2>{sym.ticker}</h2>
        <Tag tone="line">{[sym.exchange, sym.currency].filter(Boolean).join(" · ")}</Tag>
        {held && <Tag tone="info">Held</Tag>}
        {s.hints.stance && <Tag tone={stanceTone[s.hints.stance]}>Research · {s.hints.stance.toLowerCase()}</Tag>}
      </div>
      {sym.name?.trim() && sym.name.trim().toUpperCase() !== sym.ticker.toUpperCase() && <div className="stock-name">{sym.name}</div>}
      {sub && <div className="stock-sub muted small">{sub}</div>}
      <div className="stock-actions">
        {!hideTrade && <Button kind="primary" icon="buy" onClick={onBuy}>Buy</Button>}
        {!hideTrade && canSell && <Button onClick={onSell}>Sell</Button>}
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
