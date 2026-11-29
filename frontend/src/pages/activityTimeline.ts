import type { ClaudeAction, LedgerRow, ScanHistoryRow } from "../api";

export type ItemKind = "trades" | "cash" | "scans" | "claude";

export type Item =
  | { kind: "trades" | "cash"; key: string; date: string; text: string; row: LedgerRow }
  | { kind: "scans"; key: string; date: string; text: string; scan: ScanHistoryRow }
  | { kind: "claude"; key: string; date: string; text: string; action: ClaudeAction };

const pad2 = (n: number) => String(n).padStart(2, "0");
/** An instant's local calendar day, "2026-11-24". */
export function localDay(iso: string): string {
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? iso.slice(0, 10)
    : `${t.getFullYear()}-${pad2(t.getMonth() + 1)}-${pad2(t.getDate())}`;
}

const SCAN_STATES = new Set(["RAN", "FAILED", "NOT_RUN", "WAITING", "LATE"]);

/** The Monday of a "2026-11-24" date's ISO week. */
function isoWeek(date: string): string {
  const d = new Date(`${date.slice(0, 10)}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}

/** The days a borrow fee covers, from its note ("3 nights"); 1 when the note doesn't say. */
const feeDays = (r: LedgerRow) => Number(/^(\d+) nights?$/.exec(r.note ?? "")?.[1] ?? 1);

/** BORROW_FEE entries (one per short per session) folded into one row per stock per ISO week,
 * dated on its latest day, with the summed amount and "{n} days" as its note. Other rows pass
 * through in their order; each group sits where its newest entry was. */
export function groupBorrowFees(rows: LedgerRow[]): LedgerRow[] {
  const groups = new Map<string, { row: LedgerRow; cents: number; days: number }>();
  const out: (LedgerRow | string)[] = [];
  for (const r of rows) {
    if (r.type !== "cash" || r.kind !== "BORROW_FEE") { out.push(r); continue; }
    const key = `${r.position_id ?? r.ticker}|${r.currency}|${isoWeek(r.date)}`;
    const g = groups.get(key);
    const cents = Math.round(Number(r.amount ?? 0) * 100);
    if (!g) { groups.set(key, { row: r, cents, days: feeDays(r) }); out.push(key); continue; }
    g.cents += cents;
    g.days += feeDays(r);
    if (r.date > g.row.date) g.row = r;
  }
  return out.map((x) => {
    if (typeof x !== "string") return x;
    const g = groups.get(x)!;
    return { ...g.row, amount: (g.cents / 100).toFixed(2), note: `${g.days} ${g.days === 1 ? "day" : "days"}` };
  });
}

export interface Sources {
  ledger: LedgerRow[]; ledgerLimit: number;
  scans: ScanHistoryRow[];
  actions: ClaudeAction[]; actionsTotal: number;
}

/** One newest-first list of everything that happened. A source that was cut by its limit
 * (`more`) hides older items of the other sources, so a day is never shown half-filled. */
export function buildTimeline(src: Sources): { items: Item[]; more: boolean } {
  const items: Item[] = [];
  groupBorrowFees(src.ledger).forEach((row) => {
    // import markers sit with the trade history (spec 4.4)
    const kind = row.type === "cash" ? "cash" : "trades";
    items.push({ kind, key: `${row.type}-${row.id}`, date: row.date.slice(0, 10), row,
      text: [row.ticker, row.strategy_name, row.kind, row.note].filter(Boolean).join(" ") });
  });
  src.actions.forEach((action) => items.push({ kind: "claude", key: `claude-${action.id}`,
    date: localDay(action.created_at), action, text: `${action.summary} ${action.reason}` }));
  src.scans.filter((scan) => SCAN_STATES.has(scan.state)).forEach((scan) =>
    items.push({ kind: "scans", key: `scan-${scan.date}`, date: scan.date, scan, text: "" }));

  const cuts: string[] = [];
  if (src.ledger.length >= src.ledgerLimit && src.ledger.length > 0)
    cuts.push(src.ledger.reduce((m, r) => (r.date < m ? r.date : m), src.ledger[0].date).slice(0, 10));
  if (src.actionsTotal > src.actions.length && src.actions.length > 0)
    cuts.push(localDay(src.actions[src.actions.length - 1].created_at));
  const cutoff = cuts.length ? cuts.reduce((a, b) => (a > b ? a : b)) : null;

  const order: Record<ItemKind, number> = { claude: 0, trades: 1, cash: 1, scans: 2 };
  const kept = items.map((it, i) => ({ it, i }))
    .filter(({ it }) => cutoff === null || it.date >= cutoff)
    .sort((a, b) => (a.it.date === b.it.date
      ? order[a.it.kind] - order[b.it.kind] || a.i - b.i
      : a.it.date < b.it.date ? 1 : -1))
    .map(({ it }) => it);
  return { items: kept, more: cutoff !== null };
}

/** Items that match the search (case-insensitive, over tickers, strategy names, notes and
 * Claude's summaries). Scans have no text, so a search hides them. */
export function matches(it: Item, q: string): boolean {
  const s = q.trim().toLowerCase();
  return !s || it.text.toLowerCase().includes(s);
}

/** Items grouped by day, newest day first, keeping the order within a day. */
export function byDay(items: Item[]): [string, Item[]][] {
  const out: [string, Item[]][] = [];
  for (const it of items) {
    const last = out[out.length - 1];
    if (last && last[0] === it.date) last[1].push(it);
    else out.push([it.date, [it]]);
  }
  return out;
}

const PAST: Record<string, string> = {
  Create: "Created", Edit: "Edited", Pause: "Paused", Resume: "Resumed", Archive: "Archived",
  Duplicate: "Duplicated", Cancel: "Cancelled", Place: "Placed", Save: "Saved", Add: "Added",
  Take: "Took", Start: "Started", Replay: "Replayed", Buy: "Bought", Sell: "Sold",
  Short: "Shorted", Cover: "Covered",
};

/** Splits at the first `sep` that isn't inside double quotes; -1 when there is none. */
function splitAt(text: string, sep: string): number {
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === '"') quoted = !quoted;
    else if (!quoted && text.startsWith(sep, i)) return i;
  }
  return -1;
}

/** A Claude action's summary as a short past-tense title and the rest. The lock state written
 * at the time ("rules editable (it has not traded)") is dropped: the row shows the current one. */
export function splitSummary(summary: string): { title: string; detail: string } {
  const text = summary.replace(/\s*·\s*rules (editable|locked) \([^)]*\)\.?\s*$/, "").replace(/\.$/, "");
  let at = splitAt(text, ": ");
  let skip = 2;
  if (at < 0) { at = splitAt(text, " · "); skip = 3; }
  const head = at < 0 ? text : text.slice(0, at);
  const detail = at < 0 ? "" : text.slice(at + skip);
  const [first, ...rest] = head.split(" ");
  const title = PAST[first] ? [PAST[first], ...rest].join(" ") : head;
  return { title, detail };
}
