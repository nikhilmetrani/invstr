import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getReplayPositions, type ReplayRow } from "../../../api";
import Summary from "./Summary";
import Timeline from "./Timeline";
import TradesTable from "./TradesTable";
import { applyFilter, type Filter } from "./tradeStats";

type Tab = "Summary" | "Table" | "Timeline";
const TABS: Tab[] = ["Summary", "Table", "Timeline"];
const SEG_LABEL = { ALL: "All", WIN: "Winners", LOSS: "Losers", OPEN: "Still open" } as const;

/** The trades of one replay: Summary, Table and Timeline tabs over one list of positions. */
export default function ReplayTradesSection({ replay }: { replay: ReplayRow }) {
  const [tab, setTab] = useState<Tab>("Summary");
  const [filter, setFilter] = useState<Filter>({ seg: "ALL", symbolId: null });
  const ready = replay.status !== "QUEUED" && replay.status !== "RUNNING";
  const q = useQuery({ queryKey: ["replays", "positions", replay.id], queryFn: () => getReplayPositions(replay.id), enabled: ready });

  if (!ready) return null;
  return (
    <section aria-label="Trades">
      <h3>Trades</h3>
      {q.isPending && <p className="muted small">Loading…</p>}
      {q.isError && <p className="error" role="alert">{q.error.message}</p>}
      {q.data && q.data.length === 0 && <p className="muted small">No trades in this replay.</p>}
      {q.data && q.data.length > 0 && (
        <>
          <div className="tabs" role="tablist" aria-label="Trades view">
            {TABS.map((t) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} className={tab === t ? "on" : undefined} onClick={() => setTab(t)}>{t}</button>
            ))}
          </div>
          {tab === "Summary" && <Summary rows={q.data} onPickStock={(symbolId) => { setFilter({ seg: "ALL", symbolId }); setTab("Table"); }} />}
          {tab === "Table" && <TradesTable rows={q.data} filter={filter} onFilter={setFilter} />}
          {tab === "Timeline" && (() => {
            const shown = applyFilter(q.data, filter);
            const label = [filter.seg !== "ALL" && SEG_LABEL[filter.seg], filter.symbolId != null && q.data.find((p) => p.symbol_id === filter.symbolId)?.ticker].filter(Boolean).join(" · ");
            return (
              <>
                {label && <p className="small muted">Filtered: {label} · <button type="button" className="link" onClick={() => setFilter({ seg: "ALL", symbolId: null })}>Clear</button></p>}
                {shown.length === 0 ? <p className="small muted">No trades match.</p> : <Timeline rows={shown} replay={replay} />}
              </>
            );
          })()}
        </>
      )}
    </section>
  );
}
