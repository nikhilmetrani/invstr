import { useEffect, useState } from "react";
import Icon from "./Icon";
import TickerLink from "./TickerLink";
import Drawer from "./Drawer";
import { Button, Seg, Skeleton, Tag } from "./ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  getAccountSettings, getLatestResearch, getQuote, placeOrder, previewOrder,
  type Currency, type OrderRequest, type OrderSide, type OrderType, type PreviewHolding, type Tif,
} from "../api";
import ResearchBadge from "./ResearchBadge";
import { useResearch } from "./useResearch";
import { isQty, money, price, priceIn, qty } from "../format";
import { asOf, moveClass, quotePollMs, signedPct, useFlash } from "./quoteBits";

/** The price moves this much (percent) while the ticket is open before it says so. */
const MOVED_PCT = 0.2;

export interface TicketSymbol {
  id: number; ticker: string; currency: Currency; exchange: string; last_close: string | null;
  /** Replaces "last close" in the header line, e.g. "price at 14:59". */
  price_label?: string;
}
interface Props {
  accountId: number;
  symbol: TicketSymbol;
  side?: OrderSide;
  signalId?: number | null;
  positionId?: number | null;
  /** A holding-plan step: starting shares, a PRICE stop, and the step this buy fulfils. */
  initialShares?: string;
  initialStop?: string;
  planStepId?: number | null;
  onDone: () => void;
  onClose: () => void;
}
type StopChoice = "DEFAULT" | "PCT_CUSTOM" | "PRICE" | "NONE";

function holdingLabel(h: PreviewHolding) {
  return `${h.source === "APP" ? (h.strategy_name ?? "App") : h.source} · ${qty(h.shares)} sh`;
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

export default function OrderTicket({ accountId, symbol, side: initialSide, signalId, positionId, initialShares, initialStop, planStepId, onDone, onClose }: Props) {
  const [side, setSide] = useState<OrderSide>(initialSide ?? "BUY");
  const [orderType, setOrderType] = useState<OrderType>("MARKET");
  const [limit, setLimit] = useState("");
  const [shares, setShares] = useState(initialShares ?? "");
  const [touched, setTouched] = useState(initialShares != null);
  const [stopChoice, setStopChoice] = useState<StopChoice>(initialStop ? "PRICE" : "DEFAULT");
  const [stopValue, setStopValue] = useState(initialStop ?? "");
  const [tif, setTif] = useState<Tif>("DAY");
  const [chosen, setChosen] = useState<number | null>(positionId ?? null);
  const [reviewed, setReviewed] = useState<OrderRequest | null>(null);
  const confirming = reviewed != null;
  const [placing, setPlacing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const quote = useQuery({
    queryKey: ["quote", symbol.id], queryFn: () => getQuote(symbol.id), retry: false,
    refetchInterval: (query) => quotePollMs(query.state.data?.market_open),
  });
  const qd = quote.data?.price ? quote.data : undefined;
  // A cached quote from an earlier ticket is shown at once but is neither the baseline nor a
  // reason to flash: only prices fetched after this ticket opened count.
  const fresh = quote.isFetchedAfterMount && qd?.price ? qd : undefined;
  const flash = useFlash(fresh?.price);
  // The price when the ticket was first priced, to say how far it has moved since; it starts
  // over when the quote changes from a close to a minute price (the market opened).
  const [opened, setOpened] = useState<{ price: string; kind: string | null } | null>(null);
  useEffect(() => {
    if (fresh?.price && (opened == null || opened.kind !== fresh.price_kind)) setOpened({ price: fresh.price, kind: fresh.price_kind });
  }, [opened, fresh?.price, fresh?.price_kind]);
  const moved = fresh?.price && opened && Number(opened.price) > 0 ? (Number(fresh.price) / Number(opened.price) - 1) * 100 : 0;

  const settings = useQuery({ queryKey: ["account-settings", accountId], queryFn: () => getAccountSettings(accountId) });

  const rq = useQuery({ queryKey: ["research-latest", [symbol.id]], queryFn: () => getLatestResearch([symbol.id]), retry: false });
  const researchNote = rq.data?.[String(symbol.id)];
  const research = useResearch(accountId, []);
  const firstSentence = (t: string) => /^.*?[.!?](?=\s|$)/s.exec(t.trim())?.[0] ?? t.trim();

  const [holdings, setHoldings] = useState<PreviewHolding[]>([]);
  const selected = side === "SELL"
    ? holdings.find((h) => h.id === chosen) ?? (holdings.length === 1 ? holdings[0] : undefined)
    : undefined;

  // Fractional shares: up to 4 decimal places.
  const sharesOk = isQty(shares);
  const sharesN = sharesOk ? Number(shares) : 0;
  const limitOk = orderType === "MARKET" || Number(limit) > 0;
  const stopOk = side === "SELL" || stopChoice === "DEFAULT" || stopChoice === "NONE" || Number(stopValue) > 0;

  const buildRequest = (n: string): OrderRequest => {
    const req: OrderRequest = {
      side, symbol_id: symbol.id, shares: n, order_type: orderType,
      limit_price: orderType === "LIMIT" ? limit : null, tif, signal_id: signalId ?? null,
      position_id: side === "SELL" ? (selected?.id ?? null) : null,
    };
    if (side === "BUY" && planStepId != null) req.plan_step_id = planStepId;
    if (side === "SELL") req.stop_mode = "NONE";
    else if (stopChoice === "NONE") req.stop_mode = "NONE";
    else if (stopChoice === "PRICE") { req.stop_mode = "PRICE"; req.stop_value = stopValue || null; }
    else { req.stop_mode = "PCT"; req.stop_value = stopChoice === "PCT_CUSTOM" && stopValue ? stopValue : null; }
    return req;
  };

  // Sent as a canonical decimal (".5" -> "0.5", "3." -> "3").
  const sharesStr = sharesOk ? String(Number(shares)) : "1";
  const previewReq = buildRequest(sharesStr);
  const key = JSON.stringify(previewReq);
  const debounced = useDebounced(key, 300);
  const preview = useQuery({
    queryKey: ["order-preview", accountId, debounced, qd?.price_at ?? null],
    // The typed request travels with the data, so a refetch for a new quote price (same request) keeps the summary.
    queryFn: async () => ({ req: debounced, p: await previewOrder(accountId, JSON.parse(debounced) as OrderRequest) }),
    enabled: limitOk,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const p = preview.data?.p;
  const matches = preview.data?.req === key;
  // The preview knows the signal's strategy stop; the account setting is the fallback.
  const stopPct = p?.default_stop_pct ?? settings.data?.stop_pct;
  const defaultPct = stopPct != null ? `${Number(stopPct)}%` : "Default";

  useEffect(() => { if (p) setHoldings(p.holdings); }, [p]);

  // Default the share count until the user types one.
  useEffect(() => {
    if (touched || reviewed) return;
    if (side === "SELL") { if (selected) setShares(qty(selected.shares)); }
    else if (p?.suggested_shares != null && Number(p.suggested_shares) > 0) setShares(qty(p.suggested_shares));
  }, [touched, reviewed, side, selected, p]);

  const canSell = holdings.length > 0;
  const switchSide = (s: OrderSide) => {
    setSide(s); setTouched(false); setShares(""); setReviewed(null); setError(null);
    if (s === "SELL" && holdings.length !== 1) setChosen((c) => (holdings.some((h) => h.id === c) ? c : null));
  };

  const warnings = [...(p?.warnings ?? [])];
  const overHeld = side === "SELL" && selected != null && sharesN > Number(selected.shares);
  if (overHeld) warnings.push(`you hold only ${qty(selected!.shares)} shares`);
  if (shares.trim() !== "" && !sharesOk) warnings.push("shares must be more than 0, with at most 4 decimal places");
  if (side === "BUY" && stopChoice === "NONE" && holdings.some((h) => h.source === "APP"))
    warnings.push(`this removes the stop on your existing ${symbol.ticker} holding`);

  // No blind orders: Review needs a current, successful preview.
  const stale = !matches || preview.isError || !p;
  const blocked = !sharesOk || !limitOk || !stopOk || (side === "SELL" && !selected) || overHeld;
  const showSummary = !!p && !stale;
  const waitingSummary = limitOk && !preview.isError && !showSummary;
  const verb = side === "BUY" ? "buy" : "sell";

  const change = (fn: () => void) => () => { fn(); setReviewed(null); setError(null); };
  const place = async () => {
    setPlacing(true); setError(null);
    try { await placeOrder(accountId, reviewed!); onDone(); }
    catch (e) { setError(e instanceof Error ? e.message : "could not place order"); }
    finally { setPlacing(false); }
  };

  const note = orderType === "LIMIT"
    ? (Number(limit) > 0
      ? `Fills on the next trading day if ${symbol.ticker} trades at or ${side === "BUY" ? "below" : "above"} ${price(limit)}.`
      : null)
    : "Fills at the next open.";
  const usd = (p?.currency ?? symbol.currency) === "USD";
  const lastLine = !qd && symbol.last_close ? ` · ${symbol.price_label ?? "last close"} ${price(symbol.last_close, symbol.currency)}` : "";

  const actions = !confirming ? (
    <Button kind="primary" block icon="check" disabled={blocked || stale} onClick={() => setReviewed(buildRequest(sharesStr))}>
      Review {verb}</Button>
  ) : (
    <>
      <Button kind="primary" block icon={side === "BUY" ? "buy" : "sell"} disabled={blocked || placing} onClick={place}>
        Place {verb} order</Button>
      <Button kind="quiet" block icon="back" onClick={() => setReviewed(null)}>Back</Button>
    </>
  );
  const footer = (<>{actions}<span className="row-meta tk-paper">Paper trade · nothing is sent to IBKR</span></>);

  return (
    <>
    <Drawer title={`${side === "BUY" ? "Buy" : "Sell"} ${symbol.ticker}`}
      heading={<>{side === "BUY" ? "Buy" : "Sell"} <TickerLink symbolId={symbol.id} ticker={symbol.ticker} currency={symbol.currency} /></>} onClose={onClose} actions={footer}>
      <div className="ticket">
        <div className="tk-s">
          <Tag>{symbol.exchange} · {symbol.currency}</Tag>{lastLine}
        </div>
        {qd?.price && (
          <div className="tk-quote">
            <div className="row">
              <span className={`tk-big ${flash}`}>{priceIn(qd.price, symbol.currency)}</span>
              {qd.change_pct != null && (
                <span className={`tk-chg ${moveClass(qd.change_pct)}`}>
                  {signedPct(qd.change_pct)} {qd.price_kind === "minute" ? "today" : "on the last day"}
                </span>
              )}
            </div>
            <div className="row-meta">
              {qd.price_kind === "minute" && qd.price_at
                ? `as of ${asOf(qd.price_at)}${qd.market_open ? " · updates every minute" : ""}`
                : "last close"}
            </div>
          </div>
        )}
        {Math.abs(moved) >= MOVED_PCT && (
          <div className="tk-moved" role="status">
            The price moved {signedPct(moved, 1)} since you opened this ticket. Your limit price stays as you typed it.
          </div>
        )}
        {error && <div className="tk-warn" role="alert">{error}</div>}
        {note && <div className="note">{note}</div>}
        {researchNote && (
          <div className="research-box">
            <ResearchBadge note={researchNote} onOpen={() => research.api.open(symbol.id, symbol.ticker)} />
            <span className="research-first">{firstSentence(researchNote.summary)}</span>
            <Button kind="quiet" size="sm" onClick={() => research.api.open(symbol.id, symbol.ticker)}>Read note</Button>
          </div>
        )}
        <Seg block label="Side" value={side} onChange={(v) => switchSide(v)}
          options={[{ value: "BUY", label: "Buy" }, { value: "SELL", label: "Sell", disabled: !canSell }]} />
        <Seg block label="Order type" value={orderType} onChange={(v) => change(() => setOrderType(v))()}
          options={[{ value: "MARKET", label: "Market" }, { value: "LIMIT", label: "Limit" }]} />

        {orderType === "LIMIT" && (
          <label className="fld"><span>Limit price</span>
            <input type="number" min="0" step="0.01" inputMode="decimal" value={limit}
              onChange={(e) => change(() => setLimit(e.target.value))()} /></label>
        )}
        {side === "SELL" && holdings.length > 1 && (
          <label className="fld"><span>Holding</span>
            <select value={chosen ?? ""} onChange={(e) => change(() => {
              setChosen(e.target.value ? Number(e.target.value) : null); setTouched(false); setShares("");
            })()}>
              <option value="">Choose a holding</option>
              {holdings.map((h) => <option key={h.id} value={h.id}>{holdingLabel(h)}</option>)}
            </select></label>
        )}
        <label className="fld"><span>Shares</span>
          <input type="number" min="0" step="any" inputMode="decimal" value={shares}
            onChange={(e) => change(() => { setShares(e.target.value); setTouched(true); })()} /></label>
        {side === "BUY" && p?.suggested_shares != null && (Number(p.suggested_shares) > 0
          ? <div className="hint">Risk rules suggest {qty(p.suggested_shares)}{p.max_shares != null && ` (max ${qty(p.max_shares)})`}</div>
          : <div className="hint">Your risk rules allow less than 1 share at this price.</div>)}
        {side === "BUY" && (
          <>
            <label className="fld"><span>Stop loss</span>
              <select value={stopChoice} onChange={(e) => change(() => {
                setStopChoice(e.target.value as StopChoice); setStopValue("");
              })()}>
                <option value="DEFAULT">{defaultPct}</option>
                <option value="PCT_CUSTOM">Custom %</option>
                <option value="PRICE">Price</option>
                <option value="NONE">None</option>
              </select></label>
            {stopChoice === "PCT_CUSTOM" && (
              <label className="fld"><span>Stop %</span>
                <input type="number" min="0" step="0.1" value={stopValue}
                  onChange={(e) => change(() => setStopValue(e.target.value))()} /></label>
            )}
            {stopChoice === "PRICE" && (
              <label className="fld"><span>Stop price</span>
                <input type="number" min="0" step="0.01" value={stopValue}
                  onChange={(e) => change(() => setStopValue(e.target.value))()} /></label>
            )}
          </>
        )}
        <label className="fld"><span>Good for</span>
          <select value={tif} onChange={(e) => change(() => setTif(e.target.value as Tif))()}>
            <option value="DAY">Day</option>
            <option value="GTC">Until cancelled</option>
          </select></label>

        {showSummary && p && (
          <div className="sum sum-l">
            <div><span>{side === "BUY" ? "Est. cost" : "Est. proceeds"}</span><span>{price(p.est_cost, p.currency)}</span></div>
            <div><span>Commission</span><span>{price(p.commission, p.currency)}</span></div>
            {side === "BUY" && usd && (
              <>
                <div><span>Convert from CAD</span><span>{price(p.convert_cad, "CAD")}</span></div>
                <div><span>FX fee</span><span>{price(p.fx_fee_cad, "CAD")}</span></div>
              </>
            )}
            <div className="tot"><span>{side === "BUY" ? "Total in CAD" : "Net proceeds in CAD"}</span>
              <span>{price(side === "BUY" ? p.total_cad : p.total_cad.replace(/^-/, ""), "CAD")}</span></div>
            <div><span>Buying power after</span><span>{money(p.buying_power_after_cad, "CAD")}</span></div>
          </div>
        )}
        {waitingSummary && <Skeleton lines={4} />}
        {preview.error && !preview.isFetching && (
          <div className="tk-warn" role="alert">
            {(preview.error as Error).message}{" "}
            <Button kind="quiet" size="sm" onClick={() => void preview.refetch()}><Icon name="refresh" />Try again</Button>
          </div>
        )}
        {warnings.length > 0 && (
          <ul className="tk-warn plain">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        )}

        {confirming && reviewed && (
          <div className="note">
            {qty(reviewed.shares)} shares{reviewed.limit_price ? ` at limit ${price(reviewed.limit_price)}` : " at market"}
          </div>
        )}
      </div>
    </Drawer>
      {research.ui}
    </>
  );
}
