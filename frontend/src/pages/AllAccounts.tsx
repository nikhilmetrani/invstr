import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { getOverview, getOverviewHistory, type AccountKind, type HistoryRange } from "../api";
import AccountsTable from "../components/overview/AccountsTable";
import PageHeader from "../components/PageHeader";
import { useStatus } from "../components/useStatus";
import ValueChart from "../components/ValueChart";
import { Change, RANGES } from "../components/valueBits";
import { pctPoints, plural, price, qty, signedPrice } from "../format";

type Filter = "ALL" | AccountKind;
const FILTERS: { value: Filter; label: string }[] = [{ value: "ALL", label: "All" }, { value: "INVESTING", label: "Investing" }, { value: "DAY", label: "Day" }];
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

  const o = ov.data;
  const kinds: AccountKind[] = kind ? [kind] : ["INVESTING", "DAY"];
  const shown = o?.accounts.filter((a) => kinds.includes(a.kind)) ?? [];
  const totals = o && (kind ? o.groups[kind] : o.total);
  // Holdings and Needs attention stay across all accounts: the toggle filters only the table and the chart.
  const holdings = o?.holdings ?? [];
  const holdingRows = allHoldings ? holdings : holdings.slice(0, 6);
  const pct = o && !kind && o.total.change_pct != null ? Number(o.total.change_pct) : null;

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
      <PageHeader title="All accounts" sub={o ? plural(o.accounts.length, "account") : ""}>
        <div className="tabs" role="group" aria-label="Show accounts">
          {FILTERS.map((f) => (
            <button key={f.value} type="button" aria-pressed={f.value === filter} className={f.value === filter ? "on" : undefined}
              onClick={() => choose(f.value)}>{f.label}</button>
          ))}
        </div>
      </PageHeader>
      {ov.isError && <p className="error" role="alert">Could not load the accounts: {ov.error.message}</p>}
      {ov.isPending && <p className="muted">Loading…</p>}
      {o && totals && (
        <>
          <div className="value">
            <div className="big">{price(totals.total_cad)}</div>
            <div className="chg">
              <span className={Number(totals.today_change_cad) < 0 ? "dn" : Number(totals.today_change_cad) > 0 ? "up" : undefined}>
                {signedPrice(totals.today_change_cad)} today</span>{" · "}
              <Change cad={totals.since_start_cad} suffix={pct == null ? undefined : ` (${pct < 0 ? "-" : "+"}${Math.abs(pct).toFixed(2)}%)`} />
              {" since start"}
            </div>
          </div>
          <div className="chart-head">
            <div className="tabs" role="group" aria-label="Chart range">
              {RANGES.map((r) => (
                <button key={r.value} type="button" aria-pressed={r.value === range} className={r.value === range ? "on" : undefined}
                  onClick={() => setRange(r.value)}>{r.label}</button>
              ))}
            </div>
          </div>
          {history.data && history.data.length > 1
            ? <ValueChart points={history.data} />
            : history.isPending ? <div className="chart-empty muted">Loading…</div>
            : history.isError ? <div className="chart-empty error" role="alert">Could not load the chart: {history.error.message}</div>
            : <div className="chart-empty">The chart fills in after a few daily price updates.</div>}

          <AccountsTable accounts={shown} groups={o.groups} kinds={kinds} />

          <section>
            <h4>Holdings across accounts</h4>
            {holdings.length === 0 ? <p className="muted">No holdings.</p> : (
              <ul className="plain allholdings">
                {holdingRows.map((h) => (
                  <li key={h.symbol_id}>
                    <span className="t">{h.ticker}</span>
                    <span className="s">{qty(h.shares)} shares · {h.accounts.map((a) => a.name).join(", ")}</span>
                    <span className="num">{h.value_cad ? price(h.value_cad) : "n/a"}</span>
                    {h.day_change_pct != null && <span className={`num ${Number(h.day_change_pct) < 0 ? "dn" : Number(h.day_change_pct) > 0 ? "up" : ""}`}>{pctPoints(h.day_change_pct)}</span>}
                  </li>
                ))}
              </ul>
            )}
            {holdings.length > 6 && (
              <button type="button" className="link" onClick={() => setAllHoldings(!allHoldings)}>
                {allHoldings ? "Show fewer" : `Show all ${holdings.length}`}
              </button>
            )}
          </section>

          <section>
            <h4>Needs attention</h4>
            {attention.length === 0 ? <p className="muted">Nothing needs attention.</p> : (
              <ul className="plain allattn">
                {attention.map((n) => (
                  <li key={n.key}>
                    <span className={`dot ${n.tone}`} aria-hidden="true" />
                    <span>
                      {n.to ? <Link to={n.to}>{n.title}</Link> : <span className="t">{n.title}</span>}
                      {n.detail && <span className="s"> {n.detail}</span>}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </>
  );
}
