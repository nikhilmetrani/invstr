import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getStockOutside, type OutsidePartName } from "../../api";

export const POLL_MS = 2_000;
export const GIVE_UP_MS = 30_000;

export interface Analysts {
  count: number; mean: number | null; consensus: string | null;
  buckets: { strong_buy: number; buy: number; hold: number; sell: number; strong_sell: number };
  target: { low: number | null; mean: number | null; high: number | null } | null;
  changes: { firm: string; action: string; from_grade: string | null; to_grade: string | null; date: string | null }[];
}
export interface NewsItem { title: string; publisher: string | null; url: string; published_at: string }
export interface Related { slug?: string; ticker: string; currency: string; exchange: string; name: string; price: number | null; change_pct: number | null; spark: number[] }
export interface Company {
  sector: string | null; industry: string | null; market_cap: number | null; pe: number | null;
  dividend_yield: number | null; next_earnings: string | null; employees: number | null;
  website: string | null; description: string | null;
}
export interface Outside<T> { status: "loading" | "ok" | "unavailable"; data?: T; fetchedAt?: string }

/** One outside (Yahoo) part: polled every 2 s while loading, and "unavailable" after 30 s of waiting. */
export function useOutside<T>(symbolId: number, part: OutsidePartName): Outside<T> {
  const gaveUpRef = useRef(false);
  const q = useQuery({
    queryKey: ["stock-outside", symbolId, part],
    queryFn: () => getStockOutside<T>(symbolId, part),
    refetchInterval: (query) => (query.state.data?.status === "loading" && !gaveUpRef.current ? POLL_MS : false),
    retry: false,
  });
  const loading = q.isPending || q.data?.status === "loading";
  const [gaveUp, setGaveUp] = useState(false);
  gaveUpRef.current = gaveUp;
  useEffect(() => {
    if (!loading) return;
    const t = setTimeout(() => setGaveUp(true), GIVE_UP_MS);
    return () => clearTimeout(t);
  }, [loading, symbolId, part]);
  useEffect(() => { setGaveUp(false); }, [symbolId, part]);
  if (q.isError) return { status: "unavailable" };
  if (q.data?.status === "ok") return { status: "ok", data: q.data.data, fetchedAt: q.data.fetched_at };
  if (q.data?.status === "unavailable") return { status: "unavailable" };
  return { status: gaveUp ? "unavailable" : "loading" };
}
