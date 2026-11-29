import { useState } from "react";
import { Button, Tag } from "./ui";
import type { ScanRow, StockSetting, Watchlist } from "../api";
import MultiPick from "./MultiPick";

/** The stock choice of an account or a replay (`broader` only for a replay). */
export type StocksValue = StockSetting & { broader?: boolean };
export type Market = "US" | "CA";
const MARKETS: { id: Market; label: string }[] = [{ id: "US", label: "US" }, { id: "CA", label: "Canada" }];
const PREVIEW = 5;

/** Watchlist stocks of the choice, de-duplicated by symbol id. */
export function watchlistStocks(value: StockSetting, lists: Watchlist[]) {
  const seen = new Map<number, string>();
  for (const w of lists) {
    if (!value.watchlists_all && !value.watchlist_ids.includes(w.id)) continue;
    for (const i of w.items) if (!seen.has(i.id)) seen.set(i.id, i.ticker);
  }
  return [...seen.values()];
}

/** The scan picks the setting would take from today's rows: the top `scan_top_n` by rank per market. */
export function pickedToday(value: StockSetting, rows: ScanRow[]): string[] {
  if (!value.scan_on) return [];
  return value.scan_markets.flatMap((m) =>
    rows.filter((r) => r.market === m).sort((a, b) => a.rank - b.rank).slice(0, value.scan_top_n).map((r) => r.ticker));
}

function Box({ on }: { on: boolean }) {
  return <span className={`box${on ? " on" : ""}`} aria-hidden="true">{on ? "✓" : ""}</span>;
}

/** "Stocks it can buy" (an account) or "Stocks to replay" (a replay): a Watchlists card, a Morning scan
 * card and, for a replay, a Broader list card, with a summary line of counts. `traded` (a day replay):
 * the markets its strategy trades; scan picks in other markets aren't counted. */
export default function StocksSetting({ value, onChange, lists, todayPicks, showBroader = false, kind, traded, hideHeading = false }: {
  value: StocksValue; onChange: (v: StocksValue) => void; lists: Watchlist[]; todayPicks?: string[];
  showBroader?: boolean; kind: "account" | "replay"; traded?: Market[]; /** The page's section card has its own title. */ hideHeading?: boolean;
}) {
  const [picksText, setPicksText] = useState<string | null>(null); // what is typed while it is not a valid count
  const known = new Set(lists.map((w) => w.id));
  const listsOn = value.watchlists_all ? lists.length > 0 : value.watchlist_ids.some((id) => known.has(id));
  const stocks = watchlistStocks(value, lists);
  const set = (patch: Partial<StocksValue>) => onChange({ ...value, ...patch });
  const toggleMarket = (m: Market) => {
    const has = value.scan_markets.includes(m);
    set({ scan_markets: MARKETS.map((x) => x.id).filter((x) => (x === m ? !has : value.scan_markets.includes(x))) });
  };
  const scanned = value.scan_markets.filter((m) => !traded || traded.includes(m));
  const scanOn = value.scan_on && scanned.length > 0;
  const scanPicks = scanOn ? value.scan_top_n * scanned.length : 0;
  const subject = kind === "account" ? "This account" : "The replay";
  const empty = !listsOn && !scanOn && !value.broader;
  return (
    <section className="stocks" aria-label={kind === "account" ? "Stocks it can buy" : "Stocks to replay"}>
      {!hideHeading && <h4>{kind === "account" ? "Stocks it can buy" : "Stocks to replay"}</h4>}
      {!hideHeading && <p className="muted small">{kind === "account"
        ? "Its strategies look for buys only in these stocks. Holdings are always sold by the rules, whatever is ticked here."
        : "Starts from the account in “Settings from”, or from all watchlists."}</p>}
      <div className="stocks-cards">
        <div className={`scard${listsOn ? " on" : ""}`}>
          <div className="t">
            <button type="button" role="checkbox" aria-checked={listsOn} aria-label="Use watchlists" className="box-btn"
              onClick={() => set(listsOn ? { watchlists_all: false, watchlist_ids: [] } : { watchlists_all: true, watchlist_ids: [] })}>
              <Box on={listsOn} /></button>
            Watchlists<span className="count">{stocks.length} stocks</span>
          </div>
          <p className="what">The stocks on the watchlists you tick.</p>
          <MultiPick label="Watchlists" noun="watchlists" placeholder="No watchlists"
            items={lists.map((w) => ({ id: w.id, label: w.name, count: w.items.length }))}
            selected={value.watchlist_ids.filter((id) => known.has(id))}
            all={{ on: value.watchlists_all, label: "All watchlists", count: new Set(lists.flatMap((w) => w.items.map((i) => i.id))).size,
              detail: "Includes lists you make later", onChange: (on) => set({ watchlists_all: on, watchlist_ids: [] }) }}
            onToggle={(id, on) => {
              const now = value.watchlists_all ? lists.map((w) => w.id) : value.watchlist_ids.filter((x) => known.has(x));
              set({ watchlists_all: false, watchlist_ids: on ? [...now, id] : now.filter((x) => x !== id) });
            }}
            onClear={() => set({ watchlists_all: false, watchlist_ids: [] })} />
          {stocks.length > 0 && (
            <div className="chips" aria-label="Some of these stocks">
              {stocks.slice(0, PREVIEW).map((t, i) => <Tag key={`${t}${i}`}>{t}</Tag>)}
              {stocks.length > PREVIEW && <span className="muted small">+{stocks.length - PREVIEW} more</span>}
            </div>
          )}
        </div>
        <div className={`scard${value.scan_on ? " on" : ""}`}>
          <div className="t">
            <button type="button" role="checkbox" aria-checked={value.scan_on} aria-label="Use the morning scan" className="box-btn"
              onClick={() => set({ scan_on: !value.scan_on })}><Box on={value.scan_on} /></button>
            Morning scan{value.scan_on && <span className="count">up to {value.scan_top_n} a day</span>}
          </div>
          <p className="what">Adds each market day{"’"}s stocks in play: the top movers ranked by relative volume after the open.</p>
          {value.scan_on && (
            <>
              <div className="fld" role="group" aria-label="Scan markets">Markets
                <span className="mkt-btns">
                  {MARKETS.map((m) => (
                    <Button key={m.id} size="sm" aria-pressed={value.scan_markets.includes(m.id)} onClick={() => toggleMarket(m.id)}>{m.label}</Button>
                  ))}
                </span>
              </div>
              <label className="fld">Picks a day per market
                <input type="number" min="1" max="50" step="1" className="num" value={picksText ?? value.scan_top_n}
                  onChange={(e) => {
                    const n = Number(e.target.value);
                    const valid = /^\d+$/.test(e.target.value) && n >= 1 && n <= 50;
                    setPicksText(valid ? null : e.target.value);
                    if (valid) set({ scan_top_n: n });
                  }}
                  onBlur={() => setPicksText(null)} />
              </label>
              {todayPicks && todayPicks.length > 0 && (
                <p className="muted small" data-testid="today-picks">Today: {todayPicks.slice(0, 8).join(", ")}{todayPicks.length > 8 ? "…" : ""}</p>
              )}
            </>
          )}
        </div>
        {showBroader && (
          <div className={`scard${value.broader ? " on" : ""}`}>
            <div className="t">
              <button type="button" role="checkbox" aria-checked={!!value.broader} aria-label="Use the broader list" className="box-btn"
                onClick={() => set({ broader: !value.broader })}><Box on={!!value.broader} /></button>
              Broader list<span className="count">about 580</span>
            </div>
            <p className="what">Every S&amp;P 500 and TSX 60 company, plus your watchlists. Slower.</p>
          </div>
        )}
      </div>
      {empty
        ? <p className="note" role="status">{subject} has no stocks to buy.</p>
        : (
          <p className="stocks-sum" data-testid="stocks-summary">
            {subject} can buy from {value.broader ? "about 580 stocks" : `${stocks.length} watchlist stocks`}{scanOn ? ` + up to ${scanPicks} scan picks a day` : ""}
          </p>
        )}
    </section>
  );
}
