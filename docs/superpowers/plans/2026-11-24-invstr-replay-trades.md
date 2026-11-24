# Replay trades view Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace an open replay's month or day text drill-down with a Trades section of three tabs, Summary, Table and Timeline, built on a new per-position endpoint.

**Architecture:**
- **Backend:** `common.replay_positions(s, rep)` groups the replay account's trades by `position_id` into position rows. `GET /api/replays/{id}/positions` serves them.
- **Frontend:** `components/replays/trades/` holds a `ReplayTradesSection` with three tabs and a shared filter state. Summary and Table are plain React and CSS; Timeline is a hand-drawn SVG in the `LineChart` style. `ReplayRun` swaps its use of `ReplayTrades` for the new section.

**Tech Stack:** FastAPI, SQLAlchemy 2, pytest; React 19, TanStack Query, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-replay-trades-design.md`. Mockup: `.superpowers/brainstorm/69237-1795537097/content/trades-combined.html` (local). Summary becomes a tab, as the owner asked.

## Global Constraints

- Use the app's look: 14px body, 12px `.small`, serif `.big`, `theme.css` tokens (`--up`, `--dn`, `--mute`, `--line`, `--soft`, `--panel`), the existing `.tabs`, `.seg`, `.cmp-table` and pill styles. No chart library.
- Copy in sentence case. Exact strings:
  - heading "Trades";
  - tabs "Summary", "Table", "Timeline";
  - segment "All N", "Winners N", "Losers N", "Still open N";
  - picker "Stock: any";
  - figures "Closed trades", "Winners", "Losers", "Average hold", "Ended by stop", "Still open";
  - "Result by stock", "Best trades", "Worst trades", "Show all N";
  - empty "No trades in this replay.".
- Money is decimal strings from the API. The frontend formats with `format.ts` and only does arithmetic for bar sizes.
- Backend: Decimal money (`cash()`, `px()`, `qty_str`). CAD = trade-currency amount × the trade's `fx_rate`. Replay data stays out of live views.
- Never commit `docker-compose.yml`; use `git add <paths>`. Commit trailer per your attribution instructions.
- Commands:
  - backend `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`;
  - frontend `cd frontend && npm test -- --run`, `npx tsc --noEmit` and `npm run build`.

## Review Focus

1. **USD stocks.** A USD position's result in C$ uses each sell's `fx_rate`. A USD position still open uses the last USD/CAD rate on or before the replay's last day. The Table shows its prices as US$. Test in Task 1.
2. **Partial sells and adds.** A position with 2 buys and 2 sells is one row: summed result, weighted average prices, the last sell's exit reason, grouped under the first buy's month. Test in Task 1.
3. **Totals that add up.** Each month heading's result equals the sum of its rows. The Summary's winners plus losers equals closed trades. Test in Task 2.
4. **Stopped replay with an open position and no later bar.** The open position is valued at the last close on or before the last replayed day; with no price at all, it gives `result_cad: null` and shows "—", without crashing. Tests in Tasks 1 and 2.
5. **Many stocks.** A broader-list replay with more than 20 stocks shows the top 5 and bottom 5 in "Result by stock", and 20 lanes in the Timeline, each with "Show all N". Tests in Tasks 2 and 3.

---

### Task 1: Positions endpoint

**Files:**
- Modify: `backend/invstr/replays/common.py` (add `replay_positions`)
- Modify: `backend/invstr/services/replays.py` (export `replay_positions_view(s, replay_id)`), `backend/invstr/api/routes_replays.py` (`GET /{replay_id}/positions`)
- Modify: `frontend/src/api.ts` (`ReplayPosition` type, `getReplayPositions(id)`)
- Test: `backend/tests/replays/test_positions.py` (new), `backend/tests/api/test_replays_api.py` (one route test)

**Interfaces:**
- `replay_positions(s: Session, rep: DayReplay) -> list[dict]`, ordered by first buy time then position id. Each row has:
```
{position_id, symbol_id, ticker, currency, open: bool,
 bought_at (ISO, Toronto-local for day replays as trade_row does), bought_date "YYYY-MM-DD",
 sold_at | None, sold_date | None, group: "YYYY-MM" (INVESTING) | "YYYY-MM-DD" (DAY),
 held_days: int, held_minutes: int | None (DAY only),
 shares: str (total bought, qty_str), buy_price: str (share-weighted avg, px), sell_price: str | None,
 cost_cad: str, result_cad: str | None, result_pct: str | None (2 dp), exit: "SIGNAL"|"STOP"|"RULE"|"LIMIT"|"MANUAL"|…|"OPEN"}
```
- **Closed positions:**
  - `result_cad` = Σ over sells of `realized_pnl × fx_rate`, quantized with `cash()`;
  - `held_days` = sold_date − bought_date;
  - `exit` = the last sell's `reason`.
- **Open positions** (still holding shares after the replay's last day):
  - the mark is the last close on or before `rep.end`. Investment replays use `last_close_on_or_before` (`data/store.py`). Day replays use the last `IntradayBar` close on or before the end of `rep.end`, else the `DayDailyBar` close;
  - `result_cad` = (mark × open shares − cost of the open shares) × the USD/CAD rate from `fx_on_or_before(s, rep.end)` (1 for CAD), plus the realized part of any partial sells;
  - with no mark, `result_cad` and `result_pct` are None;
  - `held_days` = rep.end − bought_date, and `exit` = "OPEN".
- **Both:** `cost_cad` = Σ over buys of `shares × price × fx_rate` (no commission). `result_pct` = result_cad ÷ cost_cad × 100.
- **Route:** `GET /api/replays/{id}/positions` returns the list, or 404 for an unknown id.
- **Frontend:** `getReplayPositions(id): Promise<ReplayPosition[]>`, with the matching TS interface.

- [ ] **Step 1: Write the failing tests** in `test_positions.py`. Build a REPLAY account with Position and Trade rows directly, using the existing fixtures in `tests/replays/test_common.py` or `tests/paper` as the pattern. Tests:
  - `test_closed_cad_position`: one buy of 10 at 100 and one sell of 10 at 110 with `realized_pnl` 100. Expect `result_cad == "100.00"`, `result_pct == "10.00"`, `exit == "SIGNAL"`, `held_days` equal to the date gap, and `open is False`.
  - `test_usd_position_uses_fx`: a USD sell with `realized_pnl` 50 and `fx_rate` 1.40 gives `result_cad == "70.00"`.
  - `test_adds_and_partial_sells_one_row`: buys of 10 @ 100 (May 30) and 10 @ 110 (Jun 2), sells of 10 (STOP last). Expect one row with shares "20.0000", `buy_price == "105.00"` (or the `px` form), group "2026-05", and exit "STOP".
  - `test_open_position_marked_at_last_close`: no sell, and a bar close of 120 on `rep.end`. Expect `open True`, `exit "OPEN"`, and the result computed from 120.
  - `test_open_position_without_price`: no bar. Expect `result_cad is None` and no exception.
  - `test_rebuy_is_new_row`: two positions of the same stock give two rows.
  - In `test_replays_api.py`, `test_positions_route`: 200 with a list for a started replay, and 404 for id 999.
- [ ] **Step 2:** Run `cd backend && .uv/bin/uv run pytest tests/replays/test_positions.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement `replay_positions`, the service and the route, then the `api.ts` type and function.
- [ ] **Step 4:** Run the full backend suite, ruff and `npx tsc --noEmit`. Expected: all pass. Commit with `feat(replays): positions of a replay`.

---

### Task 2: Trades section with the Summary and Table tabs

**Files:**
- Create: `frontend/src/components/replays/trades/ReplayTradesSection.tsx`, `Summary.tsx`, `TradesTable.tsx`, `tradeStats.ts`
- Create the tests: `frontend/src/components/replays/trades/tradeStats.test.ts`, `ReplayTradesSection.test.tsx`
- Modify: `frontend/src/components/replays/ReplayRun.tsx`: render `<ReplayTradesSection replay={r} />` in place of the current `ReplayTrades` drill-down. Delete `ReplayTrades.tsx` and its tests if nothing else imports it; move any still-useful assertions over.
- Modify: `frontend/src/styles.css` (`.tr-*` classes)

**Interfaces:**
- **`tradeStats.ts` (pure functions):**
```ts
export type Seg = "ALL" | "WIN" | "LOSS" | "OPEN";
export interface Filter { seg: Seg; symbolId: number | null }
export function applyFilter(rows: ReplayPosition[], f: Filter): ReplayPosition[]
  // WIN: closed && result_cad > 0; LOSS: closed && result_cad <= 0; OPEN: open
export function counts(rows: ReplayPosition[]): { all: number; win: number; loss: number; open: number }
export function summary(rows: ReplayPosition[]): { closed: number; winners: number; losers: number;
  avgHoldDays: number | null; avgHoldMinutes: number | null; stopped: number; open: number }
export function byStock(rows: ReplayPosition[]): { symbolId: number; ticker: string; resultCad: number }[]  // sorted desc, includes open results
export function bestWorst(rows: ReplayPosition[], n = 3): { best: ReplayPosition[]; worst: ReplayPosition[] }  // closed only
export function groups(rows: ReplayPosition[]): { key: string; rows: ReplayPosition[]; resultCad: number }[]  // chronological
```
- **`ReplayTradesSection({ replay }: { replay: ReplayRow })`:**
  - fetches `getReplayPositions(replay.id)` with key `["replays","positions",replay.id]`, only once the replay is not QUEUED or RUNNING;
  - heading "Trades", then `.tabs` "Summary" (default), "Table" and "Timeline" (Timeline renders a placeholder until Task 3);
  - holds the `Filter` state (shared by Table and Timeline);
  - shows "No trades in this replay." when there are no rows.
- **`Summary`:**
  - the six figures in `.big`, with average hold in days (investment) or minutes (day);
  - "Result by stock": horizontal bars from a centre zero line, `--up` or `--dn`, with the C$ value via `format.ts`. It shows the top 5 and bottom 5 by result when there are more than 10 stocks, with a "Show all N" button;
  - clicking a stock calls `onPickStock(symbolId)`, which sets `{seg:"ALL", symbolId}` and switches to the Table tab;
  - "Best trades" and "Worst trades": 3 each, with a red "Stop" pill when `exit === "STOP"`.
- **`TradesTable`:**
  - a `.seg` with the counts and a `<select>` "Stock: any" plus the stocks;
  - columns: Stock (with a "USD" tag), Bought, Sold ("still open"), Held, Shares, Buy, Sell, Result (C$ and %), a result bar scaled to the largest absolute `result_cad` (faint when open), and Exit (a pill in sentence case, red for Stop);
  - group rows per `groups()` show the period ("May 2026" for months, or `day()` for days), "N positions" and the summed result;
  - clicking a column heading sorts by it, and then the group rows are hidden; clicking it again reverses the order;
  - Held shows "N d" (investment) or "N min" (day).

- [ ] **Step 1: Write failing tests:**
  - `tradeStats.test.ts`:
    - `filters by segment and stock`;
    - `counts add up` (win + loss = closed);
    - `summary averages hold and counts stops`;
    - `groups sum to their rows`;
    - `byStock sorted with open results included`;
    - `bestWorst skips open`.
  - `ReplayTradesSection.test.tsx`, stubbing fetch for `/api/replays/1/positions`:
    - `Summary is the first tab and shows the figures`;
    - `clicking a stock in Summary opens Table filtered to it`: the Table tab has `aria-selected` or the `on` class, the select's value is that symbol, and only that stock's rows show;
    - `month heading equals the sum of its rows`;
    - `Winners segment shows only winners`;
    - `sorting by Result hides group rows`;
    - `open position without a price shows —`;
    - `more than 10 stocks shows top 5, bottom 5 and Show all N`;
    - `empty replay shows "No trades in this replay."`;
    - `no positions request while running`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the components and styles, and wire them into `ReplayRun`.
- [ ] **Step 4:** Run the full frontend tests, `tsc` and `build`. Expected: all pass. Commit with `feat(replays): trades summary and table`.

---

### Task 3: Timeline tab and docs

**Files:**
- Create: `frontend/src/components/replays/trades/Timeline.tsx`, `Timeline.test.tsx`
- Modify: `ReplayTradesSection.tsx` (render Timeline with the shared filter), `frontend/src/styles.css`
- Modify: `docs/replays.md` (the Trades section), `CLAUDE.md` (Replays line: `GET /api/replays/{id}/positions` and the Trades tabs, in one clause)

**Interfaces:**
- `Timeline({ rows, replay }: { rows: ReplayPosition[]; replay: ReplayRow })`. `rows` are already filtered.
- **Lanes:** one per stock, sorted by total result descending. With more than 20 lanes, show 20 plus a "Show all N" button.
- **Bars:**
  - x from bought to sold. Open bars run to `replay.end` with a hatched fill (SVG pattern);
  - colour `--up` for `result_cad > 0` and `--dn` otherwise; opacity 0.35 + 0.65 × min(1, |result_pct| / 10);
  - day replays: the x-axis spans the replayed days, and bars use `bought_at` and `sold_at` times.
- **Axis:** month labels for investment, day labels for day replays, 12px `--mute`. Width is measured like `LineChart` (ResizeObserver, fallback 600). Never use `preserveAspectRatio="none"`.
- **Readout:** hover, touch or keyboard (bars focusable, `tabIndex=0`, Enter or focus shows it) opens a card with "TICKER · 2 Oct → 14 Nov · 43 days", "Bought $142.10 · sold $171.50" and "+$612 · +20.7% · Signal". The text is mirrored in an `aria-live` visually hidden element.

- [ ] **Step 1: Write failing tests** in `Timeline.test.tsx`:
  - `one lane per stock and one bar per position`: rect counts;
  - `open position is hatched`: its fill references the pattern id;
  - `focus shows the readout`: the live region contains the ticker, dates and result;
  - `more than 20 stocks shows 20 lanes and Show all N`;
  - `no stretched text`: the svg has no `preserveAspectRatio="none"`.
  - Extend `ReplayTradesSection.test.tsx`: `stock filter applies to Timeline`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the Timeline, wire it in, and update the docs.
- [ ] **Step 4:** Run the backend suite and ruff, then the frontend tests, `tsc` and `build`. Expected: all pass. Commit with `feat(replays): trades timeline`.
