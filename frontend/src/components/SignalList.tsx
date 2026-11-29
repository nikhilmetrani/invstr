import type { Indicator, OrderSide, SignalRow } from "../api";
import { dayMonth } from "./ScanPicks";
import { price, qty } from "../format";
import { INDICATOR_LABELS } from "../strategyText";
import ResearchBadge from "./ResearchBadge";
import type { ResearchApi } from "./useResearch";
import { Button, Empty, OverflowMenu, Row, SectionHead, Tag, type MenuItem } from "./ui";
import TickerLink from "./TickerLink";

const label = (l: string) => INDICATOR_LABELS[l.toLowerCase() as Indicator] ?? l;
const money = (v: string, currency: string) => `${currency === "USD" ? "US" : ""}${price(v)}`;
const ACTION: Record<OrderSide, { label: string; icon: "buy" | "sell"; primary: boolean }> = {
  BUY: { label: "Buy", icon: "buy", primary: true }, SHORT: { label: "Short", icon: "sell", primary: true },
  SELL: { label: "Sell", icon: "sell", primary: false }, COVER: { label: "Cover", icon: "buy", primary: false },
};
/** An exit: the signal closes a position the account holds. */
const exit = (s: SignalRow) => s.side === "SELL" || s.side === "COVER";

function meta(s: SignalRow): string[] {
  const out: string[] = [];
  if (s.strategy_name) out.push(s.strategy_name);
  if (s.indicator_value != null) out.push(`${label(s.indicator_label)} ${s.indicator_value.toFixed(1)}`);
  const held = qty(s.shares ?? s.suggested_shares ?? "0");
  if (s.side === "SELL") out.push(`you hold ${held} sh`);
  else if (s.side === "COVER") out.push(`you're short ${held} sh`);
  else if (!s.fundable && s.unfundable_reason) out.push(s.unfundable_reason);
  else if (s.suggested_shares != null) out.push(`${qty(s.suggested_shares)} sh suggested`);
  return out;
}

export default function SignalList({ signals, selectedId, onOpen, onSkip, busy, research, runDate, heading }: {
  signals: SignalRow[]; runDate?: string | null; selectedId: number | null; busy: boolean;
  research?: ResearchApi;
  /** Shown beside the title instead of the count, e.g. "5 · Wed 25 Nov". */
  heading?: string;
  onOpen: (s: SignalRow) => void; onSkip: (s: SignalRow) => void;
}) {
  return (
    <div className="sec">
      <SectionHead title="Signals" count={heading ?? signals.length} />
      {signals.length === 0 ? (
        <Empty title="No signals">{runDate
          ? `No signals from the ${dayMonth(runDate)} update. New ones appear after each daily price update.`
          : "No signals today. They appear after each daily price update."}</Empty>
      ) : signals.map((s) => {
        const room = exit(s) || s.fundable;
        const act = ACTION[s.side];
        const note = research?.latest[s.symbol_id];
        const items: MenuItem[] = [{ label: "Skip today", icon: "skip", disabled: busy, onSelect: () => onSkip(s) }];
        if (research && !note) items.push({ label: "Copy research request", icon: "copy", onSelect: () => research.copy(s.symbol_id) });
        return (
          <Row key={s.id} selected={s.id === selectedId}
            title={<>
              <span className={room ? undefined : "faint"}><TickerLink symbolId={s.symbol_id} ticker={s.ticker} currency={s.currency} /></span>
              {!room && <Tag tone="warn">No room</Tag>}
              {note && <ResearchBadge note={note} onOpen={() => research.open(s.symbol_id, s.ticker)} />}
            </>}
            meta={meta(s).map((m) => <span key={m}>{m}</span>)}
            num={s.close != null ? <span className={room ? undefined : "mute"}>{money(s.close, s.currency)}</span> : undefined}
            sub={s.close != null ? <span className="faint">last close</span> : undefined}
            actions={<>
              {room
                ? <Button kind={act.primary ? "primary" : "secondary"} size="sm" icon={act.icon}
                    aria-label={`${act.label} ${s.ticker}`} onClick={() => onOpen(s)}>
                    {act.label}</Button>
                : <Button size="sm" aria-label={`View ${s.ticker}`} onClick={() => onOpen(s)}>View</Button>}
              <OverflowMenu label={`More for ${s.ticker}`} items={items} />
            </>} />
        );
      })}
    </div>
  );
}
