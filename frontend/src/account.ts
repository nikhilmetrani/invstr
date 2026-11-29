const KEY = "invstr.account";

export function getLastAccount(): number | null {
  try {
    const n = Number(localStorage.getItem(KEY));
    return Number.isInteger(n) && n > 0 ? n : null;
  } catch { return null; }
}

/** Forgets the last used account if it is `id` (a deleted account). */
export function forgetLastAccount(id: number): void {
  try { if (getLastAccount() === id) localStorage.removeItem(KEY); } catch { /* storage unavailable */ }
}

export function setLastAccount(id: number): void {
  try { localStorage.setItem(KEY, String(id)); } catch { /* storage unavailable */ }
}
