import type { ResearchNote } from "../api";

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

/** Whole calendar days (local) between a note's time and now. */
export function noteAgeDays(iso: string, now: Date = new Date()): number {
  const t = new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Math.max(0, Math.round((startOfDay(now) - startOfDay(t)) / 86_400_000));
}

const ago = (d: number) => (d === 0 ? "today" : d === 1 ? "yesterday" : `${d} days ago`);

/** The badge text and whether the note is too old to carry a stance. */
export function badgeText(n: Pick<ResearchNote, "created_at" | "stance">, now?: Date): { text: string; old: boolean } {
  const d = noteAgeDays(n.created_at, now);
  if (d > 14) return { text: `Research · ${d} days old`, old: true };
  return { text: `✦ Research · ${n.stance.toLowerCase()} · ${ago(d)}`, old: false };
}

/** "✦ Research · bullish · today"; a button that opens the note. */
export default function ResearchBadge({ note, onOpen }: { note: ResearchNote; onOpen: () => void }) {
  const { text, old } = badgeText(note);
  return (
    <button type="button" className={`research-badge ${old ? "old" : note.stance.toLowerCase()}`}
      aria-label={`${note.ticker}: ${text}`} onClick={(e) => { e.stopPropagation(); onOpen(); }}>{text}</button>
  );
}

/** The "Copy research request" link-button shown where a stock has no note. */
export function CopyRequestLink({ ticker, onCopy }: { ticker: string; onCopy: () => void }) {
  return (
    <button type="button" className="link small research-copy" aria-label={`Copy research request for ${ticker}`}
      onClick={(e) => { e.stopPropagation(); onCopy(); }}>Copy research request</button>
  );
}
