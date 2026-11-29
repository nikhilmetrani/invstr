import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import TickerLink from "../components/TickerLink";
import { Link } from "react-router-dom";
import { getOverview, getSummary, getWatchlists, getOverviewHistory, type AccountKind, type HistoryRange } from "../api";
import { setupLine } from "../accountSetup";
import Icon from "../components/Icon";
import AccountsTable, { type AccountExtra } from "../components/overview/AccountsTable";
import PageHeader from "../components/PageHeader";
import { useStatus } from "../components/useStatus";
import ValueChart from "../components/ValueChart";
import { Change } from "../components/valueBits";
import { Button, Empty, FilterBar, Range, SectionHead, Skeleton, Tag } from "../components/ui";
import SinglePick from "../components/SinglePick";
import { pctPoints, plural, price, qty, signedPrice } from "../format";

type Filter = "ALL" | AccountKind;
const FILTERS: { value: Filter; label: string }[] = [{ value: "ALL", label: "All" }, { value: "INVESTING", label: "Investing" }, { value: "DAY", label: "Day trading" }];
const KEY = "all.kind";

function readFilter(): Filter {
  try { const v = localStorage.getItem(KEY); return v === "INVESTING" || v === "DAY" ? v : "ALL"; } catch { return "ALL"; }
}

/** Every account on one page: a combined total and chart, a grouped table, holdings and what needs attention. */
export default function AllAccounts() {
  const [filter, setFilter] = useState<Filter>(readFilter);
  const [range, setRange] = useState<HistoryRange>("1M");
  const [allHoldings, setAllHoldings] = useState(false);
  const kind = filter === "ALL" ? undefined : filter;
  const choose = (f: Filter) => { setFilter(f); try { localStorage.setItem(KEY, f); } catch { /* storage unavailable */ } };

  const ov = useQuery({ queryKey: ["overview"], queryFn: getOverview });
  const history = useQuery({ queryKey: ["overview-history", range, kind ?? "ALL"], queryFn: () => getOverviewHistory(range, kind) });
  const { status } = useStatus();
  const summary = useQuery({ queryKey: ["summary"], queryFn: getSummary });
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const setups = useMemo(() => summary.data ? new Map<number, AccountExtra>(summary.data.filter((r) => r.account_id !== null && r.setup).map((r) => {
    const names = (lists.data ?? []).filter((l) => r.setup!.watchlist_ids.includes(l.id)).map((l) => l.name);
    const line = setupLine(r.setup!, names).map((m) => (m === "auto trading on" ? <span key={m} className="up">{m}</span> : m));
    return [r.account_id!, { line, platform: r.platform, created_by: r.created_by, reason: r.reason }];
  })) : undefined, [summary.data, lists.data]);

  const o = ov.data;
  const kinds: AccountKind[] = kind ? [kind] : ["INVESTING", "DAY"];
  const shown = o?.accounts.filter((a) => kinds.includes(a.kind)) ?? [];
  const totals = o && (kind ? o.groups[kind] : o.total);
  // Holdings and Needs attention stay across all accounts: the toggle filters only the table and the chart.
  const holdings = o?.holdings ?? [];
  const holdingRows = allHoldings ? holdings : holdings.slice(0, 6);
  const pct = o && !kind && o.total.change_pct != null ? Number(o.total.change_pct) : null;

  const kindOf = new Map((o?.accounts ?? []).map((a) => [a.id, a.kind]));
  // Only investing homes have #holding anchors; a stock held only in day accounts links to the first account.
  const holdingLink = (h: (typeof holdings)[number]) => {
    const inv = h.accounts.find((a) => kindOf.get(a.id) === "INVESTING");
    const target = inv ?? h.accounts[0];
    const ticker = <><TickerLink symbolId={h.symbol_id} ticker={h.ticker} currency={h.currency} />
      {h.direction === "SHORT" && <> <Tag tone="down">Short</Tag></>}</>;
    if (!target) return ticker;
    return <>{ticker} <Link className="faint small" to={inv ? `/a/${inv.id}#holding-${h.symbol_id}` : `/a/${target.id}`} aria-label={`Holding: ${h.ticker} in ${(inv ?? target).name}`}>Holding</Link></>;
  };

  const attention = [
    ...(status.data?.notifications ?? []).map((n) => ({ key: n.key, tone: n.tone, title: n.title, detail: n.detail,
      to: (n.actions.find((a) => a.kind === "link") as { to: string } | undefined)?.to ?? null as string | null })),
    ...(o?.accounts ?? []).filter((a) => a.plan_items > 0).map((a) => ({
      key: `plan:${a.id}`, tone: "warn", to: `/a/${a.id}`,
      title: `${a.name}: ${a.plan_items} plan ${a.plan_items === 1 ? "item" : "items"} to look at`, detail: "",
    })),
    ...(o?.accounts ?? []).filter((a) => a.day?.loss_hit).map((a) => ({
      key: `loss:${a.id}`, tone: "bad", to: `/a/${a.id}`, title: `${a.name}: Loss limit hit`, detail: "No new buys today.",
    })),
  ];

  return (
    <>
      <PageHeader title="All accounts" sub={o ? `${plural(o.accounts.length, "account")} · CAD` : ""}>
        <Link className="btn btn-secondary" to="/import/wealthsimple"><Icon name="upload" />Import from Wealthsimple</Link>
        <Link className="btn btn-primary" to="/accounts/new"><Icon name="plus" />New account</Link>
        <FilterBar><SinglePick size="filter" label="Show accounts" value={filter} reset="ALL" options={FILTERS} onChange={choose} /></FilterBar>
      </PageHeader>
      {ov.isError && <p className="error" role="alert">Could not load the accounts: {ov.error.message}</p>}
      {ov.isPending && <Skeleton lines={4} />}
      {o && totals && (
        <>
          <div className="hero-head">
            <div>
              <div className="hero-value">{price(totals.total_cad)}</div>
              <div className="hero-sub">
                <Change cad={totals.since_start_cad} suffix={pct == null ? undefined : ` (${pct < 0 ? "-" : "+"}${Math.abs(pct).toFixed(2)}%)`} />
                {" since start"}
                <span className="mute">
                  <span className={Number(totals.today_change_cad) < 0 ? "dn" : Number(totals.today_change_cad) > 0 ? "up" : undefined}>
                    {signedPrice(totals.today_change_cad)}</span> today
                </span>
              </div>
            </div>
            <Range value={range} onChange={setRange} />
          </div>
          {history.data && history.data.length > 1
            ? <ValueChart points={history.data} />
            : history.isPending ? <div className="chart-empty muted">Loading…</div>
            : history.isError ? <div className="chart-empty error" role="alert">Could not load the chart: {history.error.message}</div>
            : <div className="chart-empty">The chart fills in after a few daily price updates.</div>}

          {attention.length > 0 && (
            <div className="sec all-sec">
              <SectionHead title="Needs attention" count={attention.length} />
              <ul className="attn-list">
                {attention.map((n) => (
                  <li key={n.key} className={n.tone === "bad" ? "notice bad" : n.tone === "warn" ? "notice warn" : "notice"}>
                    <span className={`dot ${n.tone}`} aria-hidden="true" />
                    <div className="body">
                      {n.to ? <Link to={n.to}>{n.title}</Link> : <b>{n.title}</b>}
                      {n.detail && <span className="mute"> {n.detail}</span>}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="sec all-sec">
            <SectionHead title="Accounts" />
            <AccountsTable accounts={shown} groups={o.groups} kinds={kinds} setups={setups} />
          </div>

          <div className="sec all-sec">
            <SectionHead title="Holdings across accounts" count={holdings.length || undefined}>
              {holdings.length > 6 && (
                <Button kind="quiet" size="sm" onClick={() => setAllHoldings(!allHoldings)}>
                  {allHoldings ? "Show fewer" : `Show all ${holdings.length}`}
                </Button>
              )}
            </SectionHead>
            {holdings.length === 0 ? <Empty title="No holdings" /> : (
              <div className="tbl-wrap">
                <table className="tbl" aria-label="Holdings across accounts">
                  <thead>
                    <tr><th scope="col">Stock</th><th scope="col">Held in</th><th scope="col" className="n">Shares</th>
                      <th scope="col" className="n">Value</th><th scope="col" className="n">Today</th></tr>
                  </thead>
                  <tbody>
                    {holdingRows.map((h) => {
                      // a short gains when the stock falls
                      const gain = Number(h.day_change_pct ?? 0) * (h.direction === "SHORT" ? -1 : 1);
                      return (
                        <tr key={`${h.symbol_id}-${h.direction}`}>
                          <td>{holdingLink(h)}</td>
                          <td className="mute">{h.accounts.map((a) => a.name).join(", ")}</td>
                          <td className="n">{qty(h.shares)}</td>
                          <td className="n">{h.value_cad ? price(h.value_cad) : "n/a"}</td>
                          <td className={`n ${gain < 0 ? "dn" : gain > 0 ? "up" : ""}`}>
                            {h.day_change_pct == null ? "" : pctPoints(h.day_change_pct)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
