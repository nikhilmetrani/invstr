import { useEffect, useId, useRef, useState } from "react";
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

  useEffect(() => {
    if (open) wrap.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not([disabled])')?.focus();
  }, [open]);

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };
  usePopover(open, close, [wrap]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!open) return;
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

  return (
    <span className="menu-wrap" ref={wrap} onKeyDown={onKeyDown}>
      <IconButton ref={trigger} icon="more" label={label} aria-haspopup="menu" aria-expanded={open}
        aria-controls={open ? menuId : undefined} onClick={() => setOpen((o) => !o)} />
      {open && (
        <div className="menu" role="menu" id={menuId} aria-label={label}>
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
