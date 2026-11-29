import { useEffect, useState } from "react";
import { Button, Seg } from "./ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";
import StockSearch from "./StockSearch";
import {
  getAccountSettings, placeBracket, previewBracket, upsertSymbol,
  type BracketRequest, type BracketStop, type BracketTarget, type SymbolView,
} from "../api";
import { isQty, price, qty } from "../format";
import SinglePick from "./SinglePick";

type Sizing = "RISK" | "SHARES";
type StopKind = "PCT" | "LEVEL" | "PRICE";
type TargetKind = "NONE" | "PCT" | "R" | "LEVEL" | "PRICE";
type Side = "BUY" | "SHORT";
type StopLevel = Extract<BracketStop, { kind: "LEVEL" }>["level"];
type TargetLevel = Extract<BracketTarget, { kind: "LEVEL" }>["level"];

// A long's stop sits below the entry and its target above; a short's the other way round.
const STOP_LEVELS: Record<Side, [StopLevel, string][]> = {
  BUY: [["or_low", "Opening range low"], ["vwap", "VWAP"], ["day_low", "Low of the day"]],
  SHORT: [["or_high", "Opening range high"], ["vwap", "VWAP"], ["day_high", "High of the day"]],
};
const TARGET_LEVELS: Record<Side, [TargetLevel, string][]> = {
  BUY: [["or_high", "Opening range high"], ["vwap", "VWAP"], ["day_high", "High of the day"]],
  SHORT: [["or_low", "Opening range low"], ["vwap", "VWAP"], ["day_low", "Low of the day"]],
};

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

const positive = (v: string) => Number(v) > 0;

/** A day-trading buy or short with its stop and target attached. Lives in a Drawer (its Place button goes
 *  into the drawer's action bar). The preview comes from the server and decides whether you can place.
 *  Short shows only when the account allows shorting. */
export default function BracketTicket({ accountId, onDone, initialSymbol, initialSide = "BUY" }: {
  accountId: number; onDone: () => void; initialSymbol?: SymbolView; initialSide?: Side;
}) {
  const settings = useQuery({ queryKey: ["account-settings", accountId], queryFn: () => getAccountSettings(accountId) });
  const shortEnabled = settings.data?.short_enabled === true;
  const [chosenSide, setSide] = useState<Side>(initialSide);
  const side: Side = shortEnabled ? chosenSide : "BUY";
  const [symbol, setSymbol] = useState<SymbolView | null>(initialSymbol ?? null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [sizing, setSizing] = useState<Sizing>("RISK");
  const [shares, setShares] = useState("");
  const [orderType, setOrderType] = useState<"MARKET" | "LIMIT">("MARKET");
  const [limit, setLimit] = useState("");
  const [stopKind, setStopKind] = useState<StopKind>("PCT");
  const [stopPct, setStopPct] = useState("1");
  const [stopLevel, setStopLevel] = useState<StopLevel>(STOP_LEVELS[initialSide][0][0]);
  const [targetKind, setTargetKind] = useState<TargetKind>("R");
  const [targetPct, setTargetPct] = useState("2");
  const [targetR, setTargetR] = useState("2");
  const [stopPrice, setStopPrice] = useState("");
  const [targetPrice, setTargetPrice] = useState("");
  const [targetLevel, setTargetLevel] = useState<TargetLevel>(TARGET_LEVELS[initialSide][0][0]);
  // A level only counts on its own side (the ticket can start on Short before shorting is known to be on).
  const stopLvl = STOP_LEVELS[side].some(([v]) => v === stopLevel) ? stopLevel : STOP_LEVELS[side][0][0];
  const targetLvl = TARGET_LEVELS[side].some(([v]) => v === targetLevel) ? targetLevel : TARGET_LEVELS[side][0][0];
  const switchSide = (v: Side) => {
    setSide(v);
    setStopLevel(STOP_LEVELS[v][0][0]);
    setTargetLevel(TARGET_LEVELS[v][0][0]);
  };
  const [placing, setPlacing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const stop: BracketStop | null = stopKind === "LEVEL" ? { kind: "LEVEL", level: stopLvl }
    : stopKind === "PRICE" ? (positive(stopPrice) ? { kind: "PRICE", price: Number(stopPrice) } : null)
    : positive(stopPct) ? { kind: "PCT", pct: Number(stopPct) } : null;
  const target: BracketTarget | null = targetKind === "NONE" ? { kind: "NONE" }
    : targetKind === "LEVEL" ? { kind: "LEVEL", level: targetLvl }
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
    ...(side === "SHORT" ? { side } : {}),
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
        <Button kind="primary" disabled={!ready || stale || refused != null || placing} onClick={place}>
          <Icon name={side === "SHORT" ? "sell" : "buy"} />{side === "SHORT" ? "Place short" : "Place buy"}</Button>
      </DrawerActions>

      {symbol ? (
        <div className="fld"><span><b>{symbol.ticker}</b> <span className="muted small">{symbol.exchange} · {symbol.currency}</span></span>
          <Button kind="quiet" size="sm" onClick={() => setSymbol(null)}><Icon name="search" />Change stock</Button></div>
      ) : (
        <div className="tk-find"><StockSearch actionLabel="Use" width="full" label="Find a stock" onPick={pick} /></div>
      )}
      {lookupError && <div className="tk-warn" role="alert">{lookupError}</div>}

      {shortEnabled && (
        <Seg label="Direction" value={side} onChange={switchSide}
          options={[{ value: "BUY", label: "Buy" }, { value: "SHORT", label: "Short" }]} />
      )}
      <Seg label="Size" value={sizing} onChange={setSizing}
        options={[{ value: "RISK", label: "Size from risk" }, { value: "SHARES", label: "Shares" }]} />
      {sizing === "SHARES" && (
        <label className="fld"><span>Shares</span>
          <input type="number" min="0" step="any" inputMode="decimal" value={shares} onChange={(e) => setShares(e.target.value)} /></label>
      )}
      <Seg label="Order type" value={orderType} onChange={setOrderType}
        options={[{ value: "MARKET", label: "Market" }, { value: "LIMIT", label: "Limit" }]} />
      {orderType === "LIMIT" && (
        <label className="fld"><span>Limit price</span>
          <input type="number" min="0" step="0.01" inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} /></label>
      )}

      <div className="fld"><span>Stop</span>
        <SinglePick<StopKind> label="Stop" value={stopKind} onChange={setStopKind}
          options={[{ value: "PCT", label: side === "SHORT" ? "Percent above" : "Percent below" }, { value: "LEVEL", label: "A level" }, { value: "PRICE", label: "A price" }]} /></div>
      {stopKind === "PRICE" && (
        <label className="fld"><span>Stop price</span>
          <input type="number" min="0" step="0.01" value={stopPrice} onChange={(e) => setStopPrice(e.target.value)} /></label>
      )}
      {stopKind === "PCT" && (
        <label className="fld"><span>Stop %</span>
          <input type="number" min="0" step="0.1" value={stopPct} onChange={(e) => setStopPct(e.target.value)} /></label>
      )}
      {stopKind === "LEVEL" && (
        <div className="fld"><span>Stop level</span>
          <SinglePick<StopLevel> label="Stop level" value={stopLvl} onChange={setStopLevel}
            options={STOP_LEVELS[side].map(([value, label]) => ({ value, label }))} /></div>
      )}

      <div className="fld"><span>Target</span>
        <SinglePick<TargetKind> label="Target" value={targetKind} onChange={setTargetKind}
          options={[{ value: "R", label: "Multiple of the risk" }, { value: "PCT", label: side === "SHORT" ? "Percent below" : "Percent above" }, { value: "LEVEL", label: "A level" },
            { value: "PRICE", label: "A price" }, { value: "NONE", label: "None" }]} /></div>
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
        <div className="fld"><span>Target level</span>
          <SinglePick<TargetLevel> label="Target level" value={targetLvl} onChange={setTargetLevel}
            options={TARGET_LEVELS[side].map(([value, label]) => ({ value, label }))} /></div>
      )}

      {refused && <div className="tk-warn" role="alert">{refused}</div>}
      {p && !refused && !preview.isPlaceholderData && (
        <div className="sum sum-l" aria-label="Preview">
          <div><span>Shares</span><span>{qty(p.shares ?? "0")}</span></div>
          {side === "SHORT"
            ? <div><span>Margin set aside</span><span>{price(p.est_margin_cad ?? "0", "CAD")}</span></div>
            : <div><span>Est. cost</span><span>{price(p.est_cost_cad ?? "0", "CAD")}</span></div>}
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
