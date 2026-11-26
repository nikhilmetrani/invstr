import { useCallback, useEffect, useState } from "react";

export const SIDE_MIN = 180;
export const SIDE_MAX = 320;
export const SIDE_DEFAULT = 208;
export const SIDE_RAIL = 60;
export const SIDE_STEP = 16;
const KEY = "invstr.sidebar";
const DESKTOP = "(min-width: 1100px)";

export interface SidebarState { width: number; collapsed: boolean }

const clamp = (n: number) => Math.min(SIDE_MAX, Math.max(SIDE_MIN, Math.round(n)));

/** Saved width and collapsed state; anything missing or malformed falls back to the defaults. */
export function readSidebar(): SidebarState {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "null") as { width?: unknown; collapsed?: unknown } | null;
    const w = raw && typeof raw.width === "number" && Number.isFinite(raw.width) ? clamp(raw.width) : SIDE_DEFAULT;
    return { width: w, collapsed: raw?.collapsed === true };
  } catch {
    return { width: SIDE_DEFAULT, collapsed: false };
  }
}

export function useSidebar() {
  const [state, setState] = useState<SidebarState>(readSidebar);
  useEffect(() => {
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* storage unavailable */ }
  }, [state]);
  const setWidth = useCallback((n: number) => setState((s) => ({ ...s, width: clamp(n) })), []);
  const toggle = useCallback(() => setState((s) => ({ ...s, collapsed: !s.collapsed })), []);
  const reset = useCallback(() => setState((s) => ({ ...s, width: SIDE_DEFAULT })), []);
  return { width: state.width, collapsed: state.collapsed, setWidth, toggle, reset };
}

/** True at desktop width (the sidebar is resizable and collapsible there); false without matchMedia (tests). */
export function useDesktop(): boolean {
  const get = () => typeof window.matchMedia === "function" && window.matchMedia(DESKTOP).matches;
  const [on, setOn] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(DESKTOP);
    const h = () => setOn(mq.matches);
    h();
    mq.addEventListener?.("change", h);
    return () => mq.removeEventListener?.("change", h);
  }, []);
  return on;
}

/** True under 700px (phone layout); false without matchMedia (tests). */
export function useNarrow(): boolean {
  const Q = "(max-width: 699.98px)";
  const get = () => typeof window.matchMedia === "function" && window.matchMedia(Q).matches;
  const [on, setOn] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(Q);
    const h = () => setOn(mq.matches);
    mq.addEventListener?.("change", h);
    return () => mq.removeEventListener?.("change", h);
  }, []);
  return on;
}
