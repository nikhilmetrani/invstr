import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { IconButton } from "./ui";

const Slot = createContext<HTMLElement | null>(null);

/** Renders its children in the drawer's sticky footer, from anywhere inside the drawer's content. */
export function DrawerActions({ children }: { children: ReactNode }) {
  const slot = useContext(Slot);
  return slot ? createPortal(children, slot) : null;
}

/** A side panel on desktop, a bottom sheet on phones. Closes on Escape, the backdrop or ×.
 * The title row stays at the top and the action footer at the bottom while the content scrolls. */
export default function Drawer({ title, heading, onClose, actions, children }: {
  title: string; /** Shown in place of the title text (the title stays the dialog's label). */ heading?: ReactNode; onClose: () => void; actions?: ReactNode; children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  // Kept in a ref so an inline onClose doesn't re-run the focus effect on every parent render.
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Nested drawers: only the topmost one closes (portals append in mount order).
      const all = document.querySelectorAll(".drawer");
      if (all[all.length - 1] !== panel.current) return;
      closeRef.current();
    };
    document.addEventListener("keydown", onKey);
    const p = panel.current;
    (p?.querySelector<HTMLElement>(".drawer-body input, .drawer-body select, .drawer-body textarea")
      ?? p?.querySelector<HTMLElement>(
        '.drawer-body :is(a[href], button, [tabindex]:not([tabindex="-1"])):not(.drawer-x), .drawer-foot button'))?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return createPortal(
    <div className="drawer-wrap">
      <div className="backdrop" data-testid="backdrop" onClick={onClose} />
      <div ref={panel} className="drawer" role="dialog" aria-modal="true" aria-label={title}>
        <div className="drawer-top">
          <div className="drawer-head">
            <h3>{heading ?? title}</h3>
            <IconButton icon="x" label="Close" className="drawer-x" onClick={onClose} />
          </div>
        </div>
        <Slot.Provider value={slot}>
          <div className="drawer-body">{children}</div>
        </Slot.Provider>
        <div className="drawer-foot" ref={setSlot}>{actions}</div>
      </div>
    </div>,
    document.body,
  );
}
