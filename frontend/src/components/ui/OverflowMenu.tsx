import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import Icon, { type IconName } from "../Icon";
import { IconButton } from "./Button";
import { usePopover } from "./usePopover";

/** `href` makes the item an external link (new tab); `onSelect` is then unused. */
export type MenuItem = { label: string; icon?: IconName; onSelect?: () => void; href?: string; danger?: boolean; disabled?: boolean; className?: string };

export function OverflowMenu({ label, items }: { label: string; items: (MenuItem | "sep")[] }) {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const menu = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<CSSProperties>();

  const anchor = useRef<DOMRect | null>(null);

  // The menu is fixed to the viewport so a scrolling table wrapper never clips it; it opens upward near the bottom.
  useLayoutEffect(() => {
    if (!open || !trigger.current || !menu.current) { anchor.current = null; setPos(undefined); return; }
    const t = trigger.current.getBoundingClientRect();
    anchor.current = t;
    const h = menu.current.offsetHeight;
    const up = t.bottom + 4 + h > window.innerHeight && t.top - 4 - h > 0;
    setPos({ position: "fixed", right: Math.max(8, window.innerWidth - t.right), left: "auto",
      top: up ? t.top - 4 - h : t.bottom + 4 });
  }, [open]);
  useEffect(() => {
    if (!open) return;
    // Only a scroll that moves the trigger closes the menu (it would float away from it); opening never does.
    const scrolled = () => {
      const a = anchor.current, t = trigger.current?.getBoundingClientRect();
      if (!a || !t || Math.abs(t.top - a.top) > 1 || Math.abs(t.left - a.left) > 1) setOpen(false);
    };
    const resized = () => setOpen(false);
    window.addEventListener("scroll", scrolled, true);
    window.addEventListener("resize", resized);
    return () => { window.removeEventListener("scroll", scrolled, true); window.removeEventListener("resize", resized); };
  }, [open]);

  // Focus the first shown item once the menu sits at its fixed place, without scrolling anything.
  useEffect(() => {
    if (open && pos) shownItems()[0]?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, pos]);

  /** Enabled items that are rendered: a phone-only item is display:none on desktop. jsdom lays nothing out, so then all. */
  function shownItems() {
    const els = Array.from(wrap.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') ?? []);
    const shown = els.filter((el) => el.getClientRects().length > 0);
    return shown.length ? shown : els;
  }

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };
  usePopover(open, close, [wrap]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Home" || e.key === "End") {
      const els = shownItems();
      if (!els.length) return;
      e.preventDefault();
      const at = els.indexOf(document.activeElement as HTMLElement);
      const next = e.key === "Home" ? 0 : e.key === "End" ? els.length - 1
        : e.key === "ArrowDown" ? (at + 1) % els.length : (at <= 0 ? els.length - 1 : at - 1);
      els[next].focus({ preventScroll: true });
    }
  };

  return (
    <span className="menu-wrap" ref={wrap} onKeyDown={onKeyDown}>
      <IconButton ref={trigger} icon="more" label={label} aria-haspopup="menu" aria-expanded={open}
        aria-controls={open ? menuId : undefined} onClick={() => setOpen((o) => !o)} />
      {open && (
        <div className="menu" role="menu" id={menuId} aria-label={label} ref={menu} style={pos}>
          {items.map((it, i) => it === "sep"
            ? <hr key={i} role="separator" />
            : it.href ? (
              <a key={i} role="menuitem" href={it.href} target="_blank" rel="noopener noreferrer" onClick={() => setOpen(false)}>
                {it.icon && <Icon name={it.icon} />}{it.label}
              </a>
            ) : (
              <button key={i} type="button" role="menuitem" disabled={it.disabled}
                className={[it.danger ? "danger" : "", it.className ?? ""].filter(Boolean).join(" ") || undefined}
                onClick={() => { setOpen(false); trigger.current?.focus(); it.onSelect?.(); }}>
                {it.icon && <Icon name={it.icon} />}{it.label}
              </button>
            ))}
        </div>
      )}
    </span>
  );
}
