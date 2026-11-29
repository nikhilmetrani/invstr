import { useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import Drawer from "./Drawer";
import { usePopover } from "./ui";
import { useNarrow } from "./useSidebar";

export interface PickOption<V extends string | number = string> {
  value: V; label: string;
  /** Grey second line, also searched. */ detail?: string;
  /** Rows with the same group sit under one heading, in the order given. */ group?: string;
  /** Small pill after the label on the closed field (in the list, the group heading says it). */ tag?: string;
  /** Grey text on the right (a count, a price). */ meta?: string;
}

/** Past this many options the list gets a search box. */
const SEARCH_FROM = 8;

/** The one "pick one" control (MultiPick's single-choice twin): a field that opens a popover list, grouped,
 *  with an optional detail line per option and a search box for long lists; a sheet on phones. `size="inline"`
 *  is the compact trigger for rows that mix it with inputs (rule rows, plan steps); `size="filter"` is a list filter
 *  ("Result: All ▾", inside a FilterBar) that turns blue with a × back to `reset` while it narrows the list. The trigger
 *  is a combobox named by `label`; `value` null (or one not in `options`) shows the placeholder. */
export default function SinglePick<V extends string | number>({ label, value, options, onChange, placeholder = "Choose…",
  size = "field", disabled, noun = "options", sheetTitle, id, className, reset }: {
  label: string; value: V | null; options: PickOption<V>[]; onChange: (v: V) => void; placeholder?: string;
  size?: "field" | "inline" | "filter"; /** Filters: the value that narrows nothing (All); any other shows a ×. */ reset?: V;
  disabled?: boolean; /** Plural, for "Search strategies" / "No strategies match". */ noun?: string;
  sheetTitle?: string; id?: string; className?: string;
}) {
  const narrow = useNarrow();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [pos, setPos] = useState<CSSProperties>({});
  const wrap = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const listId = useId();
  const typed = useRef({ text: "", at: 0 });

  const current = options.find((o) => o.value === value) ?? null;
  const searchable = options.length >= SEARCH_FROM;
  const s = q.trim().toLowerCase();
  const rows = !s ? options : options.filter((o) =>
    [o.label, o.detail, o.group, o.tag].some((t) => (t ?? "").toLowerCase().includes(s)));

  const show = () => {
    if (disabled) return;
    setQ("");
    setActive(Math.max(0, options.findIndex((o) => o.value === value)));
    setOpen(true);
  };
  const hide = (refocus: boolean) => { setOpen(false); if (refocus) opener.current?.focus(); };
  usePopover(open && !narrow, hide, [wrap, pop]);
  const choose = (o: PickOption<V>) => { hide(true); if (o.value !== value) onChange(o.value); };

  // Fixed under (or over) the trigger, like MultiPick.
  const place = useRef<() => void>(() => {});
  place.current = () => {
    const el = wrap.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const vw = document.documentElement.clientWidth, vh = window.innerHeight;
    const wide = options.some((o) => o.detail) || searchable;
    const width = Math.min(Math.max(r.width, wide ? 320 : size === "filter" ? 240 : 200), vw - 32);
    // Left-aligned with the trigger; right-aligned when that would run off the page (fields sit on the right of a row).
    const left = Math.max(16, r.left + width <= vw - 16 ? r.left : Math.min(r.right, vw - 16) - width);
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
  // Keep the active row in view while moving with the keys.
  useLayoutEffect(() => {
    if (!open) return;
    listRef.current?.querySelector<HTMLElement>(`[data-k="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, active]);

  /** Type-ahead: letters typed within a second jump to the next option starting with them. */
  const jump = (key: string): number | null => {
    const now = Date.now();
    const t = typed.current;
    t.text = now - t.at < 1000 ? t.text + key.toLowerCase() : key.toLowerCase();
    t.at = now;
    const from = open ? active : Math.max(0, options.findIndex((o) => o.value === value));
    const list = open ? rows : options;
    for (let i = 0; i < list.length; i++) {
      const k = (from + (t.text.length > 1 ? 0 : 1) + i) % list.length;
      if (list[k].label.toLowerCase().startsWith(t.text)) return k;
    }
    return null;
  };

  const onKey = (e: KeyboardEvent<HTMLElement>, inSearch: boolean) => {
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) { e.preventDefault(); show(); }
      else if (!inSearch && e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) {
        const k = jump(e.key);
        if (k != null && options[k].value !== value) onChange(options[k].value);
      }
      return;
    }
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, rows.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Home" && !inSearch) { e.preventDefault(); setActive(0); }
    else if (e.key === "End" && !inSearch) { e.preventDefault(); setActive(rows.length - 1); }
    else if (e.key === "Enter" || (e.key === " " && !inSearch)) { e.preventDefault(); if (rows[active]) choose(rows[active]); }
    else if (e.key === "Tab") hide(false);
    else if (!inSearch && e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) {
      const k = jump(e.key);
      if (k != null) setActive(k);
    }
  };

  const optId = (k: number) => `${listId}-${k}`;
  const activeId = open && rows[active] ? optId(active) : undefined;

  const list = (
    <>
      {searchable && (
        <div className="mp-sbox">
          <input className="mp-search" type="search" value={q} autoFocus={!narrow} aria-label={`Search ${noun}`} placeholder={`Search ${noun}`}
            aria-controls={listId} aria-activedescendant={activeId}
            onChange={(e) => { setQ(e.target.value); setActive(0); }} onKeyDown={(e) => onKey(e, true)} />
        </div>
      )}
      <div className="mp-list" id={listId} role="listbox" aria-label={label} ref={listRef}>
        {rows.map((o, k) => (
          <div key={`${o.value}`}>
            {o.group && o.group !== rows[k - 1]?.group && <div className="mp-grp" role="presentation">{o.group}</div>}
            <div id={optId(k)} data-k={k} data-value={o.value} role="option" aria-selected={o.value === value}
              className={`mp-opt sp-opt${k === active ? " act" : ""}`} onMouseEnter={() => setActive(k)} onClick={() => choose(o)}>
              <span className={`mp-radio${o.value === value ? " on" : ""}`} aria-hidden="true" />
              <span className="mp-t">{o.label}</span>
              {o.meta ? <span className="mp-n">{o.meta}</span> : <span />}
              {o.detail && <span className="mp-d">{o.detail}</span>}
            </div>
          </div>
        ))}
        {rows.length === 0 && <p className="mp-none" role="status">{s ? `No ${noun} match “${q.trim()}”` : `No ${noun} yet`}</p>}
      </div>
    </>
  );

  const filter = size === "filter";
  const narrowing = filter && reset !== undefined && value != null && value !== reset;
  return (
    <div className={`sp sp-${size}${filter ? ` flt${narrowing ? " set" : ""}` : ""}${className ? ` ${className}` : ""}`} ref={wrap}>
      <button type="button" id={id} ref={opener} className={filter ? "sp-trig flt-trig" : "sp-trig"} role="combobox" aria-label={label} aria-haspopup="listbox"
        aria-expanded={open} aria-controls={open ? listId : undefined} aria-activedescendant={searchable ? undefined : activeId}
        disabled={disabled} onClick={() => (open ? hide(false) : show())} onKeyDown={(e) => onKey(e, false)}>
        {filter && <span className="flt-k">{label}:</span>}
        <span className={current ? "sp-v" : "sp-ph"}>{current ? current.label : placeholder}</span>
        {current?.tag && <span className="sp-tag">{current.tag}</span>}
        <span className="sp-chev" aria-hidden="true">▾</span>
      </button>
      {narrowing && (
        <button type="button" className="flt-x" aria-label={`Clear ${label}`} onClick={() => onChange(reset)}>×</button>
      )}
      {open && !narrow && createPortal(
        <div className="mp-pop sp-pop" ref={pop} style={pos} onMouseDown={(e) => { if (!(e.target as HTMLElement).closest("input")) e.preventDefault(); }}>{list}</div>,
        document.body)}
      {open && narrow && (
        <Drawer title={sheetTitle ?? label} onClose={() => hide(true)}>
          <div className="mp-sheet" onKeyDown={(e) => { if (!searchable) onKey(e, false); }}>{list}</div>
        </Drawer>
      )}
    </div>
  );
}
