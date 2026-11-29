import { useState, type ReactNode } from "react";
import type { ReplayPosition } from "../../../api";
import { Button, Seg, Tabs } from "../../ui";
import Summary from "./Summary";
import Timeline, { type TradeSpan } from "./Timeline";
import TradesTable from "./TradesTable";
import { applyFilter, type Filter } from "./tradeStats";

const TRADE_TABS = ["Summary", "All trades", "Timeline"] as const;
const SEG_LABEL = { ALL: "All", WIN: "Winners", LOSS: "Losers", OPEN: "Open" } as const;

/** "AAA, BBB" for the "Filtered:" line; past three, "AAA, BBB +2 more". */
function stockLabel(trades: { symbol_id: number; ticker: string }[], ids: number[]): string {
  const names = ids.map((id) => trades.find((p) => p.symbol_id === id)?.ticker).filter((t): t is string => !!t);
  return names.length > 3 ? `${names.slice(0, 2).join(", ")} +${names.length - 2} more` : names.join(", ");
}

/** The one Trades view (replays, day and investing accounts): Summary, Table and Timeline tabs over one list of
 *  positions sharing one filter, plus an optional extra tab (a replay's "Settings used"). Without trades only the
 *  extra tab shows, or `empty`. */
export default function TradesView({ rows, span, extra, empty = "No trades yet.", switcher = "tabs", tools }: {
  rows: ReplayPosition[]; span: TradeSpan; extra?: { label: string; content: ReactNode }; empty?: string;
  /** "seg": a Seg switch instead of a tab row (inside an account home's Trades tab, which is a tab already). */
  switcher?: "tabs" | "seg";
  /** Beside the Seg switch (the period), seg mode only. */
  tools?: ReactNode;
}) {
  const [tab, setTab] = useState<string>("Summary");
  const [filter, setFilter] = useState<Filter>({ seg: "ALL", symbolIds: [] });
  const has = rows.length > 0;
  const tabs: string[] = [...(has ? TRADE_TABS : []), ...(extra ? [extra.label] : [])];
  const shown = tabs.includes(tab) ? tab : tabs[0];
  if (!shown) {
    return switcher === "seg" && tools
      ? <><div className="trades-tools"><span />{tools}</div><p className="muted small">{empty}</p></>
      : <p className="muted small">{empty}</p>;
  }
  const filtered = applyFilter(rows, filter);
  const label = [filter.seg !== "ALL" && SEG_LABEL[filter.seg], stockLabel(rows, filter.symbolIds)].filter(Boolean).join(" · ");
  return (
    <>
      {!has && <p className="muted small">{empty}</p>}
      {switcher === "seg"
        ? <div className="trades-tools">
            {has ? <Seg label="Trades view" value={shown} onChange={setTab} options={tabs.map((t) => ({ value: t, label: t }))} /> : <span />}
            {tools}
          </div>
        : <div className="trades-tabs"><Tabs label="Trades view" value={shown} onChange={setTab} tabs={tabs.map((t) => ({ value: t, label: t }))} /></div>}
      {shown === "Summary" && <Summary rows={rows} onPickStock={(symbolId) => { setFilter({ seg: "ALL", symbolIds: [symbolId] }); setTab("All trades"); }} />}
      {shown === "All trades" && <TradesTable rows={rows} filter={filter} onFilter={setFilter} />}
      {shown === "Timeline" && (
        <>
          {label && <p className="small muted">Filtered: {label} · <Button kind="quiet" size="sm" onClick={() => setFilter({ seg: "ALL", symbolIds: [] })}>Clear</Button></p>}
          {filtered.length === 0 ? <p className="small muted">No trades match.</p> : <Timeline rows={filtered} span={span} />}
        </>
      )}
      {extra && shown === extra.label && extra.content}
    </>
  );
}
