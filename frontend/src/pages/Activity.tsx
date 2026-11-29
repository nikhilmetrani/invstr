import { Fragment, useState, type ReactNode } from "react";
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
import { Button, Empty, FilterBar, Row, Seg, Skeleton, Stat, StatStrip, Tag } from "../components/ui";
import SinglePick from "../components/SinglePick";
import TickerLink from "../components/TickerLink";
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
  COMMISSION: "Commission", BUY: "Buy", SELL: "Sell", SHORT: "Short sale", COVER: "Cover", BORROW_FEE: "Borrow fee",
};
const CASH_ICON: Record<string, IconName> = { DEPOSIT: "cashIn", WITHDRAWAL: "cashOut", FX_CONVERT: "swap" };
const TRADE_REASON: Record<string, string> = { SIGNAL: "signal", MANUAL: "manual order", STOP: "stop hit" };
const TRADE_VERB: Record<string, string> = { BUY: "Bought", SELL: "Sold", SHORT: "Shorted", COVER: "Covered" };

function Ico({ name, claude }: { name: IconName; claude?: boolean }) {
  return <span className={`act-ico${claude ? " claude" : ""}`}><Icon name={name} /></span>;
}

/** Both currencies when both are non-zero, else the one that is (CAD when neither). */
function perCcy(v: Record<Currency, string>, signed = false): { text: string; tone: "up" | "down" | undefined } {
  const fmt = (x: string, c: Currency) => {
    const s = priceIn(x, c);
    return signed && Number(x) > 0 ? `+${s}` : s;
  };
  const nz = (["CAD", "USD"] as Currency[]).filter((c) => Number(v[c]) !== 0);
  const text = nz.length === 0 ? fmt("0", "CAD") : nz.map((c) => fmt(v[c], c)).join(" · ");
  const sign = nz.length === 1 ? Math.sign(Number(v[nz[0]])) : 0;
  return { text, tone: !signed || sign === 0 ? undefined : sign < 0 ? "down" : "up" };
}

function Summary({ accountId, period }: { accountId: number; period: Period }) {
  const since = sinceOf(period);
  const q = useQuery({ queryKey: ["activity-summary", accountId, since],
    queryFn: () => getActivitySummary(accountId, since) });
  const d: ActivitySummary | undefined = q.data;
  const pnl = d && perCcy(d.realized_pnl, true);
  const trades = d ? d.buys + d.sells : 0;
  return (
    <section aria-label="Summary">
      <StatStrip>
        <Stat label="Net deposits" value={d ? (d.net_deposits_cad == null ? "—" : priceIn(d.net_deposits_cad, "CAD")) : "…"} />
        <Stat label="Realized P&L" value={pnl ? pnl.text : "…"} tone={pnl?.tone} />
        <Stat label="Fees" value={d ? perCcy(d.fees).text : "…"} sub="commissions + FX" />
        <Stat label="Trades" value={d ? trades : "…"}
          sub={d && trades > 0 ? `${d.buys} ${d.buys === 1 ? "buy" : "buys"} · ${d.sells} ${d.sells === 1 ? "sell" : "sells"}` : undefined} />
      </StatStrip>
      {q.isError && <p className="error" role="alert">Could not load the totals: {q.error.message}</p>}
    </section>
  );
}

function TradeRow({ r }: { r: LedgerRow }) {
  const ccy = (r.currency ?? "CAD") as Currency;
  const pnl = r.realized_pnl;
  const value = r.value;
  const marginCall = r.reason === "MARGIN_CALL";
  const why = marginCall ? "covered at open, the loss used up the extra margin" : TRADE_REASON[r.reason ?? ""] ?? r.reason;
  return (
    <Row lead={<Ico name={r.side === "SELL" || r.side === "SHORT" ? "sell" : "buy"} />}
      title={<>{marginCall ? "Margin call" : TRADE_VERB[r.side ?? "BUY"]} {r.symbol_id != null && r.ticker ? <TickerLink symbolId={r.symbol_id} ticker={r.ticker} currency={r.currency} /> : r.ticker}
        <Tag>{r.strategy_name ?? "No strategy"}</Tag>
        {r.created_by === "claude" && <ByClaude reason={r.created_reason} />}</>}
      meta={[`${qty(r.shares ?? "0")} sh @ ${priceIn(r.price ?? "0", ccy)}${why ? ` · ${why}` : ""}`]}
      num={value ? priceIn(value, ccy) : undefined}
      sub={pnl != null ? <span className={Number(pnl) < 0 ? "dn" : "up"}>
        P&amp;L {Number(pnl) > 0 ? "+" : ""}{priceIn(pnl, ccy)}{r.pnl_pct != null ? ` · ${pctPoints(r.pnl_pct)}` : ""}
      </span> : undefined} />
  );
}

function CashRow({ r }: { r: LedgerRow }) {
  if (r.type === "flow") {
    return <Row lead={<Ico name="box" />} title={FLOW_LABEL[r.kind ?? ""] ?? r.kind} num={priceIn(r.amount_cad ?? "0", "CAD")} />;
  }
  // borrow fees arrive grouped per stock and week, "{n} days" in the note
  const label = r.kind === "BORROW_FEE" ? `Borrow fee ${r.ticker ?? ""} · ${r.note ?? ""}` : CASH_LABEL[r.kind ?? ""] ?? r.kind ?? "";
  const note = r.kind !== "BORROW_FEE" && r.note && r.note.trim().toLowerCase() !== label.toLowerCase() ? r.note : "";
  const amount = Number(r.amount ?? 0);
  const text = priceIn(r.amount ?? "0", (r.currency ?? "CAD") as Currency);
  return (
    <Row lead={<Ico name={CASH_ICON[r.kind ?? ""] ?? (amount < 0 ? "cashOut" : "cashIn")} />}
      title={label} meta={note ? [note] : undefined}
      num={amount === 0 ? text : <span className={amount < 0 ? "dn" : "up"}>{amount > 0 ? `+${text}` : text}</span>} />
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
  // Losers (for short strategies) are their own Falling group: "Rising 10 · Falling 2".
  const falling = ran && (r.groups ?? []).some((g) => g.side === "DOWN");
  return (
    <Row lead={<Ico name="scan" />} selected={hit}
      title={`Morning scan${ran ? ` · ${r.count} ${r.count === 1 ? "pick" : "picks"}` : ""}`}
      meta={[...(falling ? [<span key="g">{r.groups!.map((g) => `${g.label} ${g.count}`).join(" · ")}</span>] : []),
        <span key="s" className={l.warn ? "warn" : undefined}>
        {l.text}{hit && <>{l.text ? " · " : ""}<b className="up">{k} {k === 1 ? "buy signal" : "buy signals"}</b></>}
      </span>]}
      actions={ran ? <Button size="sm" onClick={onOpen}>See picks</Button> : undefined} />
  );
}

function ClaudeRow({ a, strategy }: { a: ClaudeAction; strategy?: StrategyRow }) {
  const { title, detail } = splitSummary(a.summary);
  const t = new Date(a.created_at);
  const time = Number.isNaN(t.getTime()) ? "" : `${pad2(t.getHours())}:${pad2(t.getMinutes())}`;
  const lines: ReactNode[] = [];
  if (a.reason) {
    lines.push(<details key="why" className="act-why"><summary>Why{time && ` · ${time}`}</summary><p>{a.reason}</p></details>);
  } else if (time) lines.push(time);
  return (
    <Row lead={<Ico name="spark" claude />}
      title={<>{title}<Tag tone="claude">Claude</Tag></>}
      meta={detail ? [detail] : undefined} lines={lines}
      num={strategy ? <Tag tone={strategy.locked ? "warn" : "neutral"}>{strategy.locked ? "Rules locked" : "Rules editable"}</Tag> : undefined}
      sub={strategy ? <Link to="/strategies">Open strategy</Link> : undefined} />
  );
}

function dayLabel(d: string): string {
  return d === ymd(new Date()) ? `Today · ${day(d)}` : day(d);
}

export default function Activity() {
  const accountId = Number(useParams().accountId);
  const [period, setPeriod] = useState<Period>("30d");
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
        <Seg label="Period" value={period} options={PERIODS.map(([value, label]) => ({ value, label }))} onChange={setPeriod} />
        <a className="btn btn-secondary" href={ledgerCsvUrl(accountId)} download><Icon name="download" />Export CSV</a>
      </PageHeader>
      <Summary accountId={accountId} period={period} />
      <FilterBar className="act-tools">
        <SinglePick size="filter" label="Show" value={filter} reset="all" onChange={setFilter}
          options={FILTERS.map(([value, label]) => ({ value, label, meta: String(counts[value]) }))} />
        <label className="flt-search act-search">
          <Icon name="search" />
          <input type="search" placeholder="Search ticker" aria-label="Search ticker" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </label>
      </FilterBar>
      {ledger.isPending ? <Skeleton lines={4} />
        : ledger.isError ? <p className="error" role="alert">Could not load activity: {ledger.error.message}</p>
        : shown.length === 0 ? <Empty title={search.trim() ? "Nothing matches." : "Nothing here yet."} />
        : byDay(shown).map(([d, group]) => (
          <section key={d} aria-label={day(d)} className="act-day">
            <h3>{dayLabel(d)}</h3>
            {group.map((it) => <Fragment key={it.key}>{row(it)}</Fragment>)}
          </section>
        ))}
      {more && !ledger.isPending && (
        <div className="act-more"><Button onClick={() => setPages((p) => p + 1)}>Show older</Button></div>
      )}
      {picks && <ScanPicks accountId={accountId} date={picks} withResearch={investing} onClose={() => setPicks(null)} />}
    </div>
  );
}
