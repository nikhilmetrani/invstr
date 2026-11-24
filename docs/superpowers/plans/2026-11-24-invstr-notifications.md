# Notifications flyout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Home "Needs attention" strings with computed, grouped, actionable, dismissable notifications shown in a sidebar flyout (phone: the status sheet), and stop false "missed" days.

**Architecture:** A pure builder in `backend/invstr/services/notifications.py` turns the latest run attempt per day into notification dicts with stable keys; `status_view` returns active and dismissed ones (dismissed keys live in `settings`). The frontend renders them in a `Notifications` list used by a bell flyout (desktop) and the status Drawer (phone).

**Tech Stack:** FastAPI, SQLAlchemy, pytest; React, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-notifications-design.md`

## Global Constraints
- CLAUDE.md applies. No migration. Never commit `docker-compose.yml`; `git add <paths>` only.
- Copy in sentence case, plain words, exactly as the spec's table.
- Dates in titles as "18 Nov" / ranges "18–19 Nov" (en dash; "30 Nov–2 Dec" across months).
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
- Fresh install (no runs): only the latest completed session may be "missed", and only if a non-REPLAY account exists with cash; REPLAY cash entries never count.
- A dismissed key whose problem grows (another missed day) must show again (new key).
- "Retry now" / "Catch up now" never offered for a day `days_to_run` wouldn't run.
- Dismiss/restore with unknown or stale keys: 200, pruned, no error.
- Home without any held stock for a "history" item: the item has no action (not a broken link).

---

### Task 1: Notification builder

**Files:**
- Create: `backend/invstr/services/notifications.py`
- Modify: `backend/invstr/engine/daily_run.py` (export the message constants/parsers), `backend/invstr/services/status.py` (`recording_since`)
- Test: `backend/tests/test_notifications.py`

**Interfaces:**
- Produces: `build_notifications(runs: dict[date, Run], latest: date | None, since: date | None, *, holders: dict[str, list[tuple[int, str, int]]], retriable: set[date]) -> list[dict]` — pure. `holders` maps ticker → [(account_id, account_name, symbol_id)] for non-REPLAY OPEN positions; `retriable` = days `days_to_run` would run now.
- Each dict: `{"key": str, "tone": "bad"|"warn"|"info", "title": str, "detail": str, "tickers": list[str], "actions": [{"kind": "run", "label": str} | {"kind": "link", "label": str, "to": str}]}` (`tickers` is the full list for "Which stocks?", else `[]`).
- Produces: `notifications_for(s: Session, now: datetime) -> list[dict]` — loads runs (`latest_runs`), `latest_completed_session(now)`, `recording_since`, holders and `retriable = set(days_to_run(s, now))`, calls the builder.
- In `daily_run.py`: `HISTORY_CHANGED = "price history changed for {} — check position"` used by `run_day`; `run_issues(message: str) -> tuple[date | None, list[str]]` returns (stale FX rate date, changed tickers) parsed from a run message.
- `recording_since(s, runs) -> date | None`: `min(runs)` if runs; else the latest completed session is not known here, so return `min` cash entry date over accounts whose `kind != "REPLAY"` (callers clamp: days before `latest` are never missed when there are no runs — the builder flags only `latest` in that case).

- [ ] **Step 1: Write failing tests** in `tests/test_notifications.py` (build `Run` objects in memory; use `run_days` for dates; latest = Fri 2026-11-20 unless stated):
  - `test_missed_days_group_into_one_item`: since=Mon 16 Nov, no runs for 16–20 Nov → one item, key `missed:2026-11-16:2026-11-20`, tone bad, title `Prices weren't updated for 16–20 Nov`, detail starts `5 market days were skipped`; with 16–20 in `retriable` the action is `{"kind":"run","label":"Catch up now"}`.
  - `test_missed_gap_split_by_a_run`: runs OK on 18 Nov only → two items (16–17, 19–20); a single day reads `Prices weren't updated for 19 Nov` and `1 market day was skipped`.
  - `test_days_before_since_never_missed`: since=19 Nov → only `19–20 Nov`.
  - `test_no_runs_only_latest_session_missed`: runs={}, since=2024-10-23 → only `missed:2026-11-20:2026-11-20`.
  - `test_missed_without_retry_has_no_action`: range not in `retriable` → `actions == []`.
  - `test_failed_run`: FAILED on 19 Nov message "ConnectionError: boom" → key `failed:2026-11-19`, title `Couldn't update prices for 19 Nov`, detail `ConnectionError: boom`, action `Retry now` when retriable.
  - `test_missing_prices`: PARTIAL 20 Nov, missing ["NVDA","ANT","QQQ","X"] → key `missing:2026-11-20:ANT,NVDA,QQQ,X`, title `No price for ANT, NVDA and 2 more on 20 Nov`, tickers sorted, actions `Retry now` then `{"kind":"run"…}` only when retriable; with ≤2 tickers the title lists them all ("No price for ANT and NVDA on 20 Nov").
  - `test_stuck_ticker`: ANT missing on 18, 19, 20 Nov (latest attempts) → key `stuck:ANT:2026-11-18`, title `ANT has had no price for 3 days`, action link `Open watchlists` → `/watchlists`; only 2 days → no stuck item.
  - `test_stale_fx_and_history_from_message`: PARTIAL message built with `STALE_FX` and `HISTORY_CHANGED` for SHOP; holders {"SHOP": [(1,"TFSA",7)]} → `fx:2026-11-20` titled `The USD/CAD rate is from 18 Nov`, and `history:2026-11-20:SHOP` titled `SHOP's price history changed` with link `Open SHOP in TFSA` → `/a/1#holding-7`; no holders → no actions.
  - `test_auto_trade_notes_not_parsed_as_problems`: an OK run whose message holds only auto-trade notes → no items.
  - `test_late_run_info`: OK late=True → key `late:2026-11-20`, tone info, title `20 Nov was processed late`, detail `Nothing to do.`, no actions; a FAILED late run gives only the failed item.
  - `test_order`: bad before warn before info; newer day first within a tone.
  - `test_recording_since_ignores_replay_accounts` (DB test with the `session` fixture used by other service tests): REPLAY account cash dated 2024 and an INVESTING account cash 2026-11-22, no runs → 2026-11-22; with runs → min run date.
- [ ] **Step 2:** Run `.uv/bin/uv run pytest tests/test_notifications.py -q` — FAIL (module missing).
- [ ] **Step 3:** Implement. Only the last `PROBLEM_RUN_DAYS` (10) run days up to `latest` are considered; streak for "stuck" counts back from the newest run day with an attempt. Remove `problems_for` and its callers' use (Task 2 rewires callers; keep it until then only if Task 2's tests need it — delete it in Task 2).
- [ ] **Step 4:** Tests pass; `.uv/bin/uv run ruff check .` clean.
- [ ] **Step 5:** Commit `feat(notifications): build grouped, actionable notifications from runs`.

### Task 2: Dismissals, API and MCP

**Files:**
- Modify: `backend/invstr/services/status.py`, `backend/invstr/api/routes_dashboard.py`, `backend/invstr/mcp/read_tools.py` (docstring), `backend/tests/api/test_api.py`, `backend/tests/mcp/test_read_tools.py`
- Create: `backend/invstr/api/routes_notifications.py` (register in the app like the other routers), `backend/tests/api/test_notifications_api.py`

**Interfaces:**
- Consumes: `notifications_for(s, now)`.
- `status_view` returns `notifications` (active, not dismissed) and `dismissed` (active, dismissed) instead of `problems`. Dashboard drops `problems`.
- `POST /api/notifications/dismiss` and `POST /api/notifications/restore`, body `{"keys": [str]}` (1–50 keys) → returns the new `{"notifications", "dismissed"}`. Stored in `SettingKV` key `dismissed_notifications` as a JSON list; each write keeps only keys that are currently active.

- [ ] **Step 1: Failing tests** in `test_notifications_api.py`: dismiss moves an item from `notifications` to `dismissed` in `GET /api/status`; restore moves it back; unknown key → 200 and not stored; a grown missed range (new key) shows again after dismissing the old one; 0 keys → 422. Update `test_api.py` tests at lines ~246, 652, 809–880, 1219 to assert on `/api/status` `notifications` keys/titles instead of dashboard `problems` (e.g. the fresh-install test expects key `missed:2026-11-20:2026-11-20`; the "app started Monday" test now adds a Run on 16 Nov to set `since` and expects `missed:2026-11-17:2026-11-20`). MCP test asserts `"notifications" in out`.
- [ ] **Step 2:** Run them — FAIL.
- [ ] **Step 3:** Implement; delete `problems_for`.
- [ ] **Step 4:** Full backend suite `.uv/bin/uv run pytest -q` and ruff pass.
- [ ] **Step 5:** Commit `feat(notifications): dismiss and restore, status returns notifications`.

### Task 3: Bell, flyout and phone sheet

**Files:**
- Create: `frontend/src/components/Notifications.tsx`, `frontend/src/components/Notifications.test.tsx`
- Modify: `frontend/src/api.ts` (types `Notice`, `NoticeAction`; `AppStatus.notifications`, `AppStatus.dismissed`; drop `problems` from `AppStatus` and `Dashboard`; `dismissNotices(keys)`, `restoreNotices(keys)`), `frontend/src/components/Status.tsx`, `frontend/src/components/Shell.tsx`, `frontend/src/pages/Home.tsx`, `frontend/src/components/HoldingsList.tsx`, `frontend/src/styles.css`, existing tests that mention `problems` (`Status.test.tsx`, `Shell.test.tsx`, `Home.test.tsx`)

**Interfaces:**
- `NoticeList({ status, run, onNavigate, dismissAll }: …)`: rows per spec §5; "run" actions call the shared `startRun` mutation (disabled while `status.running`, label "Updating…"); "link" actions are `<Link>`s that call `onNavigate` (closes the flyout); "Which stocks?" toggles the full `tickers` line; × calls dismiss for that key; footer "N dismissed · show"/"hide" lists dismissed with a Restore button each; empty state "All caught up" + "Prices updated <day(last_run.market_date)>" when there is an OK last run. `dismissAll` shows a "Dismiss all" header button.
- `NoticeBell()`: in the sidebar header next to `AccountSwitcher` (desktop only, the phone top bar keeps the pill); `aria-label="Notifications"`, `aria-expanded`; badge = `notifications.length` (hidden at 0); flyout `role="dialog"` closes on Escape, outside click and navigation.
- `statusLines`: the problems line becomes `{tone: worst tone of notifications ("bad"→bad, else warn), text: "N to check"}` (none at 0, info-only items count but give tone warn); in `StatusBlock` it's a button that opens the bell's flyout (share open state via a small context or a custom event — implementer's choice; test the behaviour). `StatusPill` shows `Check N` when there are notifications; its Drawer body = status lines, Run now, then `NoticeList` with `dismissAll`.
- Home: remove the "Needs attention" banner; `HoldingsList` rows get `id={"holding-" + symbol_id}`; Home, on load and on hash change, scrolls `#holding-<id>` into view and adds class `flash` for 2s.

- [ ] **Step 1: Failing tests** (`Notifications.test.tsx`, mocked api): renders title/detail/actions in order; × calls `dismissNotices(["key"])`; "Run now"/"Catch up now" calls `startRun`; "Which stocks?" reveals all tickers; empty state; dismissed footer + Restore calls `restoreNotices`; bell badge count and hidden at 0; Escape closes the flyout; `statusLines` gives "3 to check" with tone bad when any is bad. Home test: no "Needs attention".
- [ ] **Step 2:** `npm test -- --run` — FAIL.
- [ ] **Step 3:** Implement (styles following the mockup and existing tokens; flyout max-height 70vh, scrolls).
- [ ] **Step 4:** `npm test -- --run` and `npx tsc --noEmit` pass.
- [ ] **Step 5:** Commit `feat(ui): notifications bell, flyout and phone sheet`.

### Task 4: Chart date labels and docs

**Files:**
- Modify: `frontend/src/components/LineChart.tsx` (`xTicks`), `frontend/src/components/LineChart.test.tsx`, `CLAUDE.md`, `docs/claude-desktop.md`

- [ ] **Step 1: Failing test**: a date chart with points on 20, 21(no), 23, 24 Nov renders x labels without duplicates; a 2-point chart shows exactly its two dates.
- [ ] **Step 2:** Run — FAIL.
- [ ] **Step 3:** For date spans under 45 days, pass the data's x values to `xTicks` and choose up to 5 of them evenly by index (always first and last), then drop labels whose text equals the previous one.
- [ ] **Step 4:** Tests pass; tsc clean.
- [ ] **Step 5:** Docs: CLAUDE.md gets a short "Notifications" bullet (builder in `services/notifications.py`, keys, dismissals in `settings`, `/api/status` returns them, endpoints) and `get_status` wording in docs/claude-desktop.md. Commit `fix(chart): no repeated dates on short ranges; docs for notifications`.
