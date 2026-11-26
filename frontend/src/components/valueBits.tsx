import type { HistoryRange } from "../api";
import { price } from "../format";

/** The chart ranges every value chart offers. */
export const RANGES: { value: HistoryRange; label: string }[] = [
  { value: "1W", label: "1W" }, { value: "1M", label: "1M" }, { value: "3M", label: "3M" },
  { value: "1Y", label: "1Y" }, { value: "ALL", label: "All" },
];

/** A gain or loss as an arrow and the amount: "▲ $12.00" (zero counts as up). */
export function Change({ cad, suffix }: { cad: string; suffix?: string }) {
  const n = Number(cad);
  return <span className={n < 0 ? "dn" : "up"}>{n < 0 ? "▼" : "▲"} {price(String(Math.abs(n)))}{suffix}</span>;
}
