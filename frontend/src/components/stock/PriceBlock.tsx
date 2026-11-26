import type { Currency, StockQuote } from "../../api";
import { priceIn } from "../../format";

const TZ = "America/Toronto";
const clock = (iso: string) => new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso));
const dayOf = (d: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(d);
const dayLabel = (iso: string) => new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric" }).format(new Date(`${iso}T00:00:00Z`));

function signed(n: number, ccy: Currency) {
  const body = priceIn(String(Math.abs(n)), ccy);
  return n < 0 ? `-${body}` : n > 0 ? `+${body}` : body;
}
const sign = (n: number) => (n < 0 ? "dn" : n > 0 ? "up" : undefined);
const arrow = (n: number) => (n < 0 ? "▼ " : n > 0 ? "▲ " : "");
const pctText = (p: number) => `${p > 0 ? "+" : p < 0 ? "-" : ""}${Math.abs(p).toFixed(2)}%`;

/** The big price and what it is: live in the session, the last close otherwise, with the pre-market or
 *  after-hours price on a second line (its change is from the close). `now` is for tests. */
export default function PriceBlock({ quote, currency, now = new Date() }: { quote: StockQuote; currency: Currency; now?: Date }) {
  if (quote.price === null) {
    return <div className="price-block"><div className="hero-value">—</div><div className="hero-sub"><span className="mute">No price yet</span></div></div>;
  }
  const live = quote.market_state === "REGULAR";
  const move = quote.prev_close !== null ? Number(quote.price) - Number(quote.prev_close) : null;
  const pct = quote.change_pct;
  const closeDay = quote.close_at;
  const when = live
    ? `Live · ${quote.price_at ? clock(quote.price_at) : ""}`.trim()
    : `At close · ${closeDay && closeDay !== dayOf(now) ? `${dayLabel(closeDay)}, ` : ""}16:00`;
  const ext = !live ? quote.extended : null;
  return (
    <div className="price-block">
      <div className="hero-value">{priceIn(quote.price, currency)}</div>
      <div className="hero-sub">
        {move !== null && pct !== null
          ? <span className={sign(move)}>{arrow(move)}{signed(Math.abs(move), currency).replace("+", "")}{" "}({pctText(pct)}){live ? " today" : ""}</span>
          : null}
        <span className="mute">{when}</span>
      </div>
      {ext && (
        <div className="hero-sub price-ext">
          <b className="num">{priceIn(ext.price, currency)}</b>
          <span className={sign(Number(ext.change))}>{signed(Number(ext.change), currency)} ({pctText(ext.change_pct)})</span>
          <span className="mute">{ext.kind === "POST" ? "After hours" : "Pre-market"} · {clock(ext.at)}</span>
        </div>
      )}
    </div>
  );
}
