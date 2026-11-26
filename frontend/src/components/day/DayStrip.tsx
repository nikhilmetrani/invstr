import type { DayLive } from "../../api";
import { money, price } from "../../format";
import { StatStrip, Stat } from "../ui";

const pctOf = (used: number | null, limit: number | null) => (used != null && limit ? (used / limit) * 100 : 0);

function Of({ children }: { children: string }) {
  return <span className="faint stat-of">/ {children}</span>;
}

export default function DayStrip({ d }: { d: DayLive }) {
  const { daily_loss: loss, trades, open } = d.limits;
  const lossUsed = loss.used == null ? null : Number(loss.used);
  const lossLimit = loss.limit == null ? null : Number(loss.limit);
  const cash = ["CAD", "USD"].filter((c) => d.cash[c] != null);
  return (
    <StatStrip>
      <Stat label="Daily loss limit"
        value={loss.used == null || loss.limit == null ? "n/a" : <>{price(loss.used)} <Of>{price(loss.limit)}</Of></>}
        meter={{ pct: pctOf(lossUsed, lossLimit) }} />
      <Stat label="Trades" value={<>{trades.used} <Of>{String(trades.limit)}</Of></>}
        meter={{ pct: pctOf(trades.used, trades.limit) }} />
      <Stat label="Open" value={<>{open.used} <Of>{String(open.limit)}</Of></>}
        meter={{ pct: pctOf(open.used, open.limit) }} />
      <Stat label="Cash" value={cash.length ? price(d.cash[cash[0]]) : "n/a"}
        sub={cash.length > 1 ? money(d.cash[cash[1]], cash[1] as "CAD" | "USD") : undefined} />
      <Stat label="Sell at close" value={d.sell_at_close ? "On" : "Off"} />
    </StatStrip>
  );
}
