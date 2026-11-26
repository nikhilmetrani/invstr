import { useEffect, useId, useRef, useState } from "react";
import Icon, { type IconName } from "../Icon";
import { IconButton } from "./Button";

export type MenuItem = { label: string; icon?: IconName; onSelect: () => void; danger?: boolean; disabled?: boolean };

export function OverflowMenu({ label, items }: { label: string; items: (MenuItem | "sep")[] }) {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", down);
    return () => document.removeEventListener("mousedown", down);
  }, [open]);

  useEffect(() => {
    if (open) wrap.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not([disabled])')?.focus();
  }, [open]);

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") { e.stopPropagation(); close(true); return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Home" || e.key === "End") {
      const els = Array.from(wrap.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not([disabled])') ?? []);
      if (!els.length) return;
      e.preventDefault();
      const at = els.indexOf(document.activeElement as HTMLButtonElement);
      const next = e.key === "Home" ? 0 : e.key === "End" ? els.length - 1
        : e.key === "ArrowDown" ? (at + 1) % els.length : (at <= 0 ? els.length - 1 : at - 1);
      els[next].focus();
    }
  };

  const onBlur = (e: React.FocusEvent) => {
    if (!open) return;
    const to = e.relatedTarget as Node | null;
    if (to && wrap.current?.contains(to)) return;
    if (to) setOpen(false);
  };

  return (
    <span className="menu-wrap" ref={wrap} onKeyDown={onKeyDown} onBlur={onBlur}>
      <IconButton ref={trigger} icon="more" label={label} aria-haspopup="menu" aria-expanded={open}
        aria-controls={open ? menuId : undefined} onClick={() => setOpen((o) => !o)} />
      {open && (
        <div className="menu" role="menu" id={menuId} aria-label={label}>
          {items.map((it, i) => it === "sep"
            ? <hr key={i} role="separator" />
            : (
              <button key={i} type="button" role="menuitem" disabled={it.disabled}
                className={it.danger ? "danger" : undefined}
                onClick={() => { setOpen(false); trigger.current?.focus(); it.onSelect(); }}>
                {it.icon && <Icon name={it.icon} />}{it.label}
              </button>
            ))}
        </div>
      )}
    </span>
  );
}
