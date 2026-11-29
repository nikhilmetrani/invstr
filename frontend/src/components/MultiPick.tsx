import { useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import Drawer from "./Drawer";
import { Button, usePopover } from "./ui";
import { useNarrow } from "./useSidebar";

export interface PickItem { id: number; label: string; /** Grey second line, also searched. */ detail?: string; count?: number }

/** An "everything" row pinned first (e.g. All watchlists). While on, every item shows ticked. */
export interface PickAll { on: boolean; label: string; detail?: string; count?: number; onChange: (on: boolean) => void }

/** One searchable multi-select for every "pick several" choice. `trigger="field"` shows chips (form fields);
 *  `trigger="button"` is a button with a count (e.g. the stock page's Watchlists); `trigger="filter"` is a list
 *  filter ("Stocks: All ▾", inside a FilterBar; blue with a × that calls `onClear` while anything is ticked). Each tick calls `onToggle`;
 *  whether that saves at once or with a form's Save is the caller's business. On phones it opens as a sheet. */
export default function MultiPick({ label, items, selected, onToggle, onClear, all, trigger = "field", placeholder, noun,
  onCreate, createLabel, status, busy, sheetTitle }: {
  label: string; items: PickItem[]; selected: number[]; onToggle: (id: number, on: boolean) => void; onClear?: () => void;
  all?: PickAll; trigger?: "field" | "button" | "filter"; placeholder?: string; /** Plural, for "No strategies match". */ noun: string;
  onCreate?: (name: string) => Promise<void> | void; createLabel?: (name: string) => string;
  /** Replaces the footer's "N of M chosen" (e.g. "Saved", an error). */ status?: ReactNode; busy?: boolean; sheetTitle?: string;
}) {
  const narrow = useNarrow();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [order, setOrder] = useState<number[]>([]);
  const [openOn, setOpenOn] = useState<Set<number>>(new Set());
  const [pos, setPos] = useState<CSSProperties>({});
  const wrap = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const listId = useId();
  const isOn = (id: number) => (all?.on ?? false) || selected.includes(id);
  const chosen = items.filter((i) => isOn(i.id));

  const show = () => {
    // Chosen first, fixed while open so rows don't jump as you tick.
    setOrder([...items.filter((i) => isOn(i.id)), ...items.filter((i) => !isOn(i.id))].map((i) => i.id));
    setOpenOn(new Set(items.filter((i) => isOn(i.id)).map((i) => i.id)));
    setQ(""); setActive(0); setOpen(true);
  };
  const hide = (refocus: boolean) => { setOpen(false); if (refocus) opener.current?.focus(); };
  usePopover(open && !narrow, hide, [wrap, pop]);

  // Fixed under (or over) the trigger; re-placed after every render too, since a tick can move the trigger (e.g. a new line above it).
  const place = useRef<() => void>(() => {});
  place.current = () => {
    const el = wrap.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const vw = document.documentElement.clientWidth, vh = window.innerHeight;
    const width = Math.min(trigger === "filter" ? Math.max(r.width, 240) : trigger === "button" ? 320 : Math.max(r.width, 320), vw - 32);
    const left = Math.max(16, Math.min(r.left, vw - 16 - width));
    const below = vh - r.bottom - 8, above = r.top - 8;
    const flip = below < 240 && above > below;
    const next: CSSProperties = flip ? { left, width, bottom: vh - r.top + 4, maxHeight: Math.min(420, above) }
      : { left, width, top: r.bottom + 4, maxHeight: Math.min(420, Math.max(below, 160)) };
    setPos((p) => (JSON.stringify(p) === JSON.stringify(next) ? p : next));
  };
  useLayoutEffect(() => { if (open && !narrow) place.current(); });
  useLayoutEffect(() => {
    if (!open || narrow) return;
    const on = () => place.current();
    window.addEventListener("resize", on);
    window.addEventListener("scroll", on, true);
    return () => { window.removeEventListener("resize", on); window.removeEventListener("scroll", on, true); };
  }, [open, narrow]);

  const s = q.trim().toLowerCase();
  const byId = new Map(items.map((i) => [i.id, i]));
  const rows = [...order.map((id) => byId.get(id)).filter((i): i is PickItem => !!i), ...items.filter((i) => !order.includes(i.id))]
    .filter((i) => !s || i.label.toLowerCase().includes(s) || (i.detail ?? "").toLowerCase().includes(s));
  // "Chosen" / "Others" headings split on what was ticked when the list opened.
  const splitAt = all ? -1 : rows.findIndex((i) => !openOn.has(i.id));
  const canCreate = !!onCreate && !!s && !items.some((i) => i.label.toLowerCase() === s);

  const tick = (i: PickItem) => { if (!busy) onToggle(i.id, !isOn(i.id)); };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, rows.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Enter") {
      e.preventDefault();
      if (rows[active]) tick(rows[active]);
      else if (canCreate) void create();
    }
  };
  const create = async () => {
    if (!onCreate || !q.trim()) return;
    try { await onCreate(q.trim()); setQ(""); } catch { /* the caller shows the error in `status` */ }
  };

  const shownChips = chosen.length > 3 ? chosen.slice(0, 2) : chosen;
  const filterValue = chosen.length === 0 ? (placeholder ?? "All") : chosen.length === 1 ? chosen[0].label : `${chosen.length} ${noun}`;
  const triggerEl = trigger === "filter" ? (
    <>
      <button type="button" ref={opener} className="flt-trig" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        onClick={() => (open ? hide(false) : show())}>
        <span className="flt-k">{label}:</span><span className="flt-v">{filterValue}</span><span className="sp-chev" aria-hidden="true">▾</span>
      </button>
      {chosen.length > 0 && onClear && <button type="button" className="flt-x" aria-label={`Clear ${label}`} onClick={onClear}>×</button>}
    </>
  ) : trigger === "button" ? (
    <button type="button" ref={opener} className="btn btn-secondary" aria-haspopup="listbox" aria-expanded={open}
      onClick={() => (open ? hide(false) : show())}>
      {label}{chosen.length > 0 && <span className="mp-count"> · {chosen.length}</span>}
    </button>
  ) : (
    <div className="mp-field" onClick={(e) => { if (!(e.target as HTMLElement).closest(".mp-chip-x")) (open ? hide(false) : show()); }}>
      <span className="mp-chips">
        {all?.on ? <span className="mp-chip more">{all.label}{all.count != null ? ` · ${all.count} stocks` : ""}</span>
          : chosen.length === 0 ? <span className="mp-ph">{placeholder ?? "None"}</span>
          : <>
            {shownChips.map((i) => (
              <span key={i.id} className="mp-chip">{i.label}
                <button type="button" className="mp-chip-x" aria-label={`Remove ${i.label}`} disabled={busy}
                  onClick={(e) => { e.stopPropagation(); onToggle(i.id, false); }}>×</button>
              </span>
            ))}
            {chosen.length > shownChips.length && <span className="mp-chip more">+{chosen.length - shownChips.length} more</span>}
          </>}
      </span>
      <button type="button" ref={opener} className="mp-open" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        onClick={(e) => { e.stopPropagation(); (open ? hide(false) : show()); }}>▾</button>
    </div>
  );

  const list = (
    <>
      <div className="mp-sbox">
        <input className="mp-search" type="search" value={q} autoFocus={!narrow} aria-label={`Search ${noun}`} placeholder={onCreate ? `Search or create` : `Search ${noun}`}
          role="combobox" aria-expanded="true" aria-controls={listId} aria-activedescendant={rows[active] ? `${listId}-${rows[active].id}` : undefined}
          onChange={(e) => { setQ(e.target.value); setActive(0); }} onKeyDown={onKey} />
      </div>
      <div className="mp-list" id={listId} role="listbox" aria-multiselectable="true" aria-label={label}>
        {all && !s && (
          <>
            <div className="mp-opt mp-all" role="option" aria-selected={all.on} tabIndex={-1} onClick={() => all.onChange(!all.on)}>
              <span className={`mp-box${all.on ? " on" : ""}`} aria-hidden="true" />
              <span className="mp-t">{all.label}</span>{all.count != null ? <span className="mp-n">{all.count}</span> : <span />}
              {all.detail && <span className="mp-d">{all.detail}</span>}
            </div>
            <div className="mp-hr" />
          </>
        )}
        {rows.map((i, k) => (
          <div key={i.id}>
            {!all && k === 0 && splitAt > 0 && <div className="mp-grp">Chosen</div>}
            {!all && k === splitAt && splitAt > 0 && <div className="mp-grp">Others</div>}
            <div id={`${listId}-${i.id}`} className={`mp-opt${k === active ? " act" : ""}${busy ? " busy" : ""}`} role="option" aria-selected={isOn(i.id)}
              onMouseEnter={() => setActive(k)} onClick={() => tick(i)}>
              <span className={`mp-box${isOn(i.id) ? " on" : ""}`} aria-hidden="true" />
              <span className="mp-t">{i.label}</span>{i.count != null ? <span className="mp-n">{i.count}</span> : <span />}
              {i.detail && <span className="mp-d">{i.detail}</span>}
            </div>
          </div>
        ))}
        {rows.length === 0 && !canCreate && <p className="mp-none" role="status">{s ? `No ${noun} match “${q.trim()}”` : `No ${noun} yet`}</p>}
        {canCreate && <button type="button" className="mp-new" disabled={busy} onClick={() => void create()}>{createLabel ? createLabel(q.trim()) : `+ Create “${q.trim()}”`}</button>}
      </div>
      <div className="mp-foot">
        <span role="status">{status ?? `${chosen.length} of ${items.length} chosen`}</span>
        {onClear && chosen.length > 0 && !all?.on && <button type="button" className="mp-clear" onClick={onClear}>Clear</button>}
      </div>
    </>
  );

  return (
    <div className={`mp mp-${trigger}${trigger === "filter" ? ` flt${chosen.length > 0 ? " set" : ""}` : ""}`} ref={wrap}>
      {triggerEl}
      {open && !narrow && createPortal(<div className="mp-pop" ref={pop} style={pos} onMouseDown={(e) => { if (!(e.target as HTMLElement).closest("input")) e.preventDefault(); }}>{list}</div>, document.body)}
      {open && narrow && (
        <Drawer title={sheetTitle ?? label} onClose={() => hide(true)} actions={<Button kind="primary" onClick={() => hide(true)}>Done</Button>}>
          <div className="mp-sheet">{list}</div>
        </Drawer>
      )}
    </div>
  );
}
