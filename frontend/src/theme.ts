import { useSyncExternalStore } from "react";
import { getSettings } from "./api";

export type Theme = "auto" | "light" | "dark";
const KEY = "invstr.theme";
const isTheme = (v: unknown): v is Theme => v === "auto" || v === "light" || v === "dark";

let current: Theme = "auto";
const listeners = new Set<() => void>();

function cached(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    if (isTheme(v)) return v;
  } catch { /* storage unavailable */ }
  return "auto";
}

/** Sets data-theme ("auto" removes it so the media query decides) and caches the choice. */
export function applyTheme(t: Theme): void {
  current = t;
  if (t === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  try { localStorage.setItem(KEY, t); } catch { /* storage unavailable */ }
  listeners.forEach((l) => l());
}

/** Applies the cached theme synchronously (no flash), then the server's setting when it arrives. */
export function initTheme(): void {
  applyTheme(cached());
  getSettings().then((s) => { if (isTheme(s.theme)) applyTheme(s.theme); }).catch(() => {});
}

export function useTheme(): Theme {
  return useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; },
    () => current,
  );
}
