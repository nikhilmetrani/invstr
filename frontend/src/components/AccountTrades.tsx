import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { getAccountPositions, type TradesRange } from "../api";
import { marketOpen } from "../market";
import TradesView from "./replays/trades/TradesView";
import { Range, SectionHead } from "./ui";

const DAY_RANGES: { value: TradesRange; label: string }[] = [
  { value: "TODAY", label: "Today" }, { value: "1W", label: "Week" }, { value: "1M", label: "Month" }, { value: "ALL", label: "All" },
];
const INVEST_RANGES: { value: TradesRange; label: string }[] = [
  { value: "1M", label: "1M" }, { value: "3M", label: "3M" }, { value: "1Y", label: "1Y" }, { value: "ALL", label: "All" },
];

/** An account's Trades section (the replay page's view): its positions in a period, sold ones included. Day
 *  accounts default to today and refresh every minute while the market is open; investing accounts to all. */
export default function AccountTrades({ accountId, kind }: { accountId: number; kind: "DAY" | "INVESTING" }) {
  const day = kind === "DAY";
  const [range, setRange] = useState<TradesRange>(day ? "TODAY" : "ALL");
  const q = useQuery({
    queryKey: ["account-positions", accountId, range], queryFn: () => getAccountPositions(accountId, range),
    placeholderData: keepPreviousData, refetchInterval: day && marketOpen(new Date()) ? 60_000 : false,
  });
  const rows = q.data?.positions ?? [];
  const empty = range === "TODAY" ? "No trades today yet." : "No trades in this period.";
  return (
    <section className="sec" aria-label="Trades">
      <SectionHead title="Trades" count={q.data ? rows.length : undefined}>
        <Range value={range} onChange={setRange} options={day ? DAY_RANGES : INVEST_RANGES} />
      </SectionHead>
      {q.isPending && <p className="muted small">Loading…</p>}
      {q.isError && <p className="error" role="alert">Could not load the trades: {q.error.message}</p>}
      {q.data && (
        <TradesView rows={rows} empty={empty}
          span={{ kind: q.data.kind ?? kind, start: q.data.start ?? "", end: q.data.end ?? "" }} />
      )}
    </section>
  );
}
