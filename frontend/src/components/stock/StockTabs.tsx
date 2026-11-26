import type { StockSummary } from "../../api";
import { Tabs, Tag } from "../ui";

export type StockTab = "for-you" | "market" | "research" | "company";
const KEY = "invstr.stockTab";
const TABS: StockTab[] = ["for-you", "market", "research", "company"];

export function readStockTab(): StockTab {
  try {
    const v = localStorage.getItem(KEY);
    return TABS.includes(v as StockTab) ? (v as StockTab) : "for-you";
  } catch { return "for-you"; }
}
export function writeStockTab(v: StockTab): void {
  try { localStorage.setItem(KEY, v); } catch { /* storage unavailable */ }
}

const earnings = (d: number) => (d === 0 ? "earnings today" : `earnings in ${d} ${d === 1 ? "day" : "days"}`);

/** The four tabs, each label carrying its hint. */
export default function StockTabs({ hints, value, onChange, consensus }: {
  hints: StockSummary["hints"]; consensus?: string | null; value: StockTab; onChange: (v: StockTab) => void;
}) {
  const hint = (t: string) => <span className="faint">{t}</span>;
  const tabs: { value: StockTab; label: React.ReactNode }[] = [
    { value: "for-you", label: <>For you{" "}
      {hints.signal === "BUY" ? <Tag tone="up">Buy signal</Tag>
        : hints.signal === "SELL" ? <Tag tone="down">Sell signal</Tag>
        : hints.held ? <Tag>Held</Tag> : null}</> },
    { value: "market", label: <>Market{consensus && <> {hint(`· ${consensus.toLowerCase()}`)}</>}{typeof hints.news_24h === "number" && hints.news_24h > 0 && <> {hint(`· ${hints.news_24h} news`)}</>}</> },
    { value: "research", label: <>Research {hint(hints.stance ? `· ${hints.stance.toLowerCase()}` : "· none yet")}</> },
    { value: "company", label: <>Company{hints.earnings_in_days != null && hints.earnings_in_days >= 0 && hints.earnings_in_days <= 14
      && <> {hint(`· ${earnings(hints.earnings_in_days)}`)}</>}</> },
  ];
  return <Tabs label="Stock sections" value={value} tabs={tabs} onChange={onChange} idPrefix="stock-tab" />;
}
