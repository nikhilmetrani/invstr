import { useEffect, useRef, useState } from "react";

/** Bits shared by the picks list and the order ticket: times, "behind" text, % and the price flash. */

/** "9:51" in Toronto time, from a UTC instant (with or without a trailing Z). */
export function scanTime(iso: string): string {
  const t = new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(t.getTime())) return iso;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto", hour: "numeric", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(t);
  const get = (k: string) => parts.find((p) => p.type === k)?.value ?? "";
  return `${Number(get("hour"))}:${get("minute")}`;
}

/** Whether `now` falls in a weekday market session (9:30-16:00 Toronto). */
export function marketHours(now: Date = new Date()): boolean {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto", weekday: "short", hour: "numeric", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const get = (k: string) => parts.find((p) => p.type === k)?.value ?? "";
  if (get("weekday") === "Sat" || get("weekday") === "Sun") return false;
  const mins = Number(get("hour")) * 60 + Number(get("minute"));
  return mins >= 9 * 60 + 30 && mins < 16 * 60;
}

/** How often a quote is looked up: every 15 s while the market is open; while closed, every
 * minute until the day's close (so a ticket left open across the 9:30 open picks it up); never
 * after the close or at the weekend. */
export function quotePollMs(marketOpen: boolean | undefined, now: Date = new Date()): number | false {
  if (marketOpen) return 15_000;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto", weekday: "short", hour: "numeric", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const get = (k: string) => parts.find((p) => p.type === k)?.value ?? "";
  if (get("weekday") === "Sat" || get("weekday") === "Sun") return false;
  return Number(get("hour")) * 60 + Number(get("minute")) < 16 * 60 ? 60_000 : false;
}

/** Whole minutes between a UTC instant and now, when that is 2 or more; else 0. */
export function behind(iso: string, now: Date = new Date()): number {
  const t = new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  const m = Math.floor((now.getTime() - t.getTime()) / 60_000);
  return m >= 2 ? m : 0;
}

/** "14:59" or "14:59 · about 15 min behind". */
export function asOf(iso: string, now: Date = new Date()): string {
  const b = behind(iso, now);
  return `${scanTime(iso)}${b ? ` · about ${b} min behind` : ""}`;
}

/** A signed percent with the true minus sign: 7.1234 -> "+7.12%" (digits default 2). */
export function signedPct(v: number, digits = 2): string {
  return `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(digits)}%`;
}

export const moveClass = (v: number | null | undefined) => (v == null ? "" : v < 0 ? "dn" : "up");

/** "flash-up" / "flash-dn" for a moment after `value` changes between renders (not on the
 * first one); a CSS animation that is off under prefers-reduced-motion. */
export function useFlash(value: string | null | undefined): string {
  const prev = useRef(value);
  const [cls, setCls] = useState("");
  useEffect(() => {
    const was = prev.current;
    prev.current = value;
    if (was == null || value == null || was === value) return;
    setCls(Number(value) >= Number(was) ? "flash-up" : "flash-dn");
    const t = setTimeout(() => setCls(""), 1700);
    return () => clearTimeout(t);
  }, [value]);
  return cls;
}
