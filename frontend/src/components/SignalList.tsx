import type { SignalRow } from "../api";
import Icon from "./Icon";
import { dayMonth } from "./ScanPicks";
import { qty } from "../format";
import { INDICATOR_LABELS } from "../strategyText";
import type { Indicator } from "../api";
import ResearchBadge, { CopyRequestLink } from "./ResearchBadge";
import type { ResearchApi } from "./useResearch";

const label = (l: string) => INDICATOR_LABELS[l.toLowerCase() as Indicator] ?? l;

function detail(s: SignalRow): string {
  const parts = [s.side === "BUY" ? "Buy" : "Sell"];
  if (s.indicator_value != null) parts.push(`${label(s.indicator_label)} ${s.indicator_value.toFixed(1)}`);
  if (s.side === "SELL") parts.push(`you hold ${qty(s.shares ?? s.suggested_shares ?? "0")}`);
  else if (!s.fundable && s.unfundable_reason) parts.push(s.unfundable_reason);
  else if (s.suggested_shares != null) parts.push(`${qty(s.suggested_shares)} sh suggested`);
  return parts.join(" · ");
}

export default function SignalList({ signals, selectedId, onOpen, onSkip, busy, research, runDate }: {
  signals: SignalRow[]; runDate?: string | null; selectedId: number | null; busy: boolean;
  research?: ResearchApi;
  onOpen: (s: SignalRow) => void; onSkip: (s: SignalRow) => void;
}) {
  if (signals.length === 0) {
    return <p className="muted small">{runDate
      ? `No signals from the ${dayMonth(runDate)} update. New ones appear after each daily price update.`
      : "No signals today. They appear after each daily price update."}</p>;
  }
  return (
    <div>
      {signals.map((s) => (
        <div key={s.id} className={s.id === selectedId ? "hrow sel" : "hrow"}>
          <button type="button" className="hrow-main" onClick={() => onOpen(s)}>
            <span><span className="t">{s.ticker}</span><span className="s">{detail(s)}</span></span>
            <span className={s.side === "BUY" ? "pill" : "pill o"}><Icon name={s.side === "BUY" ? "buy" : "sell"} />{s.side === "BUY" ? "Buy" : "Sell"}</span>
          </button>
          {research && (research.latest[s.symbol_id]
            ? <ResearchBadge note={research.latest[s.symbol_id]} onOpen={() => research.open(s.symbol_id, s.ticker)} />
            : <CopyRequestLink ticker={s.ticker} onCopy={() => research.copy(s.symbol_id)} />)}
          <button type="button" className="link small" aria-label={`Skip ${s.ticker}`} disabled={busy}
            onClick={() => onSkip(s)}><Icon name="skip" />Skip</button>
        </div>
      ))}
    </div>
  );
}
