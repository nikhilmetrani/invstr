import { useState, type ReactNode } from "react";
import { Button } from "../../ui";
import { useQuery } from "@tanstack/react-query";
import { getReplayPositions, type ReplayRow } from "../../../api";
import { SectionHead, Tabs } from "../../ui";
import Summary from "./Summary";
import Timeline from "./Timeline";
import TradesTable from "./TradesTable";
import { applyFilter, type Filter } from "./tradeStats";

type Tab = "Summary" | "Table" | "Timeline" | "Settings used";
const TRADE_TABS: Tab[] = ["Summary", "Table", "Timeline"];
const SEG_LABEL = { ALL: "All", WIN: "Winners", LOSS: "Losers", OPEN: "Still open" } as const;

/** The trades of one replay (Summary, Table and Timeline tabs over one list of positions) and, beside them, the "Settings used" tab. */
export default function ReplayTradesSection({ replay, settings, hasResult = true }: { replay: ReplayRow; settings: ReactNode; hasResult?: boolean }) {
  const [tab, setTab] = useState<Tab>("Summary");
  const [filter, setFilter] = useState<Filter>({ seg: "ALL", symbolId: null });
  const ready = hasResult && replay.status !== "QUEUED" && replay.status !== "RUNNING";
  const q = useQuery({ queryKey: ["replays", "positions", replay.id], queryFn: () => getReplayPositions(replay.id), enabled: ready });

  const trades = q.data ?? [];
  const hasTrades = trades.length > 0;
  const shownTab: Tab = hasTrades ? tab : "Settings used";
  if (!ready) {
    return <section aria-label="Settings used"><SectionHead title="Settings used" />{settings}</section>;
  }
  return (
    <section aria-label="Trades">
      <SectionHead title="Trades" />
      {q.isPending && <p className="muted small">Loading…</p>}
      {q.isError && <p className="error" role="alert">{q.error.message}</p>}
      {q.data && !hasTrades && <p className="muted small">No trades in this replay.</p>}
      {q.data && (
        <>
          <Tabs label="Trades view" value={shownTab} onChange={setTab}
            tabs={[...(hasTrades ? TRADE_TABS : []), "Settings used" as Tab].map((t) => ({ value: t, label: t }))} />
          {shownTab === "Summary" && <Summary rows={trades} onPickStock={(symbolId) => { setFilter({ seg: "ALL", symbolId }); setTab("Table"); }} />}
          {shownTab === "Table" && <TradesTable rows={trades} filter={filter} onFilter={setFilter} />}
          {shownTab === "Timeline" && (() => {
            const shown = applyFilter(trades, filter);
            const label = [filter.seg !== "ALL" && SEG_LABEL[filter.seg], filter.symbolId != null && trades.find((p) => p.symbol_id === filter.symbolId)?.ticker].filter(Boolean).join(" · ");
            return (
              <>
                {label && <p className="small muted">Filtered: {label} · <Button kind="quiet" size="sm" onClick={() => setFilter({ seg: "ALL", symbolId: null })}>Clear</Button></p>}
                {shown.length === 0 ? <p className="small muted">No trades match.</p> : <Timeline rows={shown} replay={replay} />}
              </>
            );
          })()}
          {shownTab === "Settings used" && settings}
        </>
      )}
    </section>
  );
}
