const KEY = "invstr.account";

export function getLastAccount(): number | null {
  try {
    const n = Number(localStorage.getItem(KEY));
    return Number.isInteger(n) && n > 0 ? n : null;
  } catch { return null; }
}

export function setLastAccount(id: number): void {
  try { localStorage.setItem(KEY, String(id)); } catch { /* storage unavailable */ }
}
