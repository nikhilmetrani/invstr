import { useState, type ReactNode } from "react";
import type { ReplayPosition } from "../../../api";
import { Button, Tabs } from "../../ui";
import Summary from "./Summary";
import Timeline, { type TradeSpan } from "./Timeline";
import TradesTable from "./TradesTable";
import { applyFilter, type Filter } from "./tradeStats";

const TRADE_TABS = ["Summary", "Table", "Timeline"] as const;
const SEG_LABEL = { ALL: "All", WIN: "Winners", LOSS: "Losers", OPEN: "Still open" } as const;

/** "AAA, BBB" for the "Filtered:" line; past three, "AAA, BBB +2 more". */
function stockLabel(trades: { symbol_id: number; ticker: string }[], ids: number[]): string {
  const names = ids.map((id) => trades.find((p) => p.symbol_id === id)?.ticker).filter((t): t is string => !!t);
  return names.length > 3 ? `${names.slice(0, 2).join(", ")} +${names.length - 2} more` : names.join(", ");
}

/** The one Trades view (replays, day and investing accounts): Summary, Table and Timeline tabs over one list of
 *  positions sharing one filter, plus an optional extra tab (a replay's "Settings used"). Without trades only the
 *  extra tab shows, or `empty`. */
export default function TradesView({ rows, span, extra, empty = "No trades yet." }: {
  rows: ReplayPosition[]; span: TradeSpan; extra?: { label: string; content: ReactNode }; empty?: string;
}) {
  const [tab, setTab] = useState<string>("Summary");
  const [filter, setFilter] = useState<Filter>({ seg: "ALL", symbolIds: [] });
  const has = rows.length > 0;
  const tabs: string[] = [...(has ? TRADE_TABS : []), ...(extra ? [extra.label] : [])];
  const shown = tabs.includes(tab) ? tab : tabs[0];
  if (!shown) return <p className="muted small">{empty}</p>;
  const filtered = applyFilter(rows, filter);
  const label = [filter.seg !== "ALL" && SEG_LABEL[filter.seg], stockLabel(rows, filter.symbolIds)].filter(Boolean).join(" · ");
  return (
    <>
      {!has && <p className="muted small">{empty}</p>}
      <Tabs label="Trades view" value={shown} onChange={setTab} tabs={tabs.map((t) => ({ value: t, label: t }))} />
      {shown === "Summary" && <Summary rows={rows} onPickStock={(symbolId) => { setFilter({ seg: "ALL", symbolIds: [symbolId] }); setTab("Table"); }} />}
      {shown === "Table" && <TradesTable rows={rows} filter={filter} onFilter={setFilter} />}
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
