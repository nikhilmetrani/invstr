import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import {
  getAccounts, getActivitySummary, getAllStrategies, getClaudeActions, getLedger, getScans, ledgerCsvUrl,
  type ActivitySummary, type ClaudeAction, type Currency, type LedgerRow, type ScanHistoryRow, type StrategyRow,
} from "../api";
import { day, pctPoints, priceIn, qty } from "../format";
import ByClaude from "../components/ByClaude";
import Icon, { type IconName } from "../components/Icon";
import PageHeader from "../components/PageHeader";
import ScanPicks, { sourceName } from "../components/ScanPicks";
import { buildTimeline, byDay, matches, splitSummary, type Item, type ItemKind } from "./activityTimeline";

type Filter = "all" | ItemKind;
const FILTERS: [Filter, string][] = [
  ["all", "All"], ["trades", "Trades"], ["cash", "Cash"], ["scans", "Scans"], ["claude", "Claude"]];

type Period = "30d" | "year" | "all";
const PERIODS: [Period, string][] = [["30d", "30 days"], ["year", "This year"], ["all", "All time"]];

const LEDGER_PAGE = 200;
const ACTIONS_PAGE = 50;

const pad2 = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

function sinceOf(p: Period, now = new Date()): string | null {
  if (p === "all") return null;
  if (p === "year") return `${now.getFullYear()}-01-01`;
  return ymd(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 29));
}

const FLOW_LABEL: Record<string, string> = { IMPORT: "Imported holdings", REIMPORT: "Re-imported holdings" };
const CASH_LABEL: Record<string, string> = {
  DEPOSIT: "Deposit", WITHDRAWAL: "Withdrawal", FX_CONVERT: "Currency conversion", FX_CHARGE: "FX fee",
  COMMISSION: "Commission", BUY: "Buy", SELL: "Sell",
};
const CASH_ICON: Record<string, IconName> = { DEPOSIT: "cashIn", WITHDRAWAL: "cashOut", FX_CONVERT: "swap" };
const TRADE_REASON: Record<string, string> = { SIGNAL: "signal", MANUAL: "manual order", STOP: "stop hit" };

function Ico({ name, claude }: { name: IconName; claude?: boolean }) {
  return <span className={`act-ico${claude ? " claude" : ""}`}><Icon name={name} /></span>;
}

/** Both currencies when both are non-zero, else the one that is (CAD when neither). */
function perCcy(v: Record<Currency, string>, signed = false): { text: string; tone: string } {
  const fmt = (x: string, c: Currency) => {
    const s = priceIn(x, c);
    return signed && Number(x) > 0 ? `+${s}` : s;
  };
  const nz = (["CAD", "USD"] as Currency[]).filter((c) => Number(v[c]) !== 0);
  const text = nz.length === 0 ? fmt("0", "CAD") : nz.map((c) => fmt(v[c], c)).join(" · ");
  const sign = nz.length === 1 ? Math.sign(Number(v[nz[0]])) : 0;
  return { text, tone: !signed || sign === 0 ? "" : sign < 0 ? "dn" : "up" };
}

function Summary({ accountId }: { accountId: number }) {
  const [period, setPeriod] = useState<Period>("30d");
  const since = sinceOf(period);
  const q = useQuery({ queryKey: ["activity-summary", accountId, since],
    queryFn: () => getActivitySummary(accountId, since) });
  const d: ActivitySummary | undefined = q.data;
  const pnl = d && perCcy(d.realized_pnl, true);
  return (
    <section aria-label="Summary" className="act-summary">
      <div className="seg inline" role="group" aria-label="Period">
        {PERIODS.map(([k, label]) => (
          <button key={k} className={period === k ? "on" : ""} aria-pressed={period === k}
            onClick={() => setPeriod(k)}>{label}</button>
        ))}
      </div>
      <div className="act-tiles">
        <div className="act-tile"><span className="s">Net deposits</span>
          <b>{d ? (d.net_deposits_cad == null ? "—" : priceIn(d.net_deposits_cad, "CAD")) : "…"}</b></div>
        <div className="act-tile"><span className="s">Realized P&amp;L</span>
          <b className={pnl?.tone}>{pnl ? pnl.text : "…"}</b></div>
        <div className="act-tile"><span className="s">Commissions + FX fees</span>
          <b>{d ? perCcy(d.fees).text : "…"}</b></div>
        <div className="act-tile"><span className="s">Trades</span>
          <b>{d ? d.buys + d.sells : "…"}{d && d.buys + d.sells > 0 &&
            <span className="s inline"> {d.buys} {d.buys === 1 ? "buy" : "buys"} · {d.sells} {d.sells === 1 ? "sell" : "sells"}</span>}</b></div>
      </div>
      {q.isError && <p className="error" role="alert">Could not load the totals: {q.error.message}</p>}
    </section>
  );
}

function TradeRow({ r }: { r: LedgerRow }) {
  const ccy = (r.currency ?? "CAD") as Currency;
  const pnl = r.realized_pnl;
  const value = r.value;
  const why = TRADE_REASON[r.reason ?? ""] ?? r.reason;
  return (
    <>
      <Ico name={r.side === "SELL" ? "sell" : "buy"} />
      <div className="act-main">
        <span className="t">
          {r.side === "SELL" ? "Sold" : "Bought"} {r.ticker}
          <span className="tag">{r.strategy_name ?? "No strategy"}</span>
          {r.created_by === "claude" && <ByClaude reason={r.created_reason} />}
        </span>
        <span className="s">{qty(r.shares ?? "0")} sh @ {priceIn(r.price ?? "0", ccy)}{why ? ` · ${why}` : ""}</span>
      </div>
      <div className="act-right">
        {value && <span className="t num">{priceIn(value, ccy)}</span>}
        {pnl != null && <span className={`s ${Number(pnl) < 0 ? "dn" : "up"}`}>
          P&amp;L {Number(pnl) > 0 ? "+" : ""}{priceIn(pnl, ccy)}{r.pnl_pct != null ? ` · ${pctPoints(r.pnl_pct)}` : ""}
        </span>}
      </div>
    </>
  );
}

function CashRow({ r }: { r: LedgerRow }) {
  if (r.type === "flow") {
    return (
      <>
        <Ico name="box" />
        <div className="act-main"><span className="t">{FLOW_LABEL[r.kind ?? ""] ?? r.kind}</span></div>
        <div className="act-right"><span className="t num">{priceIn(r.amount_cad ?? "0", "CAD")}</span></div>
      </>
    );
  }
  const label = CASH_LABEL[r.kind ?? ""] ?? r.kind ?? "";
  const note = r.note && r.note.trim().toLowerCase() !== label.toLowerCase() ? r.note : "";
  return (
    <>
      <Ico name={CASH_ICON[r.kind ?? ""] ?? (Number(r.amount) < 0 ? "cashOut" : "cashIn")} />
      <div className="act-main">
        <span className="t">{label}</span>
        {note && <span className="s">{note}</span>}
      </div>
      <div className="act-right"><span className="t num">{priceIn(r.amount ?? "0", (r.currency ?? "CAD") as Currency)}</span></div>
    </>
  );
}

function scanLine(r: ScanHistoryRow): { text: string; warn: boolean } {
  if (r.state === "WAITING") return { text: "Waiting for the open", warn: false };
  if (r.state === "LATE") return { text: "Running late", warn: true };
  if (r.state === "FAILED" || r.state === "NOT_RUN") {
    const reason = r.failed[0]?.reason ?? "It hadn't run by 10:30 (the app may have been off)";
    return { text: `Didn't run · ${reason}`, warn: true };
  }
  const src = r.sources.map(sourceName).join(", ");
  const signals = r.checked ? (r.buy_signals === 0 ? "no buy signals" : "") : "buy signals checked at the close";
  return { text: [src, signals].filter(Boolean).join(" · "), warn: false };
}

function ScanRow({ r, onOpen }: { r: ScanHistoryRow; onOpen: () => void }) {
  const l = scanLine(r);
  const ran = r.state === "RAN";
  const k = r.buy_signals;
  const hit = ran && r.checked && k > 0;
  return (
    <>
      <Ico name="scan" />
      <div className={`act-main${ran && r.checked && k === 0 ? " quiet" : ""}`}>
        <span className="t">Morning scan{ran ? ` · ${r.count} ${r.count === 1 ? "pick" : "picks"}` : ""}</span>
        <span className={`s${l.warn ? " warn" : ""}`}>
          {l.text}{hit && <>{l.text ? " · " : ""}<b className="up">{k} {k === 1 ? "buy signal" : "buy signals"}</b></>}
        </span>
      </div>
      {ran && <div className="act-right"><button className="act-btn" onClick={onOpen}>See picks</button></div>}
    </>
  );
}

function ClaudeRow({ a, strategy }: { a: ClaudeAction; strategy?: StrategyRow }) {
  const { title, detail } = splitSummary(a.summary);
  const t = new Date(a.created_at);
  const time = Number.isNaN(t.getTime()) ? "" : `${pad2(t.getHours())}:${pad2(t.getMinutes())}`;
  return (
    <>
      <Ico name="spark" claude />
      <div className="act-main">
        <span className="t">{title}<span className="tag by-claude">Claude</span></span>
        {detail && <span className="s act-detail">{detail}</span>}
        {a.reason
          ? <details className="act-why"><summary className="s">Why{time && ` · ${time}`}</summary><p>{a.reason}</p></details>
          : time && <span className="s">{time}</span>}
      </div>
      {strategy && (
        <div className="act-right">
          <span className={`tag${strategy.locked ? " warn" : ""}`}>{strategy.locked ? "Rules locked" : "Rules editable"}</span>
          <Link className="s" to="/strategies">Open strategy</Link>
        </div>
      )}
    </>
  );
}

function dayLabel(d: string): string {
  return d === ymd(new Date()) ? `Today · ${day(d)}` : day(d);
}

export default function Activity() {
  const accountId = Number(useParams().accountId);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [pages, setPages] = useState(1);
  const [picks, setPicks] = useState<string | null>(null);
  const ledgerLimit = LEDGER_PAGE * pages;
  const actionsLimit = ACTIONS_PAGE * pages;
  const ledger = useQuery({ queryKey: ["ledger", accountId, ledgerLimit],
    queryFn: () => getLedger(accountId, ledgerLimit), enabled: accountId > 0 });
  const scans = useQuery({ queryKey: ["scans", accountId], queryFn: () => getScans(accountId) });
  const actions = useQuery({ queryKey: ["claude-actions", accountId, actionsLimit],
    queryFn: () => getClaudeActions(actionsLimit, accountId) });
  const strategies = useQuery({ queryKey: ["strategies", "all"], queryFn: getAllStrategies });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const investing = accounts.data?.find((x) => x.id === accountId)?.kind === "INVESTING";

  const { items, more } = buildTimeline({
    ledger: ledger.data ?? [], ledgerLimit,
    scans: scans.data ?? [],
    actions: actions.data?.actions ?? [], actionsTotal: actions.data?.total ?? 0,
  });
  const searched = items.filter((it) => matches(it, search));
  const counts: Record<Filter, number> = { all: searched.length, trades: 0, cash: 0, scans: 0, claude: 0 };
  searched.forEach((it) => { counts[it.kind] += 1; });
  const shown = searched.filter((it) => filter === "all" || it.kind === filter);
  const strategyById = new Map((strategies.data ?? []).map((s) => [s.id, s]));

  const row = (it: Item) => {
    switch (it.kind) {
      case "trades": return it.row.type === "trade" ? <TradeRow r={it.row} /> : <CashRow r={it.row} />;
      case "cash": return <CashRow r={it.row} />;
      case "scans": return <ScanRow r={it.scan} onOpen={() => setPicks(it.scan.date)} />;
      case "claude": return <ClaudeRow a={it.action}
        strategy={it.action.strategy_id != null ? strategyById.get(it.action.strategy_id) : undefined} />;
    }
  };

  return (
    <div className="activity">
      <PageHeader title="Activity">
        <a className="act-btn" href={ledgerCsvUrl(accountId)} download><Icon name="download" />Export CSV</a>
      </PageHeader>
      <Summary accountId={accountId} />
      <div className="act-tools">
        <div className="seg inline" role="group" aria-label="Show" style={{ margin: 0 }}>
          {FILTERS.map(([k, label]) => (
            <button key={k} className={filter === k ? "on" : ""} aria-pressed={filter === k}
              onClick={() => setFilter(k)}>{label}{k !== "all" && counts[k] > 0 && <span className="n">{counts[k]}</span>}</button>
          ))}
        </div>
        <label className="act-search">
          <Icon name="search" />
          <input type="search" placeholder="Search ticker" aria-label="Search ticker" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </label>
      </div>
      {ledger.isPending ? <p className="muted">Loading…</p>
        : ledger.isError ? <p className="error" role="alert">Could not load activity: {ledger.error.message}</p>
        : shown.length === 0 ? <p className="muted">{search.trim() ? "Nothing matches." : "Nothing here yet."}</p>
        : byDay(shown).map(([d, group]) => (
          <section key={d} aria-label={day(d)} className="act-day">
            <h3>{dayLabel(d)}</h3>
            <ul className="plain">
              {group.map((it) => (
                <li key={it.key} className={`act-row${it.kind === "scans" && it.scan.checked && it.scan.buy_signals > 0 ? " hit" : ""}`}
                  data-kind={it.kind}>{row(it)}</li>
              ))}
            </ul>
          </section>
        ))}
      {more && !ledger.isPending && (
        <div className="act-more"><button className="act-btn" onClick={() => setPages((p) => p + 1)}>Show older</button></div>
      )}
      {picks && <ScanPicks accountId={accountId} date={picks} withResearch={investing} onClose={() => setPicks(null)} />}
    </div>
  );
}
