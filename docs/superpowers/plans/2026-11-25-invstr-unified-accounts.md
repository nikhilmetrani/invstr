# Unified Accounts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Investing and day-trading accounts share one Home route (`/a/:id`) whose layout follows the account's kind, one grouped account switcher, and a consolidated All accounts page (`/all`) that scales to many accounts.

**Architecture:** The backend gains `today_change_cad` on the accounts list and a new `services/overview.py` behind `GET /api/overview` (account rows, total, holdings across accounts) and `GET /api/overview/history`. The frontend splits the current Home into `InvestingHome` (unchanged content) and a new `DayHome` built from the pieces of `pages/DayTrading.tsx`, which is removed; `/day` and `/day/:id` redirect. The switcher lists both kinds, grouped; the "Day trading" nav item goes.

**Tech Stack:** FastAPI + SQLAlchemy + SQLite (backend), React + TanStack Query + react-router (frontend), pytest, vitest.

**Spec:** the mockups at https://claude.ai/artifact/1dz38EnGahbFGBzzDdu5bq (boards 1, 2, 3 and 5) and the decisions below. There is no separate spec document.

## Decisions (from the mockup review)

- `/a/:id` serves both kinds. A DAY account renders `DayHome`; INVESTING renders `InvestingHome`. `/day/:id` → `<Navigate to="/a/:id" replace>`; `/day` → the first DAY account's `/a/:id`, else `/accounts`.
- DayHome layout, top to bottom: header (name, `DAY` badge, subtitle = the price line, Buy and Settings buttons); value block (dashboard `total_cad`; "today" = live `pnl_cad`; since start from the dashboard); chart with the same ranges as investing, default `1W`; the day strip (loss limit, trades, open, cash, sell at close; no "Today" stat, it moved to the value block); two columns: main = ScanStrip, Open positions, Today's trades; side = DayLog ("What happened").
- **Out of scope:** an intraday "Today" chart range (day accounts only have daily snapshots). Record it in the deferred memory.
- Switcher: one menu with "All accounts" (→ `/all`) first, then an **Investing** group and a **Day trading** group, each row with name, value and today's change; DAY rows get a green dot while `marketOpen(now)`. A search box appears above the groups when there are more than 8 accounts. Footer: "+ New account" and "Manage accounts" (both → `/accounts`).
- `/` → the last used account of either kind, else the first account, else `/accounts`.
- All accounts page (`/all`): combined total, today's change, since start, combined chart (ranges 1W/1M/3M/1Y/All, default 1M); an All / Investing / Day toggle that filters the table and the chart; the accounts table grouped Investing then Day, each group with a subtotal row and collapsible, sortable by value / today / since start (default value, descending); columns Account, Status, Value, Today, Since start, 30 days (sparkline), attention dot; then Holdings across accounts (top 6, "Show all N"); then Needs attention. On phones (≤640px) the table rows become two lines and the Status, Since start and 30-day columns are hidden.
- Status text (frontend): INVESTING `"{holdings} holdings · {orders} order(s) waiting"` (omit zero parts; `"auto trading"` appended when on); DAY `"{open}/{open_limit} open · {trades}/{trades_limit} trades"`, or `"Loss limit hit"` when hit.

## Global Constraints

- Money is `Decimal` on the backend, sent as decimal strings; never float. Frontend does no money arithmetic beyond display (sums come from the API).
- REPLAY accounts never appear (filter `Account.kind != "REPLAY"` or use `list_accounts`).
- Shared view logic lives in `invstr/services/`, not in routes.
- Engine/service functions `flush`; routes `commit` (these endpoints only read).
- Copy is plain and short, sentence case, no exclamation marks; the app never places real orders.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- An account with no snapshots yet (created today): overview row shows its live value, `today_change_cad` "0.00", empty spark, and the total still adds up. → test in Task 2.
- A USD holding with no FX rate stored: holdings across accounts must not crash; the row's `value_cad` is null and it sorts last. → test in Task 2.
- An old bookmark or notification link to `/day/7` must land on `/a/7`. → test in Task 4.
- Deleting the account you're on, then landing on `/`: the last-used id no longer exists, so `/` must fall back to the first account. → test in Task 4.
- A day account whose loss limit can't be computed (`LossUnknown`): the overview row reports `loss_hit: false` with null limits, not a 500. → test in Task 2.

---

### Task 1: Today's change on the accounts list; day history links go to `/a/<id>`

**Files:**
- Modify: `backend/invstr/paper/valuation.py` (add `today_change_cad`)
- Modify: `backend/invstr/api/routes_dashboard.py:104-113` (use it; delete `_today_change`)
- Modify: `backend/invstr/api/routes_accounts.py:49-55` (`list_accounts` adds the field)
- Modify: `backend/invstr/services/notifications.py:212` (history link)
- Test: `backend/tests/api/test_api.py`, `backend/tests/test_notifications.py`

**Interfaces:**
- Produces: `today_change_cad(s: Session, today: date, total: Decimal, *, account_id: int) -> Decimal` in `invstr.paper.valuation` (same behavior as the current `_today_change`). `GET /api/accounts` rows gain `"today_change_cad": str`.

- [ ] **Step 1: Write the failing tests**

In `tests/api/test_api.py`:
```python
def test_accounts_list_has_today_change(client):
    rows = client.get("/api/accounts").json()
    assert rows[0]["today_change_cad"] == "0.00"  # no earlier snapshot
```
In `tests/test_notifications.py`, change the existing assertion for the DAY history link from `/day/<id>` to `/a/<id>` (find it with `grep -n '"/day/' tests/test_notifications.py`).

- [ ] **Step 2: Run them to see them fail**

Run: `cd backend && .uv/bin/uv run pytest tests/api/test_api.py::test_accounts_list_has_today_change tests/test_notifications.py -q`
Expected: FAIL (KeyError `today_change_cad`; link mismatch).

- [ ] **Step 3: Implement**

Move `_today_change` to `valuation.today_change_cad`; the dashboard calls it. `list_accounts` computes it per row from `r["total_cad"]`. In `notifications.py` the history link is `/a/<id>#holding-<symbol_id>` for INVESTING and `/a/<id>` for DAY.

- [ ] **Step 4: Run the backend tests**

Run: `cd backend && .uv/bin/uv run pytest tests/api tests/test_notifications.py -q && .uv/bin/uv run ruff check .`
Expected: all pass.

- [ ] **Step 5: Commit** — `feat(accounts): today's change on the accounts list; day history links open /a/<id>`

---

### Task 2: Overview service and endpoints

**Files:**
- Create: `backend/invstr/services/overview.py`
- Create: `backend/invstr/api/routes_overview.py` (router registered in `api/app.py` next to the others, before the SPA catch-all)
- Test: `backend/tests/api/test_overview_api.py`

**Interfaces:**
- Consumes: `summary_rows` (`services/accounts.py`), `today_change_cad` (Task 1), `open_position_views`/`pending_order_views` counts, `paper.plans.attention`, `day.limits.daily_loss` + `LossUnknown`, `buys_on`, `open_count`, `day_settings` (as `live_state` in `day/live.py:651` uses them), `last_close_on_or_before` (`data/store.py:296`), `fx_on_or_before`.
- Produces:
  - `overview(s: Session, today: date, *, now: datetime) -> dict`, served by `GET /api/overview`:
    ```
    {"total": {"total_cad", "today_change_cad", "since_start_cad", "change_pct"},
     "groups": {"INVESTING": {"total_cad", "today_change_cad", "since_start_cad", "count"},
                "DAY": {...same keys}},                          # subtotals for the table's group rows
     "accounts": [{"id", "name", "platform", "kind", "total_cad", "today_change_cad",
                   "since_start_cad", "change_pct", "spark": [str, ...],   # last 30 days of snapshot totals, oldest first
                   "plan_items": int,
                   "investing": {"holdings": int, "orders": int, "auto_trade": bool} | null,
                   "day": {"open": int, "open_limit": int, "trades": int, "trades_limit": int,
                           "loss_used": str|null, "loss_limit": str|null, "loss_hit": bool} | null}],
     "holdings": [{"symbol_id", "ticker", "currency", "shares": str, "value_cad": str|null,
                   "pct_of_total": str|null, "day_change_pct": str|null,
                   "accounts": [{"id", "name"}]}]}            # sorted by value_cad desc, nulls last
    ```
    Accounts ordered by id; `since_start_cad` = total − net deposits; total row sums the accounts' `total_cad`, `today_change_cad`, `since_start_cad`, with `change_pct` from the summary total row. `day_change_pct` = last close vs the close before it, in percent, 2 places.
  - `combined_history(s: Session, today: date, range_: str) -> list[dict]` (`[{"date", "total_cad"}]`, each account carried forward from its latest snapshot, zero before its first), served by `GET /api/overview/history?range=1W|1M|3M|1Y|ALL&kind=INVESTING|DAY` (kind optional; filters accounts). The range cutoffs are `RANGE_DAYS` from `routes_account.py`.

- [ ] **Step 1: Write the failing tests** (`tests/api/test_overview_api.py`, the local `client` fixture pattern from `tests/api/test_activity_api.py`)

```python
def test_overview_lists_both_kinds_with_a_total_and_group_subtotals(client): ...
    # create a DAY account via POST /api/accounts {"name": "Day", "kind": "DAY", "starting_cash_cad": "25000"}
    # rows: kinds == ["INVESTING", "DAY"]; total.total_cad == sum of rows; day row has day.open_limit == 5,
    # investing row has investing.holdings == 0 and day is None
def test_overview_new_account_has_empty_spark_and_zero_today(client): ...
    # an account created today: spark == [], today_change_cad == "0.00"
def test_overview_day_loss_unknown_is_not_an_error(client, monkeypatch): ...
    # monkeypatch invstr.services.overview.daily_loss to raise LossUnknown → 200, loss_hit False, loss_limit None
def test_holdings_merge_by_stock_across_accounts(client): ...
    # hold(s, sym, 10, "50") in account 1 and hold(..., 5, "50", account_id=2) with a bar at 60 →
    # one row: shares "15", accounts ids [1, 2], value_cad "900.00"
def test_holding_without_fx_rate_has_no_value_and_sorts_last(client): ...
    # a USD position, no FxRate row → value_cad None, row is last
def test_combined_history_carries_accounts_forward(client): ...
    # snapshots: acct 1 on D1 and D3, acct 2 on D2 → D2 total = acct1(D1) + acct2(D2); kind=DAY keeps only acct 2
```
Use `tests.paper.helpers` (`hold`, `symbol`, `FRI`, `MON`, `fx_for`) and `invstr.paper.valuation.snapshot` for snapshots, as `tests/api/test_api.py::test_ledger_and_history_ranges` does.

- [ ] **Step 2: Run to see them fail**

Run: `cd backend && .uv/bin/uv run pytest tests/api/test_overview_api.py -q`
Expected: FAIL (404).

- [ ] **Step 3: Implement `services/overview.py` and `routes_overview.py`**

`GET /api/overview` uses `today_of(request)` and `now_of(request)`. Count holdings/orders with simple `select(func.count())` on OPEN positions / PENDING orders per account rather than building full views. Holdings: OPEN positions of non-REPLAY accounts grouped by `symbol_id`, shares summed in Python (never `func.sum` on TEXT).

- [ ] **Step 4: Run the backend suite**

Run: `cd backend && .uv/bin/uv run pytest -q && .uv/bin/uv run ruff check .`
Expected: all pass.

- [ ] **Step 5: Commit** — `feat(overview): all-accounts overview, holdings across accounts and combined history`

---

### Task 3: DayHome on `/a/:id`

**Files:**
- Create: `frontend/src/components/day/DayStrip.tsx`, `DayPositions.tsx`, `DayTrades.tsx` (moved from `pages/DayTrading.tsx`: `Strip` without its "Today" stat, `Meter`, `Positions`, `StopTarget`, `Trades`, `reasonText`), `frontend/src/components/day/useDayLive.ts`, `frontend/src/market.ts`
- Create: `frontend/src/pages/DayHome.tsx`, `frontend/src/pages/InvestingHome.tsx` (the current `Home.tsx` body, renamed)
- Modify: `frontend/src/pages/Home.tsx` (becomes the kind switch)
- Delete: `frontend/src/pages/DayTrading.tsx` (`Watching` and `DayRoot` go; `marketOpen` moves to `market.ts`)
- Test: `frontend/src/pages/DayHome.test.tsx` (port the still-relevant cases from `pages/DayTrading.test.tsx`, then delete that file), `frontend/src/pages/Home.test.tsx`

**Interfaces:**
- Produces: `marketOpen(now: Date): boolean` in `frontend/src/market.ts` (unchanged body). `useDayLive(accountId: number)` → the TanStack query for `getDayLive`, refetching every 60 s while `marketOpen`, re-checking the clock each minute (the logic now in `Live`). `export default function Home()` reads the account's kind from `getAccounts` (`["accounts"]` query) and renders `<DayHome key={id} />` for DAY, `<InvestingHome key={id} />` otherwise (Loading… while accounts load).

- [ ] **Step 1: Write the failing tests** (`DayHome.test.tsx`, fetch stubbed per URL like `Activity.test.tsx`; accounts `[{id: 7, kind: "DAY", name: "Day Test", ...}]`)

```tsx
it("renders a day account on /a/:id with its value, today's P&L, strip, positions, trades and log")
  // findByRole heading "Day Test"; getByText("DAY"); value from dashboard total_cad; today from live pnl_cad;
  // "Daily loss limit", "Open positions", "Today's trades", complementary "What happened"
it("shows the price line as the subtitle")   // "Prices as of 14:59 (15 min delayed) from Yahoo (stand-in)"
it("opens the bracket ticket from Buy")      // click "Buy" → dialog "Buy with a stop and target"
it("charts the 1W range by default")         // fetch called with "/api/accounts/7/history?range=1W"
```
In `Home.test.tsx` add: `it("routes an investing account to the investing layout")` (Signals heading present, no DAY badge).

- [ ] **Step 2: Run to see them fail**

Run: `cd frontend && npx vitest run src/pages/DayHome.test.tsx src/pages/Home.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement** the moves and `DayHome` per the Decisions layout. DayHome wraps itself in `Shell` like InvestingHome; Settings opens `AccountPanel` with `kind="DAY"` in a `Drawer`; Buy opens `BracketTicket` in a `Drawer` titled "Buy with a stop and target"; ScanStrip is passed no `onPick`. Reuse `.value`, `.chart-head`, `.cols` classes; the side column reuses `DayLog` with the `day.logOpen` localStorage toggle.

- [ ] **Step 4: Run the frontend suite and build**

Run: `cd frontend && npm test -- --run && npm run build`
Expected: all pass.

- [ ] **Step 5: Commit** — `feat(home): day accounts open on Home with a day layout`

---

### Task 4: Routing and the grouped switcher

**Files:**
- Modify: `frontend/src/App.tsx` (routes, `RootRedirect`, new `DayRedirect`)
- Modify: `frontend/src/components/Shell.tsx` (`AccountSwitcher`, nav links)
- Modify: `frontend/src/pages/Accounts.tsx:109`, `frontend/src/pages/Strategies.tsx:434` (links to `/a/<id>`)
- Modify: `frontend/src/api.ts` (`AccountSummary` gains `today_change_cad?: string`)
- Modify: `frontend/src/styles.css` (switcher groups, dot, search)
- Test: `frontend/src/App.test.tsx`, `frontend/src/components/Shell.test.tsx`

**Interfaces:**
- Consumes: `marketOpen` (Task 3), `today_change_cad` (Task 1). The switcher links to `/all`; Task 5 adds that route (until then it falls through to `/`).
- Produces: `DayRedirect` (in `App.tsx`): `/day/:accountId` → `/a/:accountId`; `/day` → first DAY account or `/accounts`.

- [ ] **Step 1: Write the failing tests**

`App.test.tsx`:
```tsx
it("redirects /day/7 to /a/7")
it("redirects / to the first account when the last used one is gone")  // localStorage last account = 99, accounts [3, 7]
it("redirects / to a day account when it was the last used")            // last = 7 (DAY) → /a/7
```
`Shell.test.tsx`:
```tsx
it("lists investing and day accounts in groups with today's change")    // menu groups "Investing", "Day trading"; "+$12.00"
it("marks day accounts live while the market is open")                   // vi.setSystemTime to a Tuesday 11:00 Toronto
it("shows a search box over 8 accounts and filters by name")
it("has no Day trading nav item")
```

- [ ] **Step 2: Run to see them fail**

Run: `cd frontend && npx vitest run src/App.test.tsx src/components/Shell.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement** per Decisions (switcher layout, `/` rule, redirects). Every switcher choice calls `setLastAccount(id)` and navigates to `/a/<id>`; "All accounts" navigates to `/all`. The button shows the current account's name and "Investing" / "Day trading" (or "All accounts" on `/all`).

- [ ] **Step 4: Run the frontend suite and build**

Run: `cd frontend && npm test -- --run && npm run build`
Expected: all pass.

- [ ] **Step 5: Commit** — `feat(nav): one account switcher for both kinds; /day redirects to /a`

---

### Task 5: All accounts page

**Files:**
- Create: `frontend/src/pages/AllAccounts.tsx`, `frontend/src/components/Spark.tsx`
- Modify: `frontend/src/App.tsx` (route `/all` → `page(<AllAccounts />)`), `frontend/src/api.ts` (`Overview`, `OverviewAccount`, `OverviewHolding` types; `getOverview()`, `getOverviewHistory(range: HistoryRange, kind?: AccountKind)`), `frontend/src/styles.css`
- Test: `frontend/src/pages/AllAccounts.test.tsx`

**Interfaces:**
- Consumes: `GET /api/overview`, `GET /api/overview/history` (Task 2); `ValueChart` (`points: HistoryPoint[]`); `useStatus()` notifications for Needs attention; `marketOpen` (Task 3).
- Produces: `Spark({ values }: { values: string[] })` — a 90×22 aria-hidden SVG polyline, green when last ≥ first, red otherwise; renders nothing for fewer than 2 values.

- [ ] **Step 1: Write the failing tests**

```tsx
it("shows the combined total, today's change and the chart")
it("groups accounts with subtotals and collapses a group")       // click "Investing" group row → its account rows hidden
it("sorts by today's change")                                     // click "Today" header → first row is the biggest gain
it("filters to day accounts and refetches the chart for DAY")     // toggle "Day" → history called with &kind=DAY
it("writes status text for each kind")                            // "3 holdings · 1 order waiting · auto trading", "0/5 open · 1/10 trades", "Loss limit hit"
it("lists holdings across accounts, top 6 with Show all")
it("lists needs-attention items from notifications, plan items and loss limits, each naming its account")
it("opens an account from its row")                               // link to "/a/7"
```

- [ ] **Step 2: Run to see them fail**

Run: `cd frontend && npx vitest run src/pages/AllAccounts.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement** per Decisions. Group subtotal rows show the API's `groups` values (no money arithmetic in the frontend). Collapsed groups and sort are local state; the kind toggle is saved in `localStorage` (`all.kind`) inside try/catch.

- [ ] **Step 4: Run the frontend suite and build**

Run: `cd frontend && npm test -- --run && npm run build`
Expected: all pass.

- [ ] **Step 5: Commit** — `feat(overview): All accounts page with grouped table, holdings across accounts and attention`

---

### Task 6: Docs and memory

**Files:**
- Modify: `CLAUDE.md` (Architecture: accounts of both kinds on `/a/:id`, `/day` redirects, the overview endpoints and `/all`; the notification link rule), `docs/day-trading.md` (where the live page now lives)
- Modify: memory `invstr-day-trading-deferred.md` (add: no intraday "Today" chart on DayHome)

- [ ] **Step 1: Update the docs** and check `grep -rn "/day/" CLAUDE.md docs/day-trading.md` finds no stale page links.
- [ ] **Step 2: Commit** — `docs: unified accounts`
