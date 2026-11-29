import type { AccountKind, AccountSettings } from "../../api";
import { cadWhole } from "../../format";
import type { DayLimits } from "../DayLimitsFields";

export type Form = Omit<AccountSettings, "strategy_ids"> & { strategy_ids: number[] };
export type SectionId = "general" | "stocks" | "strategies" | "sizing" | "limits" | "fees" | "shorting" | "cash" | "delete";

export const SECTION_TITLES: Record<SectionId, string> = {
  general: "General", stocks: "Stocks it can buy", strategies: "Strategies", sizing: "Sizing", limits: "Day limits",
  fees: "Fees", shorting: "Shorting", cash: "Cash", delete: "Delete account",
};

export function sectionsFor(kind: AccountKind): SectionId[] {
  return ["general", "stocks", "strategies", kind === "DAY" ? "limits" : "sizing", "fees", "shorting", "cash", "delete"];
}

export type FieldErrors = Partial<Record<keyof Form, string>>;

/** Every broken field with its message (the rules and wording of the old drawer's validate). */
export function fieldErrors(f: Form): FieldErrors {
  const e: FieldErrors = {};
  if (!f.name.trim()) e.name = "Name is required";
  for (const [k, label, v] of [
    ["risk_pct", "Risk %", f.risk_pct], ["concentration_pct", "Concentration %", f.concentration_pct], ["stop_pct", "Stop %", f.stop_pct],
  ] as const)
    if (!(Number(v) > 0 && Number(v) <= 100)) e[k] = `${label} must be between 0 and 100`;
  if (!(Number(f.commission_per_trade) >= 0) || f.commission_per_trade === "") e.commission_per_trade = "Commission must be 0 or more";
  const fee = Number(f.fx_fee_value);
  if (f.fx_fee_value === "" || !(fee >= 0)) e.fx_fee_value = "FX fee must be 0 or more";
  else if (f.fx_fee_kind === "PCT" && fee > 100) e.fx_fee_value = "FX fee percent must be between 0 and 100";
  if (f.short_enabled) {
    if (f.short_margin_pct === "" || !(Number(f.short_margin_pct) >= 0)) e.short_margin_pct = "Extra margin must be 0 or more";
    if (f.borrow_fee_pct === "" || !(Number(f.borrow_fee_pct) >= 0)) e.borrow_fee_pct = "Borrow fee must be 0 or more";
    if (!(Number(f.short_stop_pct) > 0 && Number(f.short_stop_pct) <= 100)) e.short_stop_pct = "Short stop % must be between 0 and 100";
    if (f.max_short_pct !== null && !(Number(f.max_short_pct) > 0 && Number(f.max_short_pct) <= 100))
      e.max_short_pct = "Max in shorts must be between 0 and 100 (empty for no cap)";
  }
  if (f.scan_on && f.scan_markets.length === 0) e.scan_markets = "Pick at least one market for the morning scan";
  if (!(Number.isInteger(f.scan_top_n) && f.scan_top_n >= 1 && f.scan_top_n <= 50)) e.scan_top_n = "Scan picks a day must be from 1 to 50";
  return e;
}

export const FIELD_SECTION: Record<keyof Form, SectionId> = {
  name: "general", platform: "general",
  watchlists_all: "stocks", watchlist_ids: "stocks", scan_on: "stocks", scan_markets: "stocks", scan_top_n: "stocks",
  strategy_ids: "strategies", auto_trade: "strategies",
  risk_pct: "sizing", concentration_pct: "sizing", stop_pct: "sizing",
  commission_per_trade: "fees", fx_fee_kind: "fees", fx_fee_value: "fees",
  short_enabled: "shorting", short_margin_pct: "shorting", borrow_fee_pct: "shorting", short_stop_pct: "shorting", max_short_pct: "shorting",
};

/** The first section (in page order) holding an error. */
export function firstErrorSection(e: FieldErrors, kind: AccountKind): SectionId | null {
  const bad = new Set((Object.keys(e) as (keyof Form)[]).map((k) => FIELD_SECTION[k]));
  return sectionsFor(kind).find((s) => bad.has(s)) ?? null;
}

const sameSet = (a: readonly (number | string)[], b: readonly (number | string)[]) => {
  const x = new Set(a), y = new Set(b);
  return x.size === y.size && [...x].every((v) => y.has(v));
};

/** Sections whose values differ from the loaded ones, in page order. */
export function changedSections(base: Form, f: Form, baseLimits: DayLimits | null, limits: DayLimits | null): SectionId[] {
  const diff = (keys: (keyof Form)[]) => keys.some((k) => {
    const a = base[k], b = f[k];
    return Array.isArray(a) && Array.isArray(b) ? !sameSet(a, b) : a !== b;
  });
  const out: SectionId[] = [];
  if (diff(["name", "platform"])) out.push("general");
  if (diff(["watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n"])) out.push("stocks");
  if (diff(["strategy_ids", "auto_trade"])) out.push("strategies");
  if (diff(["risk_pct", "concentration_pct", "stop_pct"])) out.push("sizing");
  if (baseLimits && limits && (Object.keys(limits) as (keyof DayLimits)[]).some((k) => baseLimits[k] !== limits[k])) out.push("limits");
  if (diff(["commission_per_trade", "fx_fee_kind", "fx_fee_value"])) out.push("fees");
  if (diff(["short_enabled", "short_margin_pct", "borrow_fee_pct", "short_stop_pct", "max_short_pct"])) out.push("shorting");
  return out;
}

export function navValue(
  id: SectionId, f: Form, ctx: { limits?: DayLimits; listedStrategies: number; cadCash?: string },
): string {
  switch (id) {
    case "general": return f.platform;
    case "stocks": {
      const lists = f.watchlists_all ? "All lists" : f.watchlist_ids.length ? `${f.watchlist_ids.length} lists` : "No lists";
      const markets = (["US", "CA"] as const).filter((m) => f.scan_markets.includes(m)).join(", ");
      return `${lists} · ${f.scan_on ? `scan ${markets} ${f.scan_top_n}` : "no scan"}`;
    }
    case "strategies": return `${ctx.listedStrategies}${f.auto_trade ? " · auto" : ""}`;
    case "sizing": return `${f.risk_pct}% · ${f.concentration_pct}% · ${f.stop_pct}%`;
    case "limits": {
      const l = ctx.limits;
      if (!l) return "";
      return `−${l.lossKind === "CAD" ? `C$${l.lossValue}` : `${l.lossValue}%`} · ${l.trades}`;
    }
    case "fees": return `C$${f.commission_per_trade} · ${f.fx_fee_kind === "PCT" ? `${f.fx_fee_value}%` : `C$${f.fx_fee_value}`}`;
    case "shorting": return f.short_enabled ? `On · ${f.short_margin_pct}%` : "Off";
    case "cash": return ctx.cadCash === undefined ? "" : cadWhole(Number(ctx.cadCash));
    case "delete": return "";
  }
}

/** The spec's sizing sentence for a C$100 stock; the smaller of the two limits wins. */
export function sizingExample(totalCad: number, f: Form): string {
  const risk = totalCad * Number(f.risk_pct) / 100;
  const cap = totalCad * Number(f.concentration_pct) / 100;
  const byRisk = Math.floor(risk / Number(f.stop_pct));
  const byCap = Math.floor(cap / 100);
  return `With this account's ${cadWhole(totalCad)}: at most ${cadWhole(risk)} lost per trade and ${cadWhole(cap)} in one stock. `
    + `A C$100 stock with an ${f.stop_pct}% stop buys ${Math.min(byRisk, byCap)} shares, limited by ${byRisk < byCap ? "risk" : "the per-stock cap"}.`;
}

export function dayExample(totalCad: number, l: DayLimits): string {
  const loss = l.lossKind === "CAD" ? `a ${cadWhole(Number(l.lossValue))} loss` : `a ${l.lossValue}% loss`;
  return `With ${cadWhole(totalCad)}: at most ${cadWhole(totalCad * Number(l.sizePct) / 100)} per position and ${l.open} at once. `
    + `The day stops opening trades after ${loss} or ${l.trades} trades.`;
}

export function shortExample(f: Form, day: boolean): string {
  const value = 10000;
  const extra = value * Number(f.short_margin_pct) / 100;
  const night = (value * Number(f.borrow_fee_pct) / 100 / 365).toFixed(2);
  return `Shorting ${cadWhole(value)} of a stock locks ${cadWhole(value + extra)} (${cadWhole(extra)} of it your own cash) and costs about C$${night} a night to borrow. `
    + `If its loss reaches ${cadWhole(extra)}, ${day ? "it is bought back at the next minute's open." : "the daily run buys it back at the next open."}`;
}
