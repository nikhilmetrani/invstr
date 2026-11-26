import { useEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { getStockBars, type Currency, type StockBars, type StockRange } from "../../api";
import CandleChart, { sessionShades, volumeText, type CandleBar } from "../CandleChart";
import LineChart from "../LineChart";
import { Range, Seg } from "../ui";

type Style = "line" | "candles";
const KEY = "invstr.stockChart";
const LABELS: Record<StockRange, string> = { "1D": "1D", "1W": "1W", "1M": "1M", "3M": "3M", "1Y": "1Y", "5Y": "5Y", ALL: "All" };
const ORDER = Object.keys(LABELS) as StockRange[];

function readSaved(): { style: Style; range: StockRange } {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return {
      style: v?.style === "candles" ? "candles" : "line",
      range: ORDER.includes(v?.range) ? v.range : "1Y",
    };
  } catch { return { style: "line", range: "1Y" }; }
}
function save(style: Style, range: StockRange) {
  try { localStorage.setItem(KEY, JSON.stringify({ style, range })); } catch { /* storage unavailable */ }
}

const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "America/Toronto", hour: "2-digit", minute: "2-digit", hour12: false });
const nearest = (list: StockRange[], want: StockRange) =>
  list.reduce((b, r) => (Math.abs(DAYS[r] - DAYS[want]) < Math.abs(DAYS[b] - DAYS[want]) ? r : b), list[0]);
const ms = (t: string) => Date.parse(t);

/** Stock price chart: Line or Candles, volume under the plot, the owner's trades as marks, ranges the data supports. */
const DAYS: Record<StockRange, number> = { "1D": 1, "1W": 7, "1M": 30, "3M": 90, "1Y": 365, "5Y": 1825, ALL: 10_000 };
const torontoDay = (d: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: "America/Toronto" }).format(d);

export const HISTORY_POLL_MS = 5_000;
export const HISTORY_WAIT_MS = 120_000;

export default function StockChart({ symbolId, currency, closeDate }: { symbolId: number; currency: Currency; closeDate?: string | null }) {
  const [saved] = useState(readSaved);
  const [style, setStyle] = useState<Style>(saved.style);
  const [wanted, setWanted] = useState<StockRange>(saved.range);
  // A stock with no stored bars yet is being fetched in the background: ask again every 5 s, for 2 minutes at most.
  const since = useRef(Date.now());
  const [gaveUp, setGaveUp] = useState(false);
  useEffect(() => {
    since.current = Date.now(); setGaveUp(false);
    const t = setTimeout(() => setGaveUp(true), HISTORY_WAIT_MS);
    return () => clearTimeout(t);
  }, [symbolId]);
  const qc = useQueryClient();
  const waited = useRef(false);
  const q = useQuery<StockBars>({
    queryKey: ["stock-bars", symbolId, wanted], queryFn: () => getStockBars(symbolId, wanted), placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data && query.state.data.bars.length === 0 && query.state.data.available.length === 0 && Date.now() - since.current < HISTORY_WAIT_MS ? HISTORY_POLL_MS : false),
  });
  const data = q.data;
  if (data && data.bars.length === 0 && data.available.length === 0) waited.current = true;
  const haveBars = (data?.bars.length ?? 0) > 0;
  // The stock's summary (key numbers, hints) was computed without history: refresh it once history arrives.
  useEffect(() => {
    if (haveBars && waited.current) { waited.current = false; void qc.invalidateQueries({ queryKey: ["stock", symbolId] }); }
  }, [haveBars, qc, symbolId]);
  const available = data?.available ?? [];
  // A listed range can turn out empty (1D without minute data): the server then drops it from `available`.
  const range: StockRange = data && available.length > 0 && !available.includes(wanted) ? nearest(available, wanted) : wanted;
  const fallback = range !== wanted;
  const fallbackQ = useQuery<StockBars>({
    queryKey: ["stock-bars", symbolId, range], queryFn: () => getStockBars(symbolId, range), enabled: fallback, placeholderData: keepPreviousData,
  });
  const shown = fallback ? fallbackQ.data : data;

  const intraday = range === "1D";
  const fmtX = intraday ? (t: number) => clock.format(new Date(t)) : undefined;
  const yFormat = (v: number, step?: number) => v.toFixed(step !== undefined && step < 0.1 ? 3 : step !== undefined && step < 1 ? 2 : Math.abs(v) >= 1000 ? 0 : 2);
  const bars = shown?.bars ?? [];
  const latestDay = closeDate ?? torontoDay(new Date());
  const candles: CandleBar[] = bars.map((b, i) => ({
    x: ms(b.t), open: Number(b.open), high: Number(b.high), low: Number(b.low), close: Number(b.close),
    volume: b.volume, session: b.session, today: !intraday && i === bars.length - 1 && b.t.slice(0, 10) === latestDay,
  }));
  const marks = (shown?.marks ?? []).map((m) => ({ x: ms(m.t), kind: m.kind, label: m.label }));
  const sign = candles.length > 1 && candles.at(-1)!.close < candles[0].close ? "var(--down)" : "var(--up)";
  const label = `${LABELS[range]} price in ${currency}`;

  const options = ORDER.map((r) => ({ value: r, label: LABELS[r], disabled: !available.includes(r) }));
  const choose = (r: StockRange) => { setWanted(r); save(style, r); };
  const chooseStyle = (s: Style) => { setStyle(s); save(s, wanted); };

  let body;
  if (q.isError) body = <p className="muted">Could not load the price history.</p>;
  else if (!shown || (fallback && fallbackQ.isPending)) body = <p className="muted">Loading the chart…</p>;
  else if (bars.length === 0) body = <p className="muted">{gaveUp ? "Price history isn't available yet." : "Getting price history…"}</p>;
  else if (style === "candles") body = <CandleChart bars={candles} yFormat={yFormat} label={label} height={300} xFormat={fmtX} marks={marks} />;
  else {
    const line = {
      id: "close", label: "Close", color: sign,
      points: candles.map((c) => ({
        x: c.x, y: c.close,
        note: `O ${yFormat(c.open)} H ${yFormat(c.high)} L ${yFormat(c.low)} · Vol ${volumeText(c.volume)} · adjusted`,
      })),
    };
    body = (
      <LineChart lines={[line]} xKind="date" yFormat={yFormat} label={label} height={300} legend={false} endDot area
        marks={marks} xFormat={fmtX} shades={sessionShades(candles)} volume={candles.map((c) => ({ x: c.x, v: c.volume, today: c.today }))} />
    );
  }

  return (
    <div className="stock-chart-box">
      <div className="stock-chart-bar">
        <Seg label="Chart style" value={style} onChange={chooseStyle} options={[{ value: "line", label: "Line" }, { value: "candles", label: "Candles" }]} />
        <Range<StockRange> value={range} onChange={choose} options={options} />
      </div>
      {body}
    </div>
  );
}
