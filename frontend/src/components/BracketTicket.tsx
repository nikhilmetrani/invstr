import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";
import SymbolSearch from "./SymbolSearch";
import {
  placeBracket, previewBracket, upsertSymbol,
  type BracketRequest, type BracketStop, type BracketTarget, type SymbolView,
} from "../api";
import { isQty, price, qty } from "../format";

type Sizing = "RISK" | "SHARES";
type StopKind = "PCT" | "LEVEL" | "PRICE";
type TargetKind = "NONE" | "PCT" | "R" | "LEVEL" | "PRICE";
type StopLevel = Extract<BracketStop, { kind: "LEVEL" }>["level"];
type TargetLevel = Extract<BracketTarget, { kind: "LEVEL" }>["level"];

const STOP_LEVELS: [StopLevel, string][] = [
  ["or_low", "Opening range low"], ["vwap", "VWAP"], ["day_low", "Low of the day"],
];
const TARGET_LEVELS: [TargetLevel, string][] = [
  ["or_high", "Opening range high"], ["vwap", "VWAP"], ["day_high", "High of the day"],
];

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

function Seg<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: { value: T; text: string }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value}
          className={o.value === value ? "on" : undefined} onClick={() => onChange(o.value)}>{o.text}</button>
      ))}
    </div>
  );
}

const positive = (v: string) => Number(v) > 0;

/** A day-trading buy with its stop and target attached. Lives in a Drawer (its Place button goes
 *  into the drawer's action bar). The preview comes from the server and decides whether you can place. */
export default function BracketTicket({ accountId, onDone }: { accountId: number; onDone: () => void }) {
  const [symbol, setSymbol] = useState<SymbolView | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [sizing, setSizing] = useState<Sizing>("RISK");
  const [shares, setShares] = useState("");
  const [orderType, setOrderType] = useState<"MARKET" | "LIMIT">("MARKET");
  const [limit, setLimit] = useState("");
  const [stopKind, setStopKind] = useState<StopKind>("PCT");
  const [stopPct, setStopPct] = useState("1");
  const [stopLevel, setStopLevel] = useState<StopLevel>("or_low");
  const [targetKind, setTargetKind] = useState<TargetKind>("R");
  const [targetPct, setTargetPct] = useState("2");
  const [targetR, setTargetR] = useState("2");
  const [stopPrice, setStopPrice] = useState("");
  const [targetPrice, setTargetPrice] = useState("");
  const [targetLevel, setTargetLevel] = useState<TargetLevel>("or_high");
  const [placing, setPlacing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const stop: BracketStop | null = stopKind === "LEVEL" ? { kind: "LEVEL", level: stopLevel }
    : stopKind === "PRICE" ? (positive(stopPrice) ? { kind: "PRICE", price: Number(stopPrice) } : null)
    : positive(stopPct) ? { kind: "PCT", pct: Number(stopPct) } : null;
  const target: BracketTarget | null = targetKind === "NONE" ? { kind: "NONE" }
    : targetKind === "LEVEL" ? { kind: "LEVEL", level: targetLevel }
    : targetKind === "PRICE" ? (positive(targetPrice) ? { kind: "PRICE", price: Number(targetPrice) } : null)
    : targetKind === "PCT" ? (positive(targetPct) ? { kind: "PCT", pct: Number(targetPct) } : null)
    : positive(targetR) ? { kind: "R", r: Number(targetR) } : null;
  const sharesOk = sizing === "RISK" || isQty(shares);
  const limitOk = orderType === "MARKET" || positive(limit);
  const ready = symbol != null && stop != null && target != null && sharesOk && limitOk;

  const request: BracketRequest | null = ready ? {
    symbol_id: symbol.id, order_type: orderType, stop, target,
    ...(sizing === "SHARES" ? { shares: shares.trim() } : {}),
    ...(orderType === "LIMIT" ? { limit_price: limit } : {}),
  } : null;
  const key = JSON.stringify(request);
  const debounced = useDebounced(key, 300);
  const preview = useQuery({
    queryKey: ["bracket-preview", accountId, debounced],
    queryFn: () => previewBracket(accountId, JSON.parse(debounced) as BracketRequest),
    enabled: request != null,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const p = request ? preview.data : undefined;
  const stale = debounced !== key || preview.isFetching || preview.isError || !p;
  const refused = p?.refused ?? null;

  const pick = async (ref: Parameters<typeof upsertSymbol>[0]) => {
    setLookupError(null);
    try { setSymbol(await upsertSymbol(ref)); }
    catch (e) { setLookupError(e instanceof Error ? e.message : "could not add the stock"); }
  };
  const place = async () => {
    if (!request) return;
    setPlacing(true); setError(null);
    try { await placeBracket(accountId, request); onDone(); }
    catch (e) { setError(e instanceof Error ? e.message : "could not place the order"); }
    finally { setPlacing(false); }
  };

  return (
    <div className="ticket" role="region" aria-label="Bracket ticket">
      <DrawerActions>
        <button type="button" className="primary" disabled={!ready || stale || refused != null || placing} onClick={place}>
          <Icon name="buy" />Place buy</button>
      </DrawerActions>

      {symbol ? (
        <div className="fld"><span><b>{symbol.ticker}</b> <span className="muted small">{symbol.exchange} · {symbol.currency}</span></span>
          <button type="button" className="link" onClick={() => setSymbol(null)}><Icon name="search" />Change stock</button></div>
      ) : (
        <div className="fld"><SymbolSearch label="Find a stock" onPick={pick} /></div>
      )}
      {lookupError && <div className="tk-warn" role="alert">{lookupError}</div>}

      <Seg label="Size" value={sizing} onChange={setSizing}
        options={[{ value: "RISK", text: "Size from risk" }, { value: "SHARES", text: "Shares" }]} />
      {sizing === "SHARES" && (
        <label className="fld"><span>Shares</span>
          <input type="number" min="0" step="any" inputMode="decimal" value={shares} onChange={(e) => setShares(e.target.value)} /></label>
      )}
      <Seg label="Order type" value={orderType} onChange={setOrderType}
        options={[{ value: "MARKET", text: "Market" }, { value: "LIMIT", text: "Limit" }]} />
      {orderType === "LIMIT" && (
        <label className="fld"><span>Limit price</span>
          <input type="number" min="0" step="0.01" inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} /></label>
      )}

      <label className="fld"><span>Stop</span>
        <select value={stopKind} onChange={(e) => setStopKind(e.target.value as StopKind)}>
          <option value="PCT">Percent below</option>
          <option value="LEVEL">A level</option>
          <option value="PRICE">A price</option>
        </select></label>
      {stopKind === "PRICE" && (
        <label className="fld"><span>Stop price</span>
          <input type="number" min="0" step="0.01" value={stopPrice} onChange={(e) => setStopPrice(e.target.value)} /></label>
      )}
      {stopKind === "PCT" && (
        <label className="fld"><span>Stop %</span>
          <input type="number" min="0" step="0.1" value={stopPct} onChange={(e) => setStopPct(e.target.value)} /></label>
      )}
      {stopKind === "LEVEL" && (
        <label className="fld"><span>Stop level</span>
          <select value={stopLevel} onChange={(e) => setStopLevel(e.target.value as StopLevel)}>
            {STOP_LEVELS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
          </select></label>
      )}

      <label className="fld"><span>Target</span>
        <select value={targetKind} onChange={(e) => setTargetKind(e.target.value as TargetKind)}>
          <option value="R">Multiple of the risk</option>
          <option value="PCT">Percent above</option>
          <option value="LEVEL">A level</option>
          <option value="PRICE">A price</option>
          <option value="NONE">None</option>
        </select></label>
      {targetKind === "R" && (
        <label className="fld"><span>Target × risk</span>
          <input type="number" min="0" step="0.1" value={targetR} onChange={(e) => setTargetR(e.target.value)} /></label>
      )}
      {targetKind === "PCT" && (
        <label className="fld"><span>Target %</span>
          <input type="number" min="0" step="0.1" value={targetPct} onChange={(e) => setTargetPct(e.target.value)} /></label>
      )}
      {targetKind === "PRICE" && (
        <label className="fld"><span>Target price</span>
          <input type="number" min="0" step="0.01" value={targetPrice} onChange={(e) => setTargetPrice(e.target.value)} /></label>
      )}
      {targetKind === "LEVEL" && (
        <label className="fld"><span>Target level</span>
          <select value={targetLevel} onChange={(e) => setTargetLevel(e.target.value as TargetLevel)}>
            {TARGET_LEVELS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
          </select></label>
      )}

      {refused && <div className="tk-warn" role="alert">{refused}</div>}
      {p && !refused && !preview.isPlaceholderData && (
        <div className="sum" aria-label="Preview">
          <div><span>Shares</span><span>{qty(p.shares ?? "0")}</span></div>
          <div><span>Est. cost</span><span>{price(p.est_cost_cad ?? "0", "CAD")}</span></div>
          <div><span>Stop</span><span>{p.stop ? price(p.stop) : "set at the fill"}</span></div>
          <div><span>Target</span><span>{p.target ? price(p.target) : "none"}</span></div>
          <div><b>Money at risk</b><b>{price(p.risk_cad ?? "0", "CAD")}</b></div>
        </div>
      )}
      {preview.isError && !preview.isFetching && (
        <div className="tk-warn" role="alert">{(preview.error as Error).message}</div>
      )}
      {p && p.warnings.length > 0 && (
        <ul className="tk-warn plain">{p.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      {error && <div className="tk-warn" role="alert">{error}</div>}
      <div className="note">The order is paper only and fills on the next minute bar.</div>
    </div>
  );
}
