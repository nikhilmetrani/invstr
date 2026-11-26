import type { ReplayRow } from "../../api";
import { pctPoints } from "../../format";
import { Button, Row } from "../ui";
import { BUSY, periodLine, timing } from "./replayText";

/** Newest first, with a running or queued replay on top. */
export function sortRows(rows: ReplayRow[]): ReplayRow[] {
  const busy = (r: ReplayRow) => (BUSY.has(r.status) ? 1 : 0);
  return [...rows].sort((a, b) => busy(b) - busy(a) || b.id - a.id);
}

/** `pending` (0 to 1) shades that share of the width on the right: the part of a running replay not yet replayed. */
function Spark({ points, color, pending = 0 }: { points: string[]; color: string; pending?: number }) {
  if (points.length < 2) return <span className="rp-spark" aria-hidden="true" />;
  const v = points.map(Number);
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((y, i) => `${((i / (v.length - 1)) * 56 * (1 - pending)).toFixed(1)},${(20 - ((y - lo) / span) * 18).toFixed(1)}`).join(" ");
  return (
    <svg className="rp-spark" width="56" height="22" aria-hidden="true">
      {pending > 0 && <rect data-pending x={(56 * (1 - pending)).toFixed(1)} y="0" width={(56 * pending).toFixed(1)} height="22" fill="var(--sunken)" />}
      <polyline fill="none" stroke={color} strokeWidth="1.6" points={pts} />
    </svg>
  );
}

interface Props {
  rows: ReplayRow[]; openId: number | null; ticked: number[];
  onOpen(id: number): void; onTick(id: number): void; onStop(id: number): void; stopping: boolean;
}

export default function ReplayList({ rows, openId, ticked, onOpen, onTick, onStop, stopping }: Props) {
  return (
    <ul className="plain rp-rows" aria-label="Replays">
      {sortRows(rows).map((r) => {
        const busy = BUSY.has(r.status);
        const at = ticked.indexOf(r.id);
        const color = at >= 0 ? `var(--series-${(at % 6) + 1})` : "var(--ink-3)";
        const ret = r.return_pct;
        const bh = r.kind === "INVESTING" ? r.buy_and_hold?.return_pct : null;
        const name = r.strategy ?? "Deleted strategy";
        const replaying = r.status === "RUNNING" && r.phase === "REPLAYING";
        const left = replaying && r.step_total ? Math.max(0, 1 - (r.step_done ?? 0) / r.step_total) : 0;
        const retNum = ret != null ? <span className={Number(ret) < 0 ? "dn" : "up"}>{pctPoints(ret)}</span> : undefined;
        const title = (
          <>
            <button type="button" className="rp-open" aria-current={openId === r.id ? "true" : undefined}>{name}</button>
            {r.kind === "DAY" && <span className="small muted">Day</span>}
          </>
        );
        const statusText = replaying ? (r.stop_requested ? "Stopping…" : `Replaying · day ${r.step_done ?? 0} of ${r.step_total ?? 0}`)
          : r.status === "QUEUED" ? "Waiting" : `${r.stop_requested ? "Stopping…" : r.message} · ${r.progress}%`;
        const lines: React.ReactNode[] = busy ? [
          <span key="s" className="warn" role="status">{replaying && <><span className="live-dot" aria-hidden="true" />{" "}</>}{statusText}</span>,
          <span key="t">{timing(r, Date.now())}</span>,
          ...(!replaying ? [<progress key="p" max={100} value={r.progress} aria-label={`Progress of ${name}`} />] : []),
        ] : [<span key="p" className={r.status === "FAILED" ? "dn" : undefined}>{periodLine(r)}</span>];
        return (
          <li key={r.id} onClick={() => onOpen(r.id)}>
            <Row compact selected={openId === r.id && ticked.length === 0} title={title} lines={lines}
              lead={<input type="checkbox" checked={at >= 0} disabled={busy} aria-label={`Select ${name} to compare`}
                onClick={(e) => e.stopPropagation()} onChange={() => onTick(r.id)} />}
              mid={busy ? (replaying ? <Spark points={r.spark} color="var(--series-1)" pending={left} /> : undefined) : <Spark points={r.spark} color={color} />}
              num={busy && !replaying ? undefined : retNum}
              sub={!busy && bh != null ? <>B&amp;H {pctPoints(bh)}</> : undefined}
              actions={busy ? (
                <Button kind="quiet" size="sm" disabled={stopping || r.stop_requested}
                  onClick={(e) => { e.stopPropagation(); onStop(r.id); }}>
                  {stopping || r.stop_requested ? "Stopping…" : "Stop"}
                </Button>
              ) : undefined} />
          </li>
        );
      })}
    </ul>
  );
}
