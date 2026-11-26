import { useEffect, useRef, type RefObject } from "react";

/** Closing rules shared by every popover: a pointer press outside the anchors, Escape anywhere in the
 *  document (the press does not reach a parent drawer), and focus moving outside the anchors.
 *  `anchors` are the trigger and the popover (or one element holding both). `onClose(refocus)` asks
 *  for focus back on the trigger after Escape. */
export function usePopover(open: boolean, onClose: (refocus: boolean) => void, anchors: RefObject<HTMLElement | null>[]) {
  const close = useRef(onClose);
  close.current = onClose;
  const refs = useRef(anchors);
  refs.current = anchors;
  useEffect(() => {
    if (!open) return;
    const inside = (t: EventTarget | null) => t instanceof Node && refs.current.some((r) => r.current?.contains(t));
    const down = (e: Event) => { if (!inside(e.target)) close.current(false); };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      close.current(true);
    };
    document.addEventListener("pointerdown", down, true);
    document.addEventListener("focusin", down);
    document.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("pointerdown", down, true);
      document.removeEventListener("focusin", down);
      document.removeEventListener("keydown", key, true);
    };
  }, [open]);
}
