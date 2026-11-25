# Morning Scan Visibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Investing accounts show whether the morning scan ran and what it picked: a Home strip, a picks drawer, a notification when it didn't run, and a history on Activity.

**Architecture:** A service `backend/invstr/services/scan_view.py` derives a day's scan state per account from `DayScan` rows, `DayEvent` SCAN/DATA events and live signals; routes expose it; a retry endpoint re-runs `run_scan`; the notifications builder adds a scan item; the frontend renders a strip, a Drawer and an Activity list.

**Tech Stack:** FastAPI, SQLAlchemy, pytest; React, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-25-invstr-scan-visibility-design.md`

## Global Constraints
- CLAUDE.md applies. No migration. Never commit `docker-compose.yml`; `git add <paths>` only; never `git stash` or `sed -i`.
- Copy exactly as the spec §2.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
- A market holiday in one market only (e.g. US Thanksgiving, Canada open): only the open market counts.
- An account with the scan on but no active strategy (not in `scanning_accounts`): strip says the scan doesn't run for it ("Morning scan is on, but no active strategy uses it").
- Before the daily run, the Today column says "Checked at the close", never "No signal".
- REPLAY accounts never appear; DAY accounts are not affected.
- Retry while a scan or the live loop holds DAY_LOCK: 409 with the busy text, nothing written.

---

### Task 1: Scan view service and endpoints

**Files:** Create `backend/invstr/services/scan_view.py`, `backend/invstr/api/routes_scans.py` (register like other routers); Modify `backend/invstr/day/scan.py` (export the unavailable-market text as a constant used by `run_scan`); Test `backend/tests/api/test_scans_api.py`.

**Interfaces — Produces:**
- `account_scan(s, account_id, day, now) -> dict`: `{date, state: "OFF"|"IDLE"|"CLOSED"|"WAITING"|"RAN"|"FAILED"|"NOT_RUN", scanned_at: iso|null, sources: [str], markets: [str], top_n, failed: [{market, reason}], picks: [{market, rank, symbol_id, ticker, gap_pct, rel_volume, today: "BUY"|"HOLDING"|"NONE"|"PENDING", strategies: [str]}], buy_signals: int}` ("IDLE" = scan on but the account isn't in `scanning_accounts`).
- `scan_history(s, account_id, today, days=30) -> list[dict]`: per market day (newest first) `{date, state, count, sources, buy_signals, failed}`.
- `GET /api/accounts/{id}/scan?date=YYYY-MM-DD` (default today) → `account_scan`; `GET /api/accounts/{id}/scans` → history; `POST /api/scans/retry` → 202 started | 409 busy | 422 market closed.
- [ ] Step 1: Failing tests for each state (OFF, IDLE, CLOSED, WAITING, RAN incl. partial with a failed market, FAILED, NOT_RUN after 10:30), the account's top-N picks only, today tags (BUY with strategy names, HOLDING, NONE after the run, PENDING before), history order/contents, retry 409 when DAY_LOCK is held and 422 outside hours (inject a fake source; never contact a real one), REPLAY accounts 404.
- [ ] Step 2–4: fail, implement, full backend suite + ruff pass.
- [ ] Step 5: Commit `feat(scan): scan status per account, history and retry`.

### Task 2: Scan notification

**Files:** Modify `backend/invstr/services/notifications.py`, its tests; `frontend` none.

- Item when, for today, any scanning account's needed market is FAILED or NOT_RUN: key `scan:<date>:<sorted markets>`, tone warn, title "Morning scan didn't run today", detail "<reason>. Accounts that use the scan buy from their watchlists only today.", action `{"kind": "scan", "label": "Try again"}` while the market is open, else none.
- [ ] Steps: failing tests (failed event → item with action; after close → no action; ran → no item; not needed → no item), implement, suites, commit `feat(scan): notify when the morning scan didn't run`.

### Task 3: Home strip and picks drawer

**Files:** Create `frontend/src/components/ScanStrip.tsx`, `ScanPicks.tsx` (+ tests); Modify `frontend/src/api.ts`, `frontend/src/pages/Home.tsx`, `frontend/src/components/Notifications.tsx` (action kind "scan" → POST retry, refresh status and scan queries), `frontend/src/styles.css`.

- Strip per spec §2 at the top of Home's Signals column (INVESTING accounts); "Settings" opens Home's existing settings drawer; "Try again" posts retry; "See all picks" opens `ScanPicks` in `Drawer`. Query `["scan", accountId, date]`, refetch every 60 s on market days until RAN/FAILED and after the close once.
- [ ] Steps: failing tests for each state's copy, chips (green/outlined, +N more), drawer tables and Today labels, notification "Try again" calls retry; implement; suite + tsc; commit `feat(scan): morning scan strip and picks on Home`.

### Task 4: Activity history and docs

**Files:** Modify `frontend/src/pages/Activity.tsx` (+ test), `docs/day-trading.md` or a short note in `CLAUDE.md` (Accounts choose their stocks bullet: scan view endpoints), `docs/claude-desktop.md` only if an MCP tool changes (none planned).

- "Morning scans" section on Activity for accounts with the scan on: rows per spec §2; "See picks" opens `ScanPicks` for that date.
- [ ] Steps: failing test; implement; suite + tsc; docs; commit `feat(scan): scan history on Activity; docs`.
