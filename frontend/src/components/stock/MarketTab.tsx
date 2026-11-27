import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { upsertSymbol, type Currency } from "../../api";
import { day, plural, priceIn } from "../../format";
import Spark from "../Spark";
import { safeUrl } from "../ResearchNote";
import { stockPath } from "../../stockPath";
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
  const known = price > 0;
  const fromNow = (mean: number) => known ? ` · ${mean / price - 1 >= 0 ? "+" : ""}${Math.round((mean / price - 1) * 100)}% from now` : "";
  const hasRange = t && t.low != null && t.high != null && t.mean != null;
  let range: React.ReactNode = null;
  if (t && hasRange) {
    const lo = known ? Math.min(t.low!, price) : t.low!, hi = known ? Math.max(t.high!, price) : t.high!;
    const at = (v: number) => `${hi === lo ? 50 : ((v - lo) / (hi - lo)) * 100}%`;
    range = (
      <div className="target">
        <div className="target-bar">
          <span className="target-span" style={{ left: at(t.low!), width: `calc(${at(t.high!)} - ${at(t.low!)})` }} />
          <span className="target-mark mean" style={{ left: at(t.mean!) }} title="Mean target" />
          {known && <span className="target-mark now" style={{ left: at(price) }} title="Now" />}
        </div>
        <p className="small muted">
          Target {fmt(t.low!)} – {fmt(t.high!)} · mean {fmt(t.mean!)}{fromNow(t.mean!)}
        </p>
      </div>
    );
  } else if (t?.mean != null) {
    range = <p className="small muted">Mean target {fmt(t.mean)}{fromNow(t.mean)}</p>;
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
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const mins = Math.max(0, Math.round((now.getTime() - then) / 60000));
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
          {safeUrl(n.url) ? <a href={safeUrl(n.url)} target="_blank" rel="noopener noreferrer">{n.title}</a> : <span>{n.title}</span>}
          <span className="small faint"> {[n.publisher, relTime(n.published_at)].filter(Boolean).join(" · ")}</span>
        </li>
      ))}
    </ul>
  );
}

function RelatedBlock({ symbolId }: { symbolId: number }) {
  const o = useOutside<Related[]>(symbolId, "related");
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  if (o.status === "loading") return <Skeleton lines={2} />;
  const items = (o.data ?? []).slice(0, 5);
  if (items.length === 0) return null;
  const open = async (r: Related) => {
    if (busy) return;
    setBusy(r.ticker); setFailed(null);
    try {
      const s = await upsertSymbol({ ticker: r.ticker, currency: r.currency as Currency, exchange: r.exchange, con_id: null });
      nav(stockPath(s));
    } catch { setFailed(r.ticker); } finally { setBusy(null); }
  };
  return (
    <>
      <SectionHead title="Related companies" />
      {failed && <p className="error small" role="alert">Could not open {failed}</p>}
      <div className="related-cards">
        {items.map((r) => (
          <button key={`${r.ticker}-${r.exchange}`} type="button" className="related-card" disabled={busy !== null} aria-busy={busy === r.ticker || undefined} onClick={() => void open(r)}>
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
  const fmt = (n: number) => priceIn(n.toFixed(2), currency);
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
