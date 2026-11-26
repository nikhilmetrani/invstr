import { useNavigate } from "react-router-dom";
import { upsertSymbol, type Currency } from "../../api";
import { day, plural } from "../../format";
import Spark from "../Spark";
import { Empty, SectionHead, Skeleton, Tag } from "../ui";
import { useOutside, type Analysts, type NewsItem, type Related } from "./useOutside";

const BUCKETS = [
  ["strong_buy", "strong buy", "var(--up)"], ["buy", "buy", "var(--series-4)"], ["hold", "hold", "var(--ink-3)"],
  ["sell", "sell", "var(--warn)"], ["strong_sell", "strong sell", "var(--down)"],
] as const;
const ACTION: Record<string, { text: string; tone: "up" | "down" | "neutral" }> = {
  up: { text: "Upgrade", tone: "up" }, down: { text: "Downgrade", tone: "down" },
  main: { text: "Maintains", tone: "neutral" }, init: { text: "Initiates", tone: "neutral" }, reit: { text: "Reiterates", tone: "neutral" },
};

/** Ratings count, price target range with the price now, and the latest rating changes. */
function AnalystsBlock({ symbolId, price, fmt }: { symbolId: number; price: number; fmt: (n: number) => string }) {
  const o = useOutside<Analysts>(symbolId, "analysts");
  if (o.status === "loading") return <Skeleton lines={4} />;
  const a = o.data;
  if (!a || a.count === 0) return <Empty title="No analyst coverage on Yahoo." />;
  const label = `Ratings: ${BUCKETS.map(([k, n]) => `${a.buckets[k]} ${n}`).join(", ")}`;
  const t = a.target;
  const hasRange = t && t.low != null && t.high != null && t.mean != null;
  let range: React.ReactNode = null;
  if (t && hasRange) {
    const lo = Math.min(t.low!, price), hi = Math.max(t.high!, price);
    const at = (v: number) => `${hi === lo ? 50 : ((v - lo) / (hi - lo)) * 100}%`;
    const upside = price > 0 ? Math.round((t.mean! / price - 1) * 100) : 0;
    range = (
      <div className="target">
        <div className="target-bar">
          <span className="target-span" style={{ left: at(t.low!), width: `calc(${at(t.high!)} - ${at(t.low!)})` }} />
          <span className="target-mark mean" style={{ left: at(t.mean!) }} title="Mean target" />
          <span className="target-mark now" style={{ left: at(price) }} title="Now" />
        </div>
        <p className="small muted">
          Target {fmt(t.low!)} – {fmt(t.high!)}, mean {fmt(t.mean!)} ({upside >= 0 ? "+" : ""}{upside}% from now)
        </p>
      </div>
    );
  } else if (t?.mean != null) {
    const upside = price > 0 ? Math.round((t.mean / price - 1) * 100) : 0;
    range = <p className="small muted">Mean target {fmt(t.mean)} ({upside >= 0 ? "+" : ""}{upside}% from now)</p>;
  }
  return (
    <div className="analysts">
      {a.consensus && <p><b>{a.consensus}</b></p>}
      <div className="rating-bar" role="img" aria-label={label}>
        {BUCKETS.map(([k, , color]) => a.buckets[k] > 0 && <span key={k} style={{ flex: a.buckets[k], background: color }} />)}
      </div>
      {range}
      {a.changes.length > 0 && (
        <ul className="rating-changes">
          {a.changes.slice(0, 3).map((c, i) => {
            const act = ACTION[c.action] ?? ACTION.main;
            return (
              <li key={i}>
                <Tag tone={act.tone}>{act.text}</Tag> {c.firm}
                {(c.from_grade || c.to_grade) && <span className="muted"> {c.from_grade ? `${c.from_grade} → ` : ""}{c.to_grade}</span>}
                {c.date && <span className="faint"> · {day(c.date)}</span>}
              </li>
            );
          })}
        </ul>
      )}
      <p className="small faint">{plural(a.count, "analyst")} · Yahoo · {o.fetchedAt ? day(o.fetchedAt.slice(0, 10)) : ""}</p>
    </div>
  );
}

/** "5 min ago", "3 h ago", "2 d ago". */
export function relTime(iso: string, now = new Date()): string {
  const mins = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 24 * 60) return `${Math.round(mins / 60)} h ago`;
  return `${Math.round(mins / 1440)} d ago`;
}

function NewsBlock({ symbolId }: { symbolId: number }) {
  const o = useOutside<NewsItem[]>(symbolId, "news");
  if (o.status === "loading") return <Skeleton lines={4} />;
  const items = (o.data ?? []).slice(0, 8);
  if (items.length === 0) return <Empty title="No recent headlines." />;
  return (
    <ul className="news-list">
      {items.map((n, i) => (
        <li key={i}>
          <a href={n.url} target="_blank" rel="noopener noreferrer">{n.title}</a>
          <span className="small faint"> {n.publisher ? `${n.publisher} · ` : ""}{relTime(n.published_at)}</span>
        </li>
      ))}
    </ul>
  );
}

function RelatedBlock({ symbolId }: { symbolId: number }) {
  const o = useOutside<Related[]>(symbolId, "related");
  const nav = useNavigate();
  if (o.status === "loading") return <Skeleton lines={2} />;
  const items = (o.data ?? []).slice(0, 5);
  if (items.length === 0) return null;
  const open = async (r: Related) => {
    try {
      const s = await upsertSymbol({ ticker: r.ticker, currency: r.currency as Currency, exchange: r.exchange, con_id: null });
      nav(`/stocks/${s.id}`);
    } catch { /* the card stays; nothing to open */ }
  };
  return (
    <>
      <SectionHead title="Related companies" />
      <div className="related-cards">
        {items.map((r) => (
          <button key={`${r.ticker}-${r.exchange}`} type="button" className="related-card" onClick={() => void open(r)}>
            <b>{r.ticker}</b>
            {r.name && <span className="small muted">{r.name}</span>}
            <span className="num">{r.price != null ? r.price.toFixed(2) : "—"}</span>
            {r.change_pct != null && <span className={`num small ${r.change_pct >= 0 ? "up" : "dn"}`}>{r.change_pct >= 0 ? "+" : ""}{r.change_pct.toFixed(2)}%</span>}
            <Spark values={r.spark.map(String)} />
          </button>
        ))}
      </div>
    </>
  );
}

/** Analysts, news and related companies, each hiding or emptying on its own. */
export default function MarketTab({ symbolId, price, currency }: { symbolId: number; price: string; currency: Currency }) {
  const p = Number(price);
  const fmt = (n: number) => `${n.toFixed(2)} ${currency}`;
  return (
    <div className="stock-market">
      <SectionHead title="Analysts" />
      <AnalystsBlock symbolId={symbolId} price={p} fmt={fmt} />
      <SectionHead title="News" />
      <NewsBlock symbolId={symbolId} />
      <RelatedBlock symbolId={symbolId} />
    </div>
  );
}
