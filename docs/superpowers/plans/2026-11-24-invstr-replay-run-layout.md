# Open-replay layout and returns by currency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- In an open replay, put Trades directly under the graph.
- Move Measures, Settings and Rules into a collapsible side panel.
- Show the headline in dollars and %, with a Combined C$ / CAD / USD switch.

**Architecture:**
- **Backend:** a shared `replays/sides.py` rebuilds each side's daily value (cash from `CashEntry` by currency, plus shares from trades × close) and its flows. Its output is a `sides` block on the single-replay response. Investment replays store the block with buy-and-hold when they finish; day replays and older replays compute it on read.
- **Frontend:** `ReplayRun` gets a two-column layout with a `RunSidePanel`, a `CurrencySwitch` driving the headline and the graph, and Trades moved under the graph. Panel and switch choices persist in localStorage.

**Tech Stack:** FastAPI, SQLAlchemy 2, pytest; React 19, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-replay-run-layout-design.md`. Mockup: `.superpowers/brainstorm/24818-1795541665/content/run-layout-c2.html` (local).

## Global Constraints

- Use the app's look and tokens, the existing `LineChart`, `.seg`, `.tabs` and `.big`. No new libraries.
- Exact copy:
  - switch "Combined C$", "CAD", "USD";
  - panel headings "Measures", "Settings", "Rules";
  - rail label "Measures and settings";
  - button labels (aria) "Hide measures and settings" / "Show measures and settings".
- Money is decimal strings from the API, formatted with `format.ts` (C$ as `$… CAD`, US$ as `US$…`, as the app already does).
- Backend: Decimal money. Combined figures must equal today's (`return_pct`, `end_value_cad`, `series`). Nothing is computed while a replay is QUEUED or RUNNING. GET handlers never write.
- localStorage access is wrapped in try/catch, with defaults of panel open and Combined.
- Never commit `docker-compose.yml`; use `git add <paths>`. Commit trailer per your attribution instructions.
- Commands:
  - backend `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`;
  - frontend `cd frontend && npm test -- --run`, `npx tsc --noEmit` and `npm run build`.

## Review Focus

1. **A conversion between sides.** Converting C$10,000 to USD on day 3 is not a gain on either side. CAD gain + USD gain × rate equals the combined gain when the rate is flat. Test in Task 1.
2. **A side the replay never used.** An all-CAD watchlist gives a USD side with a zero base. The API marks it `used: false`, and the switch shows USD disabled. Tests in Tasks 1 and 2.
3. **A finished replay from before this change.** The detail computes `sides` on read and stores nothing. Test in Task 1 (asserting the definition is unchanged after GET).
4. **Panel folded, then the page reloaded.** It stays folded, and Trades fills the width. Test in Task 3.
5. **Phone width.** There is no side panel. "Measures and settings" appears after Trades as a collapsed section. Test in Task 3 (by mocking `matchMedia`).

---

### Task 1: Side values on the backend

**Files:**
- Create: `backend/invstr/replays/sides.py`; `backend/tests/replays/test_sides.py`
- Modify: `backend/invstr/paper/replay.py`: store the side lines in `store_buy_and_hold` under the key `replay_sides` (add it to `RESERVED`), and attach them in `invest_result(full=True)`.
- Modify: `backend/invstr/day/replay.py` (`replay_result` full: attach `sides` computed on read)
- Modify: `frontend/src/api.ts` (`ReplaySides` type on `ReplayRow`)

**Interfaces:**
- `side_lines(s: Session, rep: DayReplay) -> dict`. It returns:
```
{"CAD": Side, "USD": Side}
Side = {"used": bool, "currency": "CAD"|"USD",
        "start_value": str, "end_value": str, "flows": str, "gain": str, "pct": str | None,
        "series": [{"date": "YYYY-MM-DD", "pct": str | None, "value": str}],
        "buy_and_hold": {"gain": str, "pct": str | None, "series": [{"date","pct"}]} | None}  # None for DAY
```
- **Per snapshot date d** (the replay account's snapshots):
  - `value_d` = cash balance in that currency (sum of `CashEntry.amount` with `date <= d`) + Σ the side's stocks (`Symbol.currency`) shares held at the end of d × the close on d (carried forward). Investment replays use `bars.close`; day replays use `day_daily_bars.close`.
  - Flows are entries of kind `DEPOSIT`, `WITHDRAWAL` and `FX_CONVERT` in that currency. `FX_CHARGE` is not a flow, so it is a cost.
  - `start_value` = value on the first snapshot date; `flows` = net flows after the first date through the last.
  - `gain` = end − start − flows.
  - The base on day d = start + Σ positive flows through d. `pct` = gain_d ÷ base_d × 100 (2 dp), None when the base is 0.
  - `used` = any cash entry or trade in that currency.
- **Buy-and-hold by side** (investment only): reuse `buy_and_hold`'s per-stock shares, splitting its stocks by currency. Each side is valued in its own currency from its own first-day value.
- **Combined** stays the existing fields. The block lives at `ReplayRow.sides`, on detail only. List rows don't carry it.
- **Storage:** `store_buy_and_hold` also stores `replay_sides` once a replay finishes or stops. `invest_result(full=True)` uses the stored block, else computes on read without writing. For QUEUED or RUNNING replays it returns `sides: None`.

- [ ] **Step 1: Write failing tests** in `test_sides.py`, building a REPLAY account with cash entries, trades, bars and snapshots directly:
  - `test_cad_only_side`: CAD cash 1000 buys 10 @ 50, and the close goes to 60. CAD gain is "100.00", and the USD side has `used False` and `pct None`.
  - `test_usd_side_in_usd`: USD cash and a USD stock. Gain and value are in US$, with no rate applied.
  - `test_conversion_is_a_flow_not_a_gain`: convert CAD→USD on day 2 with a flat rate. Each side's gain excludes the conversion, and CAD gain + USD gain × rate equals the combined gain (`total_cad` change minus deposits).
  - `test_fx_fee_is_a_cad_cost`: an `FX_CHARGE` lowers the CAD gain.
  - `test_running_replay_has_no_sides`: the API detail of a RUNNING investment replay has `sides` None.
  - `test_old_replay_computes_on_read_without_writing`: a DONE replay without `replay_sides`. GET returns sides, and `rep.definition` is unchanged afterwards.
  - `test_finish_stores_sides`: after `store_buy_and_hold`, `definition["replay_sides"]` exists.
  - `test_day_replay_sides_use_day_daily_bars`: the price for the day side comes from `DayDailyBar`.
- [ ] **Step 2:** Run `cd backend && .uv/bin/uv run pytest tests/replays/test_sides.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement `sides.py` and wire it into both result builders. Extend `RESERVED` and add the `api.ts` type.
- [ ] **Step 4:** Run the full backend suite, ruff and `npx tsc --noEmit`. Expected: all pass. Commit with `feat(replays): returns by currency side`.

---

### Task 2: Headline in dollars and %, with the currency switch

**Files:**
- Create: `frontend/src/components/replays/RunHeadline.tsx`, `RunHeadline.test.tsx`
- Modify: `frontend/src/components/replays/ReplayRun.tsx` (use `RunHeadline`; the graph follows the switch), `frontend/src/components/replays/replayText.ts` (a `prefs` helper: `loadRunPrefs(): {panel: "open"|"closed"; side: "COMBINED"|"CAD"|"USD"}` and `saveRunPrefs(p)`, under localStorage key `invstr.replayRun`, with try/catch)

**Interfaces:**
- `RunHeadline({ replay, side, onSide }: { replay: ReplayRow; side: Side; onSide(s: Side): void })`, where `type Side = "COMBINED"|"CAD"|"USD"`.
- **Switch:** a `.seg` with "Combined C$", "CAD" and "USD". A side with `used: false`, or when `replay.sides` is null, is disabled with a title "Not used in this replay". The switch is hidden while the replay runs.
- **Big numbers**, for the replay and for buy-and-hold (investment only):
  - Combined: gain = `end_value_cad` − starting value in C$. Use the `sides`-independent figures from the API: add `start_value_cad` and `gain_cad` to the Task 1 response if they are missing, rather than computing money in JS. Shown big as "+$1,138" in `--up`/`--dn`; under it "+1.9% · $59,928 → $61,066 CAD".
  - CAD and USD: from `sides[CUR]`, with US$ formatting for USD.
  - Buy-and-hold: "Buy-and-hold" (Combined) or "Buy-and-hold · USD stocks" / "· CAD stocks".
- **Graph:** Combined uses today's `series` and buy-and-hold lines. A side uses `sides[CUR].series` pct and its `buy_and_hold.series`. The % / C$ toggle stays for Combined only; for a side, value mode plots `value` in that currency.

- [ ] **Step 1: Write failing tests:**
  - `shows dollars big and % with start → end under it` (Combined).
  - `USD switch shows US$ figures and the graph follows`: the readout after ArrowRight contains "US$" or the side's pct.
  - `unused side is disabled`.
  - `choice is remembered`: after clicking USD and re-rendering, USD is still selected (localStorage).
  - `no switch while running`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. If Task 1 lacks `start_value_cad`/`gain_cad`, add them in `common.replay_extras` (Decimal, from the first and last snapshot and the deposits between), with a backend test.
- [ ] **Step 4:** Run the full frontend suite, `tsc` and `build`, plus the backend suite if you touched it. Commit with `feat(replays): headline in dollars and % by currency`.

---

### Task 3: Side panel and Trades under the graph

**Files:**
- Create: `frontend/src/components/replays/RunSidePanel.tsx`, `RunSidePanel.test.tsx`
- Modify: `frontend/src/components/replays/ReplayRun.tsx`:
  - the order becomes heading and switch, headline, graph, Trades section, actions, note;
  - the Measures and Settings tables are removed from the main column;
  - Return is dropped from Measures, since it's in the headline.
- Modify: `frontend/src/styles.css` (`.run-grid` two columns `minmax(0,1fr) 230px`; folded `minmax(0,1fr) 34px`; a phone breakpoint at 700px matching the app), `docs/replays.md`

**Interfaces:**
- `RunSidePanel({ replay, open, onToggle }: { replay: ReplayRow; open: boolean; onToggle(): void })`.
- **Open:**
  - heading "Measures" with a "›" button (aria-label "Hide measures and settings");
  - a `<dl>` of Largest drop, Win rate, Average win, Average loss, Closed trades, Trades a month / Trades a day, End value;
  - "Settings": Starting cash (two lines), Risk per trade, Stop, Commission, FX fee, Took;
  - "Rules": the rules text split into one line per condition.
  - Reuse `measureRows` / `settingRows` from `replayText.ts`.
- **Folded:** a rail with a "‹" button (aria-label "Show measures and settings") and the vertical text "Measures and settings".
- **State:** open or closed comes from `loadRunPrefs()` and is saved on toggle (via `ReplayRun`).
- **Phone** (`matchMedia("(max-width: 700px)")`): no panel. A collapsed `<details>` "Measures and settings" with the same lists renders after the Trades section.

- [ ] **Step 1: Write failing tests:**
  - `RunSidePanel.test.tsx`:
    - `open panel lists measures, settings and rules`, with no "Return" row;
    - `fold shows the rail and the button to reopen`.
  - `ReplayRun.test.tsx` (extend):
    - `Trades comes right after the graph`: the DOM order is the graph svg, then the "Trades" heading, then the "Measures" heading in the panel (or no main-column Measures table);
    - `folded panel stays folded after re-render`;
    - `phone shows measures in a collapsed section after Trades` (mock `matchMedia`).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement and update the docs.
- [ ] **Step 4:** Run the backend suite and ruff, then the frontend tests, `tsc` and `build`. Commit with `feat(replays): side panel for measures and settings; trades under the graph`.

---

### Task 4: Claude can read a replay's positions and currency sides

The owner asked to "expose replays" to Claude Desktop. `list_replays`, `get_replay` and `start_replay` already exist. This task adds what the new views show.

**Files:**
- Modify: `backend/invstr/mcp/read_tools.py` (`get_replay`)
- Modify: `docs/claude-desktop.md` (the read tools line)
- Test: the existing MCP read-tool tests (find the file testing `get_replay`, e.g. `backend/tests/mcp_tools/…`, and extend it)

**Interfaces:**
- `get_replay(replay_id, day=None, month=None, positions: bool = False)`. Its docstring mentions the `sides` block (CAD/USD returns, from Task 1), which is already in the detail. With `positions=True` the result adds `"positions": replay_positions_view(s, replay_id)`, using the same rows as `GET /api/replays/{id}/positions`.

- [ ] **Step 1: Write failing tests:** `get_replay` with `positions=True` returns a `positions` list, and without it has no `positions` key. The detail includes `sides` for a finished replay.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the change and update `docs/claude-desktop.md`.
- [ ] **Step 4:** Run the backend suite and ruff. Commit with `feat(mcp): replay positions and currency sides for Claude`.
