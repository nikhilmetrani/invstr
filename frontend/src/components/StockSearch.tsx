import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { ApiError, searchSymbols, type SymbolRef } from "../api";
import { usePopover } from "./ui";

/** The one stock search: type to search (debounced), results float over the page, arrow keys and Enter pick.
 *  `onPick` may return a promise: the options are disabled while it runs and its error shows in the popover. */
export default function StockSearch({
  label, placeholder, actionLabel, onPick, picked, pickedLabel = "Added", autoFocus, width = "fixed", clearOnPick = true, secondary, seed, nameAction = "secondary",
}: {
  label: string; placeholder?: string; actionLabel: string;
  onPick: (ref: SymbolRef) => void | Promise<unknown>;
  picked?: (ref: SymbolRef) => boolean; pickedLabel?: string;
  autoFocus?: boolean; width?: "fixed" | "full"; clearOnPick?: boolean;
  /** A second action shown before the primary one (e.g. View). When set, a click on the result's name and Ctrl/Cmd+Enter use it; Enter and the primary button keep the primary action. */
  secondary?: { label: string; onPick: (ref: SymbolRef) => void | Promise<unknown> };
  /** Fills the box with `text`, searches and focuses it each time `n` changes (the page asks the header search to look something up). */
  seed?: { text: string; n: number };
  /** Which action a click on the result's name runs when `secondary` is set (default: the secondary one). */
  nameAction?: "primary" | "secondary";
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SymbolRef[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [none, setNone] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [busy, setBusy] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<CSSProperties>({});
  const seq = useRef(0);
  const last = useRef("");
  const alive = useRef(true);
  const listId = useId();
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const run = (text: string) => {
    const term = text.trim();
    if (!term) return;
    const n = ++seq.current;
    last.current = term;
    searchSymbols(term).then((r) => {
      if (n !== seq.current) return;
      setResults(r); setError(null); setNone(r.length === 0 ? term : null); setActive(-1); setOpen(true);
    }, (e: unknown) => {
      if (n !== seq.current) return;
      setResults([]); setNone(null);
      setError(e instanceof ApiError && e.status === 503 ? "IBKR not connected, search unavailable" : e instanceof Error ? e.message : "Search failed");
      setOpen(true);
    });
  };
  useEffect(() => {
    if (!seed || !seed.text.trim()) return;
    setQ(seed.text); run(seed.text); input.current?.focus();
  }, [seed?.n]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!q.trim() || q.trim() === last.current) return;
    const t = setTimeout(() => { if (q.trim() !== last.current) run(q); }, 300);
    return () => clearTimeout(t);
  }, [q]);
  const close = (refocus: boolean) => { setOpen(false); setActive(-1); if (refocus) input.current?.focus(); };
  usePopover(open, close, [wrap, pop]);

  const reset = () => {
    seq.current++; last.current = "";
    setQ(""); setResults([]); setError(null); setNone(null); setOpen(false); setActive(-1);
  };
  const pick = async (r: SymbolRef, action: (ref: SymbolRef) => void | Promise<unknown> = onPick, check = true) => {
    if (busy || (check && picked?.(r))) return;
    setBusy(true);
    try {
      await action(r);
      if (!alive.current) return;
      if (clearOnPick) { reset(); input.current?.focus(); }
    } catch (e) {
      if (!alive.current) return;
      setError(e instanceof Error ? e.message : "Could not use that stock");
      setOpen(true);
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!results.length) return;
      e.preventDefault();
      setOpen(true);
      setActive((a) => e.key === "ArrowDown" ? (a + 1) % results.length : (a <= 0 ? results.length - 1 : a - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (open && active >= 0 && results[active]) void (secondary && (e.metaKey || e.ctrlKey) ? pick(results[active], secondary.onPick, false) : pick(results[active]));
      else run(q);
    }
  };
  const showPop = open && (error !== null || results.length > 0 || none !== null);
  // The popover is portaled to <body> and fixed under the input, so no scroll container or drawer clips it.
  useLayoutEffect(() => {
    if (!showPop) return;
    const place = () => {
      const el = input.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vw = document.documentElement.clientWidth, vh = window.innerHeight;
      const width = Math.min(Math.max(r.width, 320), vw - 32);
      const left = Math.max(16, Math.min(r.left, vw - 16 - width));
      const below = vh - r.bottom - 8, above = r.top - 8;
      const flip = below < 160 && above > below;
      setPos(flip
        ? { left, width, bottom: vh - r.top + 4, maxHeight: Math.min(320, above) }
        : { left, width, top: r.bottom + 4, maxHeight: Math.min(320, Math.max(below, 80)) });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [showPop, results.length, error, none]);
  return (
    <div className={`stock-search${width === "full" ? " full" : ""}`} ref={wrap}>
      <input ref={input} className="ss-input" role="combobox" aria-label={label} aria-autocomplete="list" placeholder={placeholder ?? label}
        autoFocus={autoFocus} aria-expanded={showPop} aria-controls={results.length > 0 ? listId : undefined}
        aria-activedescendant={showPop && active >= 0 ? `${listId}-${active}` : undefined} aria-busy={busy || undefined}
        value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value.trim()) { reset(); } }}
        onKeyDown={onKey} onFocus={() => { if (results.length || error || none) setOpen(true); }} />
      {showPop && createPortal(
        <div className="ss-pop" ref={pop} style={pos} onMouseDown={(e) => e.preventDefault()}>
          {error && <p className="error" role="status">{error}</p>}
          {!error && none !== null && results.length === 0 && <p className="ss-none" role="status">No matches for "{none}"</p>}
          {results.length > 0 && <div role="listbox" id={listId} aria-label="Search results">
            {results.map((r, i) => {
              const done = picked?.(r) ?? false;
              const off = done || busy;
              return (
                <div key={`${r.ticker}-${r.currency}-${r.exchange}-${r.con_id ?? i}`} id={`${listId}-${i}`} role="option" aria-selected={i === active}
                  aria-disabled={off || undefined} className={["ss-opt", i === active && "on", off && "off"].filter(Boolean).join(" ")}
                  onClick={() => { if (!secondary || nameAction === "primary") void pick(r); else if (!done) void pick(r, secondary.onPick, false); }}>
                  <b>{r.ticker}</b>{" "}<span className="faint">{r.exchange} · {r.currency}</span>{" "}
                  {secondary && (
                    <button type="button" className="ss-opt-act ss-opt-btn" disabled={busy}
                      aria-label={`${secondary.label} ${r.ticker}`}
                      onClick={(e) => { e.stopPropagation(); void pick(r, secondary.onPick, false); }}>{secondary.label}</button>
                  )}{" "}
                  {secondary
                    ? <button type="button" className="ss-opt-act ss-opt-btn" disabled={off} aria-label={`${actionLabel} ${r.ticker}`}
                        onClick={(e) => { e.stopPropagation(); void pick(r); }}>{done ? pickedLabel : actionLabel}</button>
                    : <span className="ss-opt-act">{done ? pickedLabel : actionLabel}</span>}
                </div>
              );
            })}
          </div>}
          {secondary && results.length > 0 && <p className="ss-hint faint small">Enter to {actionLabel.toLowerCase()} · ⌘/Ctrl+Enter to {secondary.label.toLowerCase()}</p>}
        </div>,
        document.body,
      )}
    </div>
  );
}
