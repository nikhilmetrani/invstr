import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { getReplayPositions, type ReplayRow } from "../../../api";
import { SectionHead } from "../../ui";
import { spanOf } from "./Timeline";
import TradesView from "./TradesView";

/** The trades of one replay (the shared TradesView) and, beside them, the "Settings used" tab. */
export default function ReplayTradesSection({ replay, settings, hasResult = true }: { replay: ReplayRow; settings: ReactNode; hasResult?: boolean }) {
  const ready = hasResult && replay.status !== "QUEUED" && replay.status !== "RUNNING";
  const q = useQuery({ queryKey: ["replays", "positions", replay.id], queryFn: () => getReplayPositions(replay.id), enabled: ready });
  if (!ready) {
    return <section aria-label="Settings used"><SectionHead title="Settings used" />{settings}</section>;
  }
  return (
    <section aria-label="Trades">
      <SectionHead title="Trades" />
      {q.isPending && <p className="muted small">Loading…</p>}
      {q.isError && <p className="error" role="alert">{q.error.message}</p>}
      {q.data && <TradesView rows={q.data} span={spanOf(replay)} extra={{ label: "Settings used", content: settings }} empty="No trades in this replay." />}
    </section>
  );
}
