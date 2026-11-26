import type { DayLive } from "../../api";
import { money } from "../../format";

function Meter({ label, used, limit, text }: { label: string; used: number | null; limit: number | null; text: string }) {
  const frac = used != null && limit ? Math.min(1, Math.max(0, used / limit)) : 0;
  return (
    <div className="dstat"><span>{label}</span><b>{text}</b>
      <div className="meter"><i style={{ width: `${Math.round(frac * 100)}%` }} /></div></div>
  );
}

export default function DayStrip({ d }: { d: DayLive }) {
  const { daily_loss: loss, trades, open } = d.limits;
  return (
    <div className="dstrip">
      <Meter label="Daily loss limit"
        used={loss.used == null ? null : Number(loss.used)} limit={loss.limit == null ? null : Number(loss.limit)}
        text={loss.used == null || loss.limit == null ? "n/a" : `${money(loss.used, "CAD")} / ${money(loss.limit, "CAD")}`} />
      <Meter label="Trades" used={trades.used} limit={trades.limit} text={`${trades.used} / ${trades.limit}`} />
      <Meter label="Open" used={open.used} limit={open.limit} text={`${open.used} / ${open.limit}`} />
      <div className="dstat"><span>Cash</span>
        <b>{["CAD", "USD"].filter((c) => d.cash[c] != null).map((c) => money(d.cash[c], c as "CAD" | "USD")).join(" · ")}</b></div>
      <div className="dstat"><span>Sell at close</span><b>{d.sell_at_close ? "On" : "Off"}</b></div>
    </div>
  );
}

