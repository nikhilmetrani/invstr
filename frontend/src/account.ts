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

const ALL_KEY = "invstr.allAccounts";

/** Whether All accounts was the last choice in the switcher (workspace pages keep showing it). */
export function allAccountsChosen(): boolean {
  try { return localStorage.getItem(ALL_KEY) === "1"; } catch { return false; }
}

export function setAllAccountsChosen(on: boolean): void {
  try { if (on) localStorage.setItem(ALL_KEY, "1"); else localStorage.removeItem(ALL_KEY); } catch { /* storage unavailable */ }
}
