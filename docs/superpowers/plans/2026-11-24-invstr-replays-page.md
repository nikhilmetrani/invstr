# Replays page and shared graph style Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `/replays` page to see, start, follow, compare and manage replays of both kinds, and one graph component that every graph in the app uses.

**Architecture:**
- **Backend:** the replay responses gain a few fields the page needs: a short trend series, end value, settings, a stock count, whether the rules changed since the run, and C$ values on the lines. Day replays gain a value line.
- **Frontend:** one hand-drawn SVG `LineChart` (measured width, so text never stretches) replaces `CompareChart`'s drawing and `ValueChart`'s lightweight-charts.
- **The page:** a list pane plus a right pane. The right pane shows one run, a comparison or the New replay form, and the URL holds the open run and the form. The Strategies drawer and replay list go away.

**Tech Stack:** FastAPI, SQLAlchemy 2, pytest; React 19, TanStack Query, react-router, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-replays-page-design.md` (approved mockups:
`.superpowers/brainstorm/98969-1795531747/content/replays-app-style.html` and `compare-axis-switch.html`, git-ignored, local only).

## Global Constraints

- Use the app's own look: 14px body, 12px `.small`, serif `.big` for headline numbers, tokens from `theme.css` (`--series-1..6`, `--up`, `--dn`, `--mute`, `--line`, `--soft`), existing buttons (`primary`, `link`, `danger`, `danger-link`), underline `.tabs`, existing table style. No denser "trading desk" styling.
- Copy is plain and sentence case. Exact strings:
  - page title "Replays";
  - subtitle "Run a strategy over past prices and see how it would have done against buy-and-hold. Results are estimates.";
  - button "+ New replay";
  - tabs "All", "Investing", "Day trading";
  - switches "% return" / "C$ value" and "By date" / "From start".
- Money is a decimal string from the API. The frontend formats it with `format.ts` helpers and never does money arithmetic beyond plotting.
- One replay at a time; a running replay can't be ticked.
- Compare allows only one kind at a time and at most 6 runs.
- No new UI or chart library. Remove `lightweight-charts` once nothing imports it.
- Backend: Decimal money, engine functions flush and callers commit, REPLAY accounts stay out of live data. List polling must stay cheap: no buy-and-hold computation in list rows.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never commit `docker-compose.yml` (the owner's uncommitted change); use `git add <paths>`, never `git add -A` / `commit -a`.
- Commands:
  - backend `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`;
  - frontend `cd frontend && npm test -- --run`, `npx tsc --noEmit` and `npm run build`.

## Review Focus

1. **Deleted run in the address bar.** Opening `/replays/:id` for a deleted or unknown replay (404) shows "This replay no longer exists." with the list still usable, not a blank pane or a crash. Test in Task 4.
2. **Finishing while open.** A run that finishes while it's open swaps its progress block for its results without a refresh, and the polling stops once nothing is QUEUED or RUNNING. Test in Task 5.
3. **Too few days to plot.** A run with 0 or 1 snapshots (failed or stopped at once) shows "Not enough days to draw a graph." in place of the chart, and an empty trend line in its row, without throwing. Tests in Tasks 2 and 5.
4. **Deleted strategy.** A run whose strategy was deleted (`strategy: null`) lists as "Deleted strategy", and Run again is disabled with "The strategy was deleted." Test in Task 5.
5. **Text that doesn't stretch.** No chart SVG uses `preserveAspectRatio="none"`. Axis text is drawn at the measured pixel width, so its size never changes with the window. Test in Task 2.

---

### Task 1: Replay responses carry what the page shows

**Files:**
- Modify: `backend/invstr/replays/common.py` (`result_fields`, new helpers)
- Modify: `backend/invstr/day/replay.py` (`replay_result`)
- Modify: `backend/invstr/paper/replay.py` (`invest_result`)
- Modify: `frontend/src/api.ts` (`ReplayRow`, `ReplayPoint`)
- Test: `backend/tests/replays/test_common.py`, `backend/tests/api/test_replays_api.py`

**Interfaces:**
- Produces, on every replay response (list rows and detail):
  - `spark: list[str]`: return % strings, at most 60, sampled evenly from the value line, always including the first and last points; `[]` with fewer than 2 snapshots.
  - `end_value_cad: str | None`: the last snapshot's `total_cad`.
  - `cash_cad: str`, `cash_usd: str`: the starting cash. Day replays use the day module's `START_CASH` amounts.
  - `stock_count: int | None`: `len(definition["replay_stock_ids"])` for investment replays, `None` for day replays.
  - `settings: {risk_pct, concentration_pct, stop_pct, commission_per_trade, fx_fee_kind, fx_fee_value}`: strings from the REPLAY account.
  - `strategy_kind: "DAY" | "INVESTING" | None`.
  - `rules_changed: bool | None`: investment replays compare the stored definition, minus the `RESERVED` keys, with the strategy's current `definition`. `None` for day replays, or when the strategy no longer exists.
  - `rules: dict | None`: the stored definition without the `RESERVED` keys (investment), `None` for day.
- Produces, on detail only (`full=True`):
  - `series: [{date, return_pct, value_cad}]` for **both** kinds. Day replays currently have no `series`; build it from `value_series(snaps)` plus each snapshot's `total_cad`.
  - `buy_and_hold.series` points gain `value_cad` = first snapshot's `total_cad × (1 + return_pct/100)`, quantized with `cash()`.
- Produces: `common.spark(series: list[tuple[date, Decimal]], n: int = 60) -> list[str]` and `common.replay_extras(s, rep, snaps) -> dict` (the fields above that both kinds share), merged into both result builders.

- [ ] **Step 1: Write failing tests**

In `tests/replays/test_common.py`:
```python
def test_spark_samples_evenly_and_keeps_ends():
    series = [(date(2026, 1, 1) + timedelta(days=i), Decimal(i)) for i in range(200)]
    out = common.spark(series)
    assert len(out) == 60 and out[0] == "0.00" and out[-1] == str(pct(Decimal(199)))

def test_spark_short_series():
    assert common.spark([]) == [] and common.spark([(date(2026, 1, 1), Decimal(0))]) == []
```
(Use the same `pct` the result builders use for the string form.)

In `tests/api/test_replays_api.py`:
- `test_list_rows_carry_page_fields`: start one replay of each kind. Each list row has the keys `spark`, `end_value_cad`, `cash_cad`, `cash_usd`, `stock_count`, `settings`, `strategy_kind`, `rules_changed`, `rules`, and no `series` key. The investment row has `cash_cad == "25000.00"` and `stock_count` equal to the number of stored stock ids.
- `test_day_detail_has_series_with_values`: for a day replay with snapshots, `GET /api/replays/{id}` gives `series[*]` with keys `date`, `return_pct` and `value_cad`.
- `test_rules_changed_after_edit`: an investment replay starts with `rules_changed is False`. After the strategy's definition is changed directly in the DB (stop % edited), the detail says `rules_changed is True`. After the strategy is deleted it gives `rules_changed is None` and `strategy is None`.

- [ ] **Step 2:** Run `cd backend && .uv/bin/uv run pytest tests/replays/test_common.py tests/api/test_replays_api.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement `spark` and `replay_extras` in `common.py`, then merge them into `replay_result` (day) and `invest_result` (investing). Add `value_cad` to the series points, and the day `series` when `full`.
- [ ] **Step 4:** Extend `ReplayPoint` with `value_cad?: string` and `ReplayRow` with the new fields in `frontend/src/api.ts`. Run `npx tsc --noEmit`.
- [ ] **Step 5:** Run the whole backend suite and ruff. Expected: all pass. Commit with `feat(replays): fields for the Replays page`.

---

### Task 2: One `LineChart` component

**Files:**
- Create: `frontend/src/components/LineChart.tsx`, `frontend/src/components/LineChart.test.tsx`
- Modify: `frontend/src/styles.css` (chart classes)

**Interfaces:**
- Produces:
```ts
export interface ChartPoint { x: number; y: number; note?: string }   // x: epoch ms (date axis) or day index
export interface ChartLine { id: string; label: string; color: string; dashed?: boolean; points: ChartPoint[] }
export interface LineChartProps {
  lines: ChartLine[];
  xKind: "date" | "index";            // index axis labels "Day 0", "20", "40"…
  yFormat: (v: number) => string;     // axis labels and readout values
  label: string;                      // aria-label of the svg
  height?: number;                    // default 240
  zeroLine?: boolean;                 // dashed line at y = 0
  area?: boolean;                     // faint fill under a single line
  legend?: boolean;                   // default true when lines.length > 1; buttons toggle lines (aria-pressed)
  empty?: string;                     // default "Not enough days to draw a graph."
}
export default function LineChart(props: LineChartProps): JSX.Element
export function niceTicks(lo: number, hi: number, count?: number): number[]
```
- **Style** (spec §5):
  - 2px lines; dashed lines use `stroke-dasharray="6 4"`;
  - horizontal gridlines in `--line`;
  - y labels on the right and x labels along the bottom, `--mute`, 12px.
- **x labels:**
  - date axis: month names, or day-of-month dates when the span is under 45 days;
  - index axis: "Day 0" and then plain numbers.
- **Sizing:** measure the container width with a `ResizeObserver` (fallback 600 when it reports 0, as in jsdom). Draw in that many px with a `viewBox` equal to the measured size. Never use `preserveAspectRatio="none"`.
- **Crosshair:** pointer move or touch puts it at the nearest x present in any line. The readout card shows the date ("Sep 22", or "Day 75" on an index axis), then one row per visible line, in its colour, with `label`, `yFormat(y)` and `note` when present. The svg is focusable (`tabIndex=0`). Left and right arrows move the crosshair, Escape hides it, and the readout is mirrored in an `aria-live="polite"` visually hidden element.
- **Empty:** fewer than 2 points across the visible lines renders `<p className="muted">{empty}</p>` and no svg.

- [ ] **Step 1: Write failing tests** in `LineChart.test.tsx`:
  - `draws one path per line, dashed lines dashed`: two lines, one with `dashed: true`. The svg has 2 `polyline`s, and exactly one has `stroke-dasharray="6 4"`.
  - `never stretches text`: `container.querySelector('svg')!.getAttribute('preserveAspectRatio')` is not `"none"`.
  - `legend toggles a line`: click the legend button "B". It gets `aria-pressed="false"` and one polyline remains.
  - `keyboard readout`: focus the svg and press ArrowRight. The live region contains the first point's date text and both lines' formatted values.
  - `index axis labels`: `xKind="index"` with points x = 0..100. The text "Day 0" is present.
  - `empty state`: a single point gives the text "Not enough days to draw a graph." and no svg.
  - `niceTicks(0, 13)`: returns `[0, 5, 10, 15]`, or a similar round set. Assert every value is a multiple of the step and the set covers 0..13.
- [ ] **Step 2:** Run `npm test -- --run LineChart`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement `LineChart.tsx` and its CSS (`.lchart`, `.lchart-legend`, `.lchart-readout`).
- [ ] **Step 4:** Run the tests. Expected: PASS. Commit with `feat(ui): shared LineChart`.

---

### Task 3: Home and Strategies graphs use `LineChart`

**Files:**
- Modify: `frontend/src/components/CompareChart.tsx` (keep the `rangeStart` and `cutAndRebase` exports; render through `LineChart`)
- Modify: `frontend/src/components/ValueChart.tsx` (replace lightweight-charts)
- Modify: `frontend/package.json` and `package-lock.json` (remove `lightweight-charts` via `npm uninstall lightweight-charts`)
- Test: `frontend/src/components/CompareChart.test.tsx`, plus a new `ValueChart.test.tsx`

**Interfaces:**
- Consumes `LineChart` from Task 2.
- `CompareChart({rows, range, label})` keeps its signature. Lines get colour `var(--series-N)`, `zeroLine`, and `yFormat` = signed % with 1 decimal.
- `ValueChart({points})` keeps its signature: one line in `var(--up)` with `area`, `yFormat` = C$ with no decimals (use `format.ts`), and `legend={false}`. Its height grows from 130 to 180 to fit the labels (spec §5, Claude's call).

- [ ] **Step 1: Write failing tests:**
  - `ValueChart.test.tsx`: `renders account value with C$ labels`. Given points `[{date:"2026-11-01", total_cad:"50000.00"}, {date:"2026-11-20", total_cad:"52000.00"}]`, an svg with aria-label "Account value over time" exists and the text includes "C$".
  - Update the existing `CompareChart` tests that look at svg internals, so they assert through the `LineChart` output (polylines, legend buttons). The `rangeStart` and `cutAndRebase` tests stay unchanged.
- [ ] **Step 2:** Run the tests. Expected: the ValueChart test fails.
- [ ] **Step 3:** Implement both components, run `npm uninstall lightweight-charts`, and grep that nothing else imports it.
- [ ] **Step 4:** Run the full frontend tests, `tsc` and `build`. Expected: all pass. Commit with `refactor(ui): Home and Strategies graphs use LineChart`.

---

### Task 4: Replays page with the list

**Files:**
- Create: `frontend/src/pages/Replays.tsx`, `frontend/src/pages/Replays.test.tsx`
- Create: `frontend/src/components/replays/ReplayList.tsx`, `frontend/src/components/replays/replayText.ts` (status text, the period and stocks line, and `duration`/`timing` moved from `ReplayPanel.tsx`)
- Modify: `frontend/src/App.tsx` (routes `/replays` and `/replays/:replayId`), `frontend/src/components/Shell.tsx` (link after Strategies: `{ to: "/replays", label: "Replays", short: "Replays", end: false }`), `frontend/src/styles.css`
- Test: `frontend/src/components/Shell.test.tsx` (the nav includes Replays)

**Interfaces:**
- **Page state:**
  - the open run is the `:replayId` route param;
  - the New replay form is the query `?new=1`, optionally with `&strategy=<id>&again=<replayId>`;
  - the ticked ids live in `useState<number[]>` in `Replays`;
  - the active tab is `useState<"ALL"|"INVESTING"|"DAY">`.
- **Data:** `useQuery(["replays","all"], () => getReplays())`, with `refetchInterval` 2000 while any row is QUEUED or RUNNING, otherwise false. Keep that query key: the Strategies page invalidates `["replays"]`.
- **`ReplayList` props:**
  `{ rows: ReplayRow[]; openId: number | null; ticked: number[]; onOpen(id): void; onTick(id): void; onStop(id): void; stopping: boolean }`
- **Rows:**
  - newest first, with a running or queued row on top;
  - strategy name (or "Deleted strategy"), plus a "Day" tag for day replays;
  - the detail line "6 months · broader list · Nov 24" or "10 days · scan · Stopped";
  - a 56×22 inline sparkline from `spark`;
  - the return, and "B&H +11.0%" under it for investment replays;
  - a running row shows the step text, %, `timing()` and a `<progress>` with a **Stop** button (`Stopping…` once requested), and its checkbox is disabled.
- **Layout:** desktop is two columns (list 340px, right pane flexible). Under the app's phone breakpoint the list shows alone with no run open, and an open run shows full-width with a "← All replays" link (spec §3.2, Claude's call).
- **Right pane:** with no route id, no ticks and no form, it opens the newest DONE replay by navigating with `replace`. With no replays at all it shows the empty state "No replays yet." plus **+ New replay**. A route id that 404s shows "This replay no longer exists."
- **Opening a row:** clicking anywhere on a row except the checkbox or Stop navigates to `/replays/:id` and clears the ticks.

- [ ] **Step 1: Write failing tests** in `Replays.test.tsx`. Stub `fetch` as `ReplayPanel.test.tsx` does, and render inside a `MemoryRouter` with routes. Tests:
  - `lists every replay with tabs filtering by kind`: two investment rows and one day row. "Day trading" shows only the day row.
  - `clicking a row opens it in the address bar`: clicking the "EMA crossover 12/26" row makes the location `/replays/2`.
  - `running row shows progress and Stop`: a RUNNING row has a progressbar and the button "Stop". Clicking it POSTs `/api/replays/1/stop`, and its checkbox is disabled.
  - `opens the newest finished replay by default`: at `/replays` the location becomes `/replays/<newest DONE id>`.
  - `empty state`: `[]` shows "No replays yet." and the button "+ New replay".
  - `unknown replay`: at `/replays/99` (GET returns 404) the text "This replay no longer exists." shows and the list is still visible.
  - `Deleted strategy`: a row with `strategy: null` reads "Deleted strategy".
  - `Shell.test.tsx`: the main nav has a "Replays" link right after "Strategies".
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the page shell, the list, the routes and the nav. Put a placeholder in the right pane until Task 5.
- [ ] **Step 4:** Run the tests. Expected: PASS. Commit with `feat(replays): Replays page and list`.

---

### Task 5: One run on the right

**Files:**
- Create: `frontend/src/components/replays/ReplayRun.tsx`, `frontend/src/components/replays/ReplayRun.test.tsx`
- Create: `frontend/src/components/replays/ReplayTrades.tsx` (the per-day / per-month drill-down moved from `ReplayPanel.tsx`'s `Trades` and the tables in `Result`)
- Modify: `frontend/src/pages/Replays.tsx` (render `ReplayRun` for the open id)

**Interfaces:**
- `ReplayRun({ id, onDeleted, onRunAgain }: { id: number; onDeleted(): void; onRunAgain(r: ReplayRow): void })`. It fetches `getReplay(id)` with the same 2000ms polling rule while the run is QUEUED or RUNNING. On the switch to DONE, it invalidates `["replays"]` so the list row updates.
- **Content** (spec §3.4):
  - heading: strategy name, `day(start)` to `day(end)`, and the stocks text with `stock_count`;
  - `.big` numbers: the return, and buy-and-hold's return for investment replays;
  - `LineChart`: date axis; the run line in `--series-1`, and buy-and-hold dashed in `--mute` (investment);
  - a `.seg` switch "% return" / "C$ value". C$ uses `value_cad`. In % mode `zeroLine` is on.
- **Measures table:** Return, Largest drop, Win rate, Average win, Average loss, Closed trades, End value, and "Trades a month" (investment) or "Trades a day" (day).
- **Settings table:**
  - Stocks, e.g. "Broader list · 521";
  - Starting cash "C$25,000 + US$25,000";
  - Risk per trade, Stop, Commission, FX fee (from `settings`);
  - Rules, using `strategyText` / `dayStrategyText` on `rules` for investment, and the current strategy's text for day;
  - Took (`duration(started_at, finished_at)`).
- **Below the tables:** the `ReplayTrades` drill-down (months for investment, days for day), and the note paragraph, i.e. the existing estimate and source note text plus "Dividends are left out of both sides." for investment.
- **Actions:**
  - **Run again** calls `onRunAgain(r)`. It is disabled with the note "The strategy was deleted." when `strategy === null`. When `rules_changed` is true, a note says "The strategy's rules changed since this run; Run again uses the current rules."
  - **Delete…** uses the existing inline confirm copy ("Delete this replay? Its results and trades are removed for good.") and calls `onDeleted` after the DELETE.
- **States:** QUEUED or RUNNING shows the progress block, moved from `Result`. FAILED shows the error message in `.error`.

- [ ] **Step 1: Write failing tests** in `ReplayRun.test.tsx`:
  - `done investment run shows numbers, graph and both tables`: "+12.4%" and "+11.0%" are visible; an svg labelled "Replay and buy-and-hold"; the rows "End value" and "Trades a month".
  - `C$ switch plots values`: click "C$ value". The readout via ArrowRight shows "C$".
  - `finishes while open`: the first GET returns RUNNING and the second returns DONE. The progressbar disappears and "+12.4%" appears without a re-render from outside.
  - `too few days`: DONE with `series` of length 1 shows "Not enough days to draw a graph."
  - `deleted strategy disables Run again`: `strategy: null` gives a disabled "Run again" and the text "The strategy was deleted."
  - `rules changed note`: `rules_changed: true` shows the note text.
  - `delete`: click "Delete…" then "Delete replay". A DELETE is sent and `onDeleted` is called.
  - `day run shows trades by day`: expanding a day lists its trades (move the existing `ReplayPanel` day drill-down assertion).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `ReplayRun.tsx` and `ReplayTrades.tsx`, and wire them into the page.
- [ ] **Step 4:** Run the tests. Expected: PASS. Commit with `feat(replays): open one replay on the Replays page`.

---

### Task 6: Comparing runs

**Files:**
- Create: `frontend/src/components/replays/compare.ts`, `frontend/src/components/replays/compare.test.ts`
- Create: `frontend/src/components/replays/ReplayCompare.tsx`, `frontend/src/components/replays/ReplayCompare.test.tsx`
- Modify: `frontend/src/pages/Replays.tsx` (tick handling; render the compare view when 2 or more are ticked)

**Interfaces:**
- **`compare.ts` (pure functions):**
```ts
export const MAX_COMPARE = 6;
export function tick(ticked: number[], row: ReplayRow, rows: ReplayRow[]): { ticked: number[]; note: string | null }
  // untick if present; a running/queued row is refused (note null, unchanged); a row of the other kind
  // replaces the selection with [row.id]; a 7th tick is refused with note "Up to 6 replays can be compared."
export function differences(runs: ReplayRow[]): string[]
  // labels from: "Different stocks" (stocks or stock_count differ), "Different periods" (start/end differ),
  // "Different starting cash" (cash_cad or cash_usd differ), "Different settings" (settings differ),
  // "Different rules" (rules differ, investment only); in that order
export function samePeriod(runs: ReplayRow[]): boolean
export function sharedBuyAndHold(runs: ReplayRow[]): boolean   // same stocks, stock_count, start, end
export function toLines(runs: ReplayRow[], axis: "date" | "start", measure: "pct" | "cad"): ChartLine[]
  // run i colour var(--series-(i+1)); buy-and-hold dashed var(--mute), once if sharedBuyAndHold else one
  // per run labelled "Buy-and-hold (<strategy>)"; axis "start": x = index of the point in its own series,
  // note = that point's date (e.g. "Mar 18"); axis "date": x = epoch ms
```
- **`ReplayCompare({ ids, onClear })`:**
  - fetches each id with `useQueries` (`getReplay`);
  - heading "Comparing N replays", plus `differences(...).join(", ")` in `.muted` when there are any;
  - a **Clear** button;
  - `.big` numbers per run (with a colour swatch) plus buy-and-hold;
  - the `LineChart` (`xKind` "date" or "index");
  - switches "By date" / "From start", defaulting to "By date" when `samePeriod` and "From start" otherwise;
  - switches "% return" / "C$ value". C$ is disabled when the starting cash differs, with the note "Starting cash differs, so values are shown as % return.";
  - a Measures table with one column per run plus "Buy-and-hold"; "—" where a kind lacks a measure;
  - a Settings table with one column per run, where rows whose values differ get the class `diff` and the text " (differs)" for screen readers.

- [ ] **Step 1: Write failing tests:**
  - `compare.test.ts`:
    - `tick refuses running`, `tick replaces on other kind`, and `tick caps at 6 with note "Up to 6 replays can be compared."`;
    - `differences lists in order`: two runs with different start and cash give `["Different periods", "Different starting cash"]`;
    - `toLines from start uses index and notes`: the first point has x 0 and a note of the run's first date formatted with `day()`;
    - `one buy-and-hold when shared, one per run otherwise`.
  - `ReplayCompare.test.tsx`:
    - `two runs: heading, both numbers, one graph, measure columns`;
    - `different periods default to From start`: the "From start" button has aria-pressed "true" and the text "Day 0" is present;
    - `same period defaults to By date`;
    - `C$ disabled when cash differs`, with its note;
    - `differing settings rows are marked`;
    - `Clear empties the selection` (`onClear` is called).
  - `Replays.test.tsx` (extend): ticking two rows shows "Comparing 2 replays", and clicking a third row's name clears the ticks and opens that run.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `compare.ts`, `ReplayCompare.tsx` and the page wiring.
- [ ] **Step 4:** Run the tests. Expected: PASS. Commit with `feat(replays): compare replays side by side`.

---

### Task 7: New replay form, strategy shortcut, retire the drawer, docs

**Files:**
- Create: `frontend/src/components/replays/ReplayForm.tsx`, `frontend/src/components/replays/ReplayForm.test.tsx` (the fields and validation from `ReplayPanel.tsx`, plus a strategy picker)
- Modify: `frontend/src/pages/Replays.tsx` (`?new=1` renders the form in the right pane)
- Modify: `frontend/src/pages/Strategies.tsx` (the Replay buttons navigate to `/replays?new=1&strategy=<id>`; remove the `Drawer`/`ReplayPanel` use and the `ReplayList` function with its two uses), `frontend/src/pages/Strategies.test.tsx`, `frontend/src/pages/StrategiesDay.test.tsx`
- Delete: `frontend/src/components/ReplayPanel.tsx`, `frontend/src/components/ReplayPanel.test.tsx` (once their tests have moved into the Task 4–7 test files)
- Modify: `docs/replays.md`, `docs/day-trading.md` (where they say how to start a replay), `CLAUDE.md` (the Replays line: page `/replays`, UI `pages/Replays.tsx` + `components/replays/`, `LineChart` shared by every graph)

**Interfaces:**
- `ReplayForm({ strategyId, again, onStarted, onCancel }: { strategyId: number | null; again: ReplayRow | null; onStarted(r: ReplayRow): void; onCancel(): void })`.
- **Strategy picker:** a `<select>` of the strategies from `getStrategies()` and `getDayStrategies()`, both kinds, with archived ones last and marked "(archived)". The picked strategy's kind decides the fields (months, cash and settings from for investment; trading days for day). Stocks default to `BROADER` for a day strategy with `use_scan`, otherwise `STRATEGY`.
- **Copy and limits:** keep the existing ones (MAX_DAYS 60, MAX_MONTHS 36, the broader-list warnings, "A replay is already running; one runs at a time.").
- **Prefill:** `again` fills months or days, stocks, and starting cash from that run.
- **Start:** the button is **Start replay**. `onStarted` navigates to `/replays/<new id>` and invalidates `["replays"]`. **Cancel** drops `?new`.
- Run again (Task 5's `onRunAgain`) navigates to `/replays?new=1&strategy=<strategy_id>&again=<id>`.

- [ ] **Step 1: Write failing tests:**
  - `ReplayForm.test.tsx`:
    - `investment strategy shows months, cash, settings from`;
    - `day strategy shows trading days, scan defaults to broader`;
    - `prefills from again`: months 12 and stocks BROADER are preselected;
    - `Start posts and reports the new run`, with the POST body equal to the existing `ReplayPanel` body shape;
    - `disabled while a replay runs` with the note text.
  - `Strategies.test.tsx`:
    - `Replay goes to the Replays page with the strategy picked`: clicking "Replay" makes the location `/replays?new=1&strategy=<id>`;
    - no "Replays (estimates)" heading remains on either tab.
  - `Replays.test.tsx`: `?new=1&strategy=3` shows the form with strategy 3 selected.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the form and the page wiring. Change Strategies, delete `ReplayPanel*`, and update the docs.
- [ ] **Step 4:** Run the backend suite and ruff, then the frontend tests, `tsc` and `build`. Expected: all pass, and `grep -rn "ReplayPanel\|lightweight-charts" frontend/src` is empty. Commit with `feat(replays): New replay form on the Replays page; retire the drawer`.
