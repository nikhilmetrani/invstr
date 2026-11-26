import type { Currency, StockKeyNumbers } from "../../api";
import { priceIn } from "../../format";
import { Stat, StatStrip } from "../ui";

const DASH = "—";
const p = (v: string | null, c: Currency) => (v === null ? DASH : priceIn(v, c));
const fx = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = new Intl.NumberFormat("en-US");

function trend(k: StockKeyNumbers): { value: string; sub: string } {
  const side = (above: boolean | null, n: number) => (above === null ? null : `${above ? "above" : "below"} SMA ${n}`);
  const parts = [side(k.above_sma50, 50), side(k.above_sma200, 200)].filter((x): x is string => x !== null);
  const sub = [k.rsi14 !== null ? `RSI 14 ${k.rsi14}` : null, k.volatility20 !== null ? `volatility ${k.volatility20}%` : null]
    .filter((x): x is string => x !== null).join(" · ");
  const value = parts.length ? parts.join(", ").replace(/^./, (c) => c.toUpperCase()) : DASH;
  return { value, sub: sub || DASH };
}

/** Open, day range, 52-week range with a meter at the price, volume against its 20-day average, trend.
 *  Anything without enough history reads "—". */
export default function KeyNumbers({ k, currency }: { k: StockKeyNumbers; currency: Currency }) {
  const t = trend(k);
  const range = (lo: string | null, hi: string | null) => (lo === null || hi === null ? DASH : `${fx.format(Number(lo))} – ${fx.format(Number(hi))}`);
  return (
    <StatStrip>
      <Stat label="Open" value={p(k.open, currency)} sub={k.prev_close !== null ? `Prev close ${priceIn(k.prev_close, currency)}` : DASH} />
      <Stat label="Day range" value={range(k.day_low, k.day_high)} />
      <Stat label="52-week range" value={range(k.low_52w, k.high_52w)}
        meter={k.pos_52w !== null ? { pct: k.pos_52w * 100, warnAt: 101 } : undefined} />
      <Stat label="Volume" value={k.volume === null ? DASH : num.format(k.volume)}
        sub={k.volume_ratio !== null ? `${k.volume_ratio}× the 20-day average` : DASH} />
      <Stat label="Trend" value={t.value} sub={t.sub} />
    </StatStrip>
  );
}
