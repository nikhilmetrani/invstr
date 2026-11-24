# invstr: notifications flyout — design

Status: drafted 2026-11-24 from a conversation with the owner; mockup approved ("ok")
(`.superpowers/brainstorm/84458-1795564432/content/notifications.html`, local, git-ignored).

## 1. Intent
The Home "Needs attention" box showed lines like "missed: 2026-11-11 not processed yet", one per
day. They were false: `recording_since` took the earliest cash entry of any account, including
hidden REPLAY accounts whose starting deposits are backdated (2024), so every run day before the
first real run was "missed", and catch-up never processes days before the first run, so they
never cleared. The owner asked to fix them, make them "dismissable", "suggest clear action where
applicable", and move them "into a notification flyout".

## 2. Goals, non-goals, anti-goals
Goals
- No false "missed" days: only run days on or after the first run's market date count.
- Problems become notifications: plain title, one-line detail, a tone (bad / warn / info) and
  at most two actions; consecutive missed days are one item.
- A bell with a count badge at the top of the desktop sidebar opens a flyout; the sidebar status
  shows "N to check" which opens the same flyout. On phones the status pill shows the count
  ("Check 4") and opens a bottom sheet (the existing Drawer) with the status and the list.
- Dismiss per item (×) and "Dismiss all" (phone sheet and flyout), stored in the app (same on
  every device); "N dismissed · show" lists dismissed items with Restore.
- Fixed problems disappear by themselves (they are computed from runs, never stored).
- The Home banner is removed.
- Short-range charts don't repeat x-axis dates (Home showed "Nov 22" twice).

Non-goals
- Live state (IBKR connection, "Updating prices…") stays in the sidebar status, not as
  notifications. Holding-plan items stay on Home (they belong to an account).
- Push, email or sound alerts.

Anti-goals
- A dismissed item hiding a new problem: a dismissal is tied to the item's exact content, so a
  changed problem (another missed day, more missing stocks) shows again.
- An action that silently does nothing: "Catch up now" / "Retry now" are offered only when the
  daily catch-up would actually re-run that day.

## 3. Notifications (within the last 10 run days up to the latest completed session)
Each has a stable `key` built from its content.

| Case | Tone | Title (example) | Detail | Actions | Key |
|---|---|---|---|---|---|
| Run days with no attempt, on/after first run, grouped into consecutive ranges | bad | Prices weren't updated for 18–19 Nov | "2 market days were skipped while the app was off. Signals and stops for those days haven't run." | Catch up now (only if the range is after the newest OK/PARTIAL day) | `missed:<first>:<last>` |
| Latest attempt FAILED | bad | Couldn't update prices for 22 Nov | the run message | Retry now | `failed:<date>` |
| PARTIAL with missing symbols | warn | No price for ANT, NVDA and 2 more on 23 Nov | "Those stocks weren't checked for signals or stops that day." + "It retries on its own." when retriable | Retry now (if retriable), Which stocks? (expands the full list) | `missing:<date>:<sorted tickers>` |
| A ticker missing on its latest 3+ consecutive run days | warn | ANT has had no price for 3 days | "It may be delisted or renamed." | Open watchlists (`/watchlists`) | `stuck:<ticker>:<first day of streak>` |
| Stale FX | warn | The USD/CAD rate is from 21 Nov | "Trades that day used that rate." | Retry now (if retriable) | `fx:<date>` |
| Price history changed for a held stock | warn | SHOP's price history changed | "Past prices were revised (often a split). Check that your SHOP shares and stop still look right." | Open SHOP in <account> per non-REPLAY account holding it (max 3), to `/a/<id>#holding-<symbol_id>` | `history:<date>:<ticker>` |
| Late run (status not FAILED) | info | 24 Nov was processed late | "Nothing to do." | none | `late:<date>` |

- When a "stuck" item covers a ticker, the per-day "missing" items still list it (they are about
  days); the stuck item is about the stock. *(Claude's call.)*
- "Retriable" = the day the daily catch-up would run again now: PARTIAL within the last 5 run
  days (`PARTIAL_RETRY_DAYS`), FAILED days, or missed days after the newest OK/PARTIAL day.
  *(Claude's call.)*
- Order: bad first, then warn, then info; newest day first within a tone. *(Claude's call.)*
- Stale FX and changed-history problems are read from the run message, using the same constants
  that write it (no migration). *(Claude's call.)*

## 4. Dismissals
- Stored in `settings` under `dismissed_notifications` (JSON list of keys).
- `POST /api/notifications/dismiss {keys}` and `POST /api/notifications/restore {keys}`; each
  write prunes keys that are no longer active.
- `GET /api/status` (polled by the sidebar) returns `notifications` (active, not dismissed) and
  `dismissed` (active, dismissed), replacing `problems`. The dashboard drops `problems`.
- MCP `get_status` returns the same; its docstring says notifications.

## 5. UI
As the mockup: bell (`Icon` "bell") with badge in the sidebar header; flyout 380px wide, anchored
beside the bell, closes on Escape / outside click; each row: tone dot, title, detail, action
buttons (primary first), × dismiss; footer "N dismissed · show" toggling a dismissed list with
Restore; empty state "All caught up" with "Prices updated <date>". Phone: pill "Check N" /
"OK"; the Drawer shows status lines, Run now, then the list with "Dismiss all". Home scrolls to
and highlights `#holding-<symbol_id>`.

## 6. Constraints
CLAUDE.md applies; no migration; copy in sentence case, plain words; update CLAUDE.md and
docs/claude-desktop.md where `problems` is mentioned.
