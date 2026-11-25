# Live Replay Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** While a replay runs, its page shows a graph growing day by day across the whole replay period, with live figures, trade markers and latest trades; list rows grow their spark.

**Architecture:** The replay detail endpoint already returns the value line from committed snapshots while running (polled every 2 s). Add a few light fields (`phase`, `trade_count`, `recent_trades`, `trade_marks`), extend `LineChart` with a fixed x domain, a "still to replay" shade, markers and bottom bars, and add a `LiveRun` view to `ReplayRun`.

**Tech Stack:** FastAPI, SQLAlchemy, pytest; React, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-live-replay-design.md`

## Global Constraints
- CLAUDE.md applies. Never commit `docker-compose.yml`; `git add <paths>` only; never `sed -i`.
- Copy exactly: "Still to replay", "Replaying · <d Mon>", "Return so far", "Largest drop so far", "Trades", "✓ Prices fetched", "Replaying day N of M", "Getting prices · N of M <unit>", "The graph starts when the first day is replayed", "Latest trades".
- Busy reads stay light: no buy-and-hold or sides computation while QUEUED/RUNNING.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
- A replay with 0 or 1 replayed days: no crash, empty frame or a single dot.
- STOPPED mid-run: unchanged result view (no live view).
- DAY replay "Replaying day N of M" counts market days; INVESTING the same.
- Polling while the replay finishes: the view switches to the result view without a reload.
- Long replays (36 months, hundreds of fills): markers don't overwhelm (cap or thin to ≤ 200 drawn, newest kept).

---

### Task 1: Live fields on replays

**Files:** Modify `backend/invstr/replays/common.py`, `backend/invstr/paper/replay.py`, `backend/invstr/day/replay.py`; Test `backend/tests/replays/` (add `test_live_fields.py`).

**Interfaces — Produces (JSON on list rows and `GET /api/replays/{id}`):**
- `phase`: `"PRICES"` when the current step text starts with "Getting prices", `"REPLAYING"` for the "Replaying" step, else `null` (also `null` once not busy). Define the step texts as module constants and compute from them in one helper in `common.py`.
- `trade_count: int` — fills so far.
- Details only: `recent_trades: [{date, side, ticker, shares, price, currency, result_pct|null}]` (last 3 fills, newest first; `result_pct` for SELLs = the trade's realised % if available on the trade/position, else null) and, INVESTING only, `trade_marks: [{date, side}]` (all fills in order).

- [ ] Step 1: Failing tests: a running investment replay mid-replay (use the existing replay test helpers to run part of a replay or build snapshots/trades directly) returns `phase == "REPLAYING"`, `series` with the days so far, `trade_count`, `recent_trades` newest first (≤3), `trade_marks`; during the prices step `phase == "PRICES"`; a DONE replay has `phase is None`; a DAY replay has no `trade_marks` key; list rows have `phase` and `trade_count` but not `recent_trades`.
- [ ] Step 2: Run `.uv/bin/uv run pytest tests/replays -q` — FAIL.
- [ ] Step 3: Implement.
- [ ] Step 4: Full backend suite + ruff pass.
- [ ] Step 5: Commit `feat(replays): live fields while a replay runs`.

### Task 2: LineChart options for a growing line

**Files:** Modify `frontend/src/components/LineChart.tsx`, `frontend/src/components/LineChart.test.tsx`.

**Interfaces — Produces (all optional props, existing charts unchanged):**
- `xDomain?: [number, number]` — fixed x range (date ms); points scale into it; x ticks use it.
- `pendingFrom?: number` — shade from this x to the domain end with centered text "Still to replay"; a dot (r 5 plus faint halo) at the last point of the first line.
- `marks?: { x: number; kind: "up" | "down" }[]` — small triangles on the first line's y at x (up = buy, green, below the line; down = sell, red, above); at most 200 drawn (newest kept).
- `bars?: { x: number; n: number }[]` — small bars along the bottom (height ∝ n, max 16px), `var(--soft)`.
- `emptyText?: string` — when given and there are < 2 points but `xDomain` is set, draw the empty frame with this text instead of the `empty` paragraph.

- [ ] Step 1: Failing tests: with xDomain wider than the data the last point's x is left of the plot's right edge; "Still to replay" text renders with pendingFrom; marks render as `data-mark="up|down"` elements (≤200 when given 300); bars render `data-bar`; emptyText frame renders with 0 points and xDomain; charts without the new props render as before (existing tests stay green).
- [ ] Step 2–4: fail, implement, pass (`npm test -- --run`, `npx tsc --noEmit`).
- [ ] Step 5: Commit `feat(chart): fixed range, pending shade, markers and bars`.

### Task 3: Live view on the replay page

**Files:** Create `frontend/src/components/replays/LiveRun.tsx`, `LiveRun.test.tsx`; Modify `ReplayRun.tsx`, `frontend/src/api.ts` (types for the Task 1 fields), `frontend/src/styles.css`.

**Interfaces:**
- Consumes Task 1 fields and Task 2 props.
- `LiveRun({ replay })` replaces the progress block in `ReplayRun` while `BUSY.has(status)`: header line with pulsing dot (`prefers-reduced-motion`: no animation) "Replaying · <last series date>" and value so far (`end_value_cad`), "Return so far" (`gain_cad` and `return_pct`), "Largest drop so far" (`largest_drop_pct`), "Trades" (`trade_count`); thin progress bar (`progress`); steps per `phase` ("✓ Prices fetched" + "Replaying day {step_done} of {step_total}" + `timing`; or "Getting prices · {step_done} of {step_total} <unit from message>"; QUEUED: "Waiting to start"); the chart (`LineChart` with `xDomain=[start,end]`, `pendingFrom` = last series date, `marks` from `trade_marks` for INVESTING, `bars` from `days` for DAY, `emptyText="The graph starts when the first day is replayed"`, y = return %); "Latest trades" list from `recent_trades` (hidden when empty). Stop button stays where it is today.
- When status leaves BUSY the existing result view renders (no reload needed; same query).

- [ ] Step 1: Failing tests (mocked API): running INVESTING replay renders the KPIs, "Replaying day 74 of 126", the chart with "Still to replay", 3 latest trades; PRICES phase renders the empty frame text and "Getting prices · 340 of 580 stocks"; DAY replay renders bars; switching the mocked data to DONE shows the normal result view and no "Still to replay".
- [ ] Step 2–4: fail, implement, pass (`npm test -- --run`, tsc).
- [ ] Step 5: Commit `feat(replays): live graph while a replay runs`.

### Task 4: Growing list rows and docs

**Files:** Modify `frontend/src/components/replays/ReplayList.tsx` (+ its test or `Replays` page test), `docs/replays.md`, `CLAUDE.md` (Replays bullet: one clause).

- Running rows with `phase === "REPLAYING"`: pulsing dot, name, "· day {step_done} of {step_total}", the `Spark` drawn over the full width with the not-yet-replayed share (`1 - step_done/step_total`) shaded on the right, and the return so far; Stop button kept. PRICES phase and QUEUED: today's row unchanged.
- [ ] Step 1: Failing test for the replaying row (day text, spark, return so far, Stop) and the unchanged prices row.
- [ ] Step 2–4: fail, implement, pass.
- [ ] Step 5: Docs: docs/replays.md gets a short "Watching a replay run" paragraph; CLAUDE.md Replays bullet notes the live view and the new fields. Commit `feat(replays): growing list rows; docs`.
