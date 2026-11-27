import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ApiError, getAccounts, getStock, getStockQuote, resolveStock, searchSymbols, upsertSymbol, type StockQuote, type StockSummary } from "../api";
import { stockPath } from "../stockPath";
import { getLastAccount } from "../account";
import BracketTicket from "../components/BracketTicket";
import Drawer from "../components/Drawer";
import OrderTicket from "../components/OrderTicket";
import PlanEditor from "../components/PlanEditor";
import Shell from "../components/Shell";
import { useNarrow } from "../components/useSidebar";
import KeyNumbers from "../components/stock/KeyNumbers";
import ForYouTab from "../components/stock/ForYouTab";
import MarketTab from "../components/stock/MarketTab";
import ResearchTab from "../components/stock/ResearchTab";
import CompanyTab from "../components/stock/CompanyTab";
import { useOutside, type Analysts } from "../components/stock/useOutside";
import StockTabs, { readStockTab, writeStockTab, type StockTab } from "../components/stock/StockTabs";
import StockChart from "../components/stock/StockChart";
import PriceBlock from "../components/stock/PriceBlock";
import StockHeader from "../components/stock/StockHeader";
import { Button, Notice, Skeleton } from "../components/ui";

const LIVE_STATES = ["REGULAR", "PRE", "POST"];
const REFETCH_MS = 15_000;
const WATCH_MS = 60_000;

/** A weekday between 03:55 and 20:05 ET: closed now, but pre-market or the open is near. */
function nearSession(now = new Date()): boolean {
  const f = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "numeric", hour12: false });
  const parts = Object.fromEntries(f.formatToParts(now).map((x) => [x.type, x.value]));
  if (parts.weekday === "Sat" || parts.weekday === "Sun") return false;
  const mins = (Number(parts.hour) % 24) * 60 + Number(parts.minute);
  return mins >= 3 * 60 + 55 && mins <= 20 * 60 + 5;
}
function pollEvery(q: StockQuote): number | false {
  if (LIVE_STATES.includes(q.market_state)) return REFETCH_MS;
  return nearSession() ? WATCH_MS : false;
}

function NotFound({ text }: { text: string }) {
  return (
    <Notice tone="bad" title={text} action={<Link className="btn btn-secondary btn-sm" to="/">Back to Home</Link>}>
      It may have been removed, or the link is wrong.
    </Notice>
  );
}

function StockBody({ s, accountId, accountName, all, onAll }: {
  s: StockSummary; accountId: number; accountName: string | null; all: boolean; onAll: (v: boolean) => void;
}) {
  const [ticket, setTicket] = useState<"BUY" | "SELL" | null>(null);
  const [sellId, setSellId] = useState<number | null>(null);
  const [planOpen, setPlanOpen] = useState(false);
  const [tab, setTab] = useState<StockTab>(readStockTab);
  const pick = (v: StockTab) => { setTab(v); writeStockTab(v); };
  const sym = s.symbol;
  // The summary's quote is the first one; while the market is open (or in extended hours) it is refetched.
  const live = useQuery<StockQuote>({
    queryKey: ["stock-quote", sym.id], queryFn: () => getStockQuote(sym.id),
    refetchInterval: (q) => pollEvery(q.state.data ?? s.quote), staleTime: REFETCH_MS,
    initialData: s.quote, initialDataUpdatedAt: Date.now(),
  });
  const quote = live.data ?? s.quote;
  const lastClose = quote.price;
  const analysts = useOutside<Analysts>(sym.id, "analysts");
  const day = s.account.kind === "DAY";
  const narrow = useNarrow();
  const canSell = s.positions.length > 0 && !day;
  const openSell = () => { setSellId(null); setTicket("SELL"); };
  return (
    <div className={`stock-page${narrow ? " has-bar" : ""}`}>
      <StockHeader s={s} accountId={accountId} hideTrade={narrow} onBuy={() => setTicket("BUY")} onSell={openSell} />
      <section className="stock-price" aria-label="Price"><PriceBlock quote={quote} currency={sym.currency} /></section>
      <section className="stock-chart" aria-label="Chart"><StockChart symbolId={sym.id} currency={sym.currency} closeDate={quote.close_at} /></section>
      <section className="stock-keys" aria-label="Key numbers"><KeyNumbers k={s.key_numbers} currency={sym.currency} /></section>
      <section className="stock-tabs">
        <StockTabs hints={s.hints} value={tab} onChange={pick} consensus={analysts.data?.consensus ?? null} />
        <div role="tabpanel" id={`stock-tab-panel-${tab}`} aria-labelledby={`stock-tab-${tab}`}>
          {tab === "for-you" && (
            <ForYouTab s={s} accountId={accountId} accountName={accountName} all={all} onAll={onAll}
              onBuy={() => setTicket("BUY")} onPlan={() => setPlanOpen(true)}
              onSell={(p) => { setSellId(p.id); setTicket("SELL"); }} />
          )}
          {tab === "market" && <MarketTab symbolId={sym.id} price={quote.price ?? ""} currency={sym.currency} />}
          {tab === "research" && <ResearchTab symbolId={sym.id} accountId={accountId} />}
          {tab === "company" && <CompanyTab symbolId={sym.id} currency={sym.currency} />}
        </div>
      </section>
      {narrow && (
        <div className="stock-bar" role="group" aria-label="Trade">
          <Button kind="primary" icon="buy" onClick={() => setTicket("BUY")}>Buy</Button>
          {canSell && <Button onClick={openSell}>Sell</Button>}
        </div>
      )}
      {planOpen && !day && (
        <PlanEditor accountId={accountId} symbolId={sym.id} ticker={sym.ticker} positions={s.positions}
          onClose={() => setPlanOpen(false)} onExit={() => { setPlanOpen(false); setSellId(null); setTicket("SELL"); }} />
      )}
      {ticket && !day && (
        <OrderTicket key={`${ticket}-${sellId}`} accountId={accountId}
          symbol={{ id: sym.id, ticker: sym.ticker, currency: sym.currency, exchange: sym.exchange, last_close: lastClose }}
          side={ticket} positionId={ticket === "SELL" ? (sellId ?? (s.positions.length === 1 ? s.positions[0].id : null)) : null}
          onDone={() => setTicket(null)} onClose={() => setTicket(null)} />
      )}
      {ticket === "BUY" && day && (
        <Drawer title="Buy with a stop and target" onClose={() => setTicket(null)}>
          <BracketTicket accountId={accountId} onDone={() => setTicket(null)}
            initialSymbol={{ id: sym.id, ticker: sym.ticker, currency: sym.currency, exchange: sym.exchange, con_id: null, name: sym.name }} />
        </Drawer>
      )}
    </div>
  );
}

function UnknownSlug({ slug }: { slug: string }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const lookUp = async () => {
    setBusy(true); setErr(null);
    const s = slug.toUpperCase();
    const cad = /\.(TO|V)$/.test(s);
    const base = s.replace(/\.(TO|V)$/, "");
    const norm = (x: string) => x.toUpperCase().replace(/[. ]/g, "-");
    try {
      const found = (await searchSymbols(base)).filter((r) => norm(r.ticker) === base && (r.currency === "CAD") === cad);
      if (found.length === 1) { const st = await upsertSymbol(found[0]); navigate(stockPath(st), { replace: true }); return; }
      window.dispatchEvent(new CustomEvent("invstr:search", { detail: base }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Search failed");
    } finally { setBusy(false); }
  };
  return (
    <Notice tone="warn" title={`invstr doesn't know ${slug} yet`} action={<Button disabled={busy} onClick={() => void lookUp()}>Look it up</Button>}>
      {err ?? "Search for it to add it, then its page opens."}
    </Notice>
  );
}

/** `/stocks/:slug`: one stock (Yahoo-style symbol, e.g. NVDA, BRK-B, SHOP.TO), for the current account (route, else last used, else first).
 *  An old numeric link (`/stocks/7`) is resolved by id and replaced with the slug URL. */
export default function StockPage() {
  const slug = useParams().slug ?? "";
  const navigate = useNavigate();
  const numeric = /^\d+$/.test(slug);
  const resolved = useQuery({ queryKey: ["stock-slug", slug], queryFn: () => resolveStock(slug), enabled: !numeric && slug !== "", retry: false });
  const symbolId = numeric ? Number(slug) : resolved.data?.id;
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const last = getLastAccount();
  const account = accounts.data ? (accounts.data.find((a) => a.id === last) ?? accounts.data[0]) : undefined;
  const accountId = account?.id;
  const [all, setAll] = useState(false);
  const summary = useQuery({
    queryKey: ["stock", symbolId, accountId, all], queryFn: () => getStock(symbolId!, accountId!, all),
    placeholderData: (prev) => (prev?.account?.id === accountId ? prev : undefined), enabled: accountId !== undefined && symbolId !== undefined, retry: false,
  });
  const canonical = numeric ? summary.data?.symbol.slug : (resolved.data && resolved.data.slug !== slug ? resolved.data.slug : undefined);
  useEffect(() => { if (canonical) navigate(stockPath(canonical), { replace: true }); }, [canonical, navigate]);

  let body;
  if (!slug) body = <NotFound text="Unknown stock" />;
  else if (!numeric && resolved.isError) {
    body = resolved.error instanceof ApiError && resolved.error.status === 404
      ? <UnknownSlug slug={slug} />
      : <Notice tone="bad" title="Could not load the stock">{resolved.error.message}</Notice>;
  } else if (accounts.isError) body = <Notice tone="bad" title="Could not load accounts">{accounts.error.message}</Notice>;
  else if (accounts.data && accountId === undefined) body = <Notice tone="warn" title="No account yet" action={<Link className="btn btn-secondary btn-sm" to="/accounts">Accounts</Link>}>Create an account to see this stock.</Notice>;
  else if (summary.isError) {
    body = summary.error instanceof ApiError && summary.error.status === 404
      ? <NotFound text="Unknown stock" />
      : <Notice tone="bad" title="Could not load the stock">{summary.error.message}</Notice>;
  } else if (!summary.data) body = <Skeleton lines={6} />;
  else body = <StockBody key={summary.data.account.id} s={summary.data} accountId={summary.data.account.id} accountName={account?.name ?? null} all={all} onAll={setAll} />;
  return <Shell><BackButton />{body}</Shell>;
}

/** Back to the page you came from; opened directly (no in-app history), it goes Home. */
function BackButton() {
  const navigate = useNavigate();
  const { key } = useLocation();
  return (
    <div className="stock-back">
      <Button kind="quiet" size="sm" icon="back" onClick={() => (key === "default" ? navigate("/") : navigate(-1))}>Back</Button>
    </div>
  );
}
