import { useEffect, useId, useRef, useState } from "react";
import type { Watchlist } from "../api";

export interface WatchlistChoice { all: boolean; ids: number[] }

/** A checkbox dropdown of watchlists: "Select all" first, then each list with its stock count.
 * Closes on an outside click and on Escape. */
export default function WatchlistPicker({ lists, all, ids, onChange, label = "Watchlists" }: {
  lists: Watchlist[]; all: boolean; ids: number[]; onChange: (v: WatchlistChoice) => void; label?: string;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const ticked = (id: number) => all || ids.includes(id);
  const union = new Set(lists.flatMap((w) => w.items.map((i) => i.id))).size;
  const names = lists.filter((w) => ticked(w.id)).map((w) => w.name);
  const text = all ? "All watchlists" : names.length ? names.join(", ") : "None";
  const toggle = (id: number) => {
    const now = all ? lists.map((w) => w.id) : ids.filter((x) => lists.some((w) => w.id === x));
    onChange({ all: false, ids: now.includes(id) ? now.filter((x) => x !== id) : [...now, id] });
  };
  return (
    <div className="wlpick" ref={root}
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) { e.stopPropagation(); setOpen(false); button.current?.focus(); }
      }}>
      <button ref={button} type="button" className="wlpick-btn" aria-haspopup="true" aria-expanded={open}
        aria-controls={open ? menuId : undefined} aria-label={label} onClick={() => setOpen(!open)}>
        <span className="wlpick-text">{text}</span><span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div id={menuId} className="wlpick-menu" role="group" aria-label={`${label} to buy from`}>
          <label className="wlpick-row">
            <input type="checkbox" checked={all} onChange={(e) => onChange({ all: e.target.checked, ids: [] })} />
            <b>Select all</b><span className="n">{union}</span>
          </label>
          {lists.length > 0 && <hr />}
          {lists.map((w) => (
            <label className="wlpick-row" key={w.id}>
              <input type="checkbox" checked={ticked(w.id)} onChange={() => toggle(w.id)} />
              {w.name}<span className="n">{w.items.length}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
