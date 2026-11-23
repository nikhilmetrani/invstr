# Strategies and Paper Strategy Tests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Strategies page to build, duplicate, archive and test strategies, per-account automatic trading of signals, and a comparison of the test accounts' results.

**Architecture:** Strategy rules stay `StrategyDef` JSON, now validated and scoped to chosen watchlists. A new `paper/autotrade.py` step in `run_day` turns an auto account's visible signals into ordinary `place_order` orders (sells first, then fundable buys). Results come from pure metric functions in `paper/metrics.py` over trades and snapshot points, served by new strategy and compare routes and shown on a new React page.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, SQLite, pytest; React 19, TanStack Query 5, React Router 7, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-22-invstr-strategies-design.md` (section 8 holds the rulings that settle details; read it).

## Global Constraints

- Follow `CLAUDE.md`: money and shares are `Decimal` (never float), quantized with `cash()`/`px()`/`qty()`; engine functions flush, callers commit; every ledger query filters by `account_id`; don't `func.sum` shares.
- The app never places real orders. Automatic trading only calls `place_order` (paper).
- Imported (`source="IMPORT"`) and manual (`strategy_id IS NULL`) holdings are never sold automatically.
- Backend commands from `backend/`: `.uv/bin/uv run pytest -q`, `.uv/bin/uv run ruff check .`. Frontend from `frontend/`: `npx vitest run`, `npx tsc --noEmit -p .`, `npm run build`.
- Validation limits: indicator periods 2–200; ≤5 conditions per side; stop 0 < x < 100; strategy names 1–60 chars, unique.
- Copy is plain, sentence case; UI uses the existing `PageHeader` and `Drawer` components.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Two strategies in one auto account signalling the same stock on the same day: together they must not exceed the account's concentration cap (Task 3 test `test_fundable_accumulates_exposure_per_symbol`).
2. A paused or archived strategy holding positions must still sell them on its sell rule, in auto and manual accounts (Task 3 tests).
3. Running the same day twice (PARTIAL retry) must not place duplicate auto orders (Task 4 test `test_rerun_places_nothing_twice`).
4. Editing rules on a locked strategy via the API is refused, while rename / lists / pause still work (Task 5 test).
5. An auto account with no cash, or a USD signal with no FX rate, places no buy and the run still ends OK (Task 4 test `test_unfundable_signals_are_left`).

---

### Task 1: Schema and rule validation

**Files:**
- Create: `backend/alembic/versions/0006_strategies.py`
- Modify: `backend/invstr/models.py` (Strategy, Account), `backend/invstr/strategy/rules.py`
- Test: `backend/tests/test_migration_0006.py`, `backend/tests/strategy/test_rules_validation.py`

**Interfaces:**
- Produces: `Strategy.watchlist_ids: list[int]` (JSON, NOT NULL, server default `'[]'`), `Strategy.archived: bool` (NOT NULL, default false), `Strategy.created_at: datetime | None`; `Account.auto_trade: bool` (NOT NULL, default false). `StrategyDef` rejects invalid definitions with pydantic `ValidationError`. Constant `PERIOD_INDICATORS = {"rsi", "sma", "ema", "avg_volume"}` in `rules.py`.

- [ ] **Step 1: Write failing tests.** `test_migration_0006.py` (pattern: `tests/test_migration_0005.py`): upgrading a 0005 DB with one strategy and one account adds the columns with `watchlist_ids == []`, `archived is False`, `created_at` not null, `auto_trade is False`; downgrade drops them. `test_rules_validation.py`:
  - `SEED_RSI_DEF` validates.
  - rsi with `params={}` → error; rsi with period 1 or 201 → error; period 2 and 200 → ok.
  - `close` with `params={"period": 5}` → error.
  - 6 buy conditions → error; 0 → error.
  - `stop_pct` 0 and 100 → error; 0.5 → ok.
- [ ] **Step 2: Run them, expect failures.** `.uv/bin/uv run pytest -q tests/test_migration_0006.py tests/strategy/test_rules_validation.py`
- [ ] **Step 3: Implement.** Migration with `batch_alter_table`, `created_at` set to `CURRENT_TIMESTAMP` for existing rows. Model columns. In `rules.py`: `Operand` validator — PERIOD_INDICATORS require `params == {"period": n}` with 2 ≤ n ≤ 200, other indicators require `params == {}`; `StrategyDef`: `buy_all`/`sell_any` `Field(min_length=1, max_length=5)`, `stop_pct` `Field(gt=0, lt=100)`. Keep `operand_series` defaults as they are.
- [ ] **Step 4: Run the full backend suite**, fix fixtures that build invalid definitions (search tests for `"indicator"` definitions without a period). Expected: all pass, ruff clean.
- [ ] **Step 5: Commit** `feat(strategies): schema for strategy lists, archive and auto trading`.

### Task 2: Strategy service

**Files:**
- Create: `backend/invstr/strategies.py`
- Modify: `backend/invstr/accounts.py` (add `unique_account_name`), `backend/invstr/api/routes_import.py` (`_default_name` uses it)
- Test: `backend/tests/test_strategies.py`

**Interfaces:**
- Consumes: Task 1 columns, `StrategyDef`.
- Produces (all flush, never commit; raise `ValueError` for bad input, `StrategyLocked(ValueError)` for rule edits on a locked strategy, `StrategyInUse(ValueError)` for deleting a traded one):
  - `is_locked(s, strategy_id: int) -> bool` — True if any `Position` (any status) or any `Order` with status FILLED has this `strategy_id`.
  - `create_strategy(s, *, name: str, definition: dict, watchlist_ids: list[int]) -> Strategy`
  - `update_strategy(s, strategy_id: int, *, name: str | None = None, definition: dict | None = None, watchlist_ids: list[int] | None = None, active: bool | None = None) -> Strategy` — a `definition` equal to the stored one is not an edit; narrowing `watchlist_ids` marks this strategy's NEW BUY signals for no-longer-scanned symbols SUPERSEDED.
  - `duplicate_strategy(s, strategy_id: int) -> Strategy` — name `"<name> (copy)"`, then `"<name> (copy 2)"`…; active, not archived.
  - `archive_strategy(s, strategy_id)` (sets `archived=True, active=False`), `restore_strategy(s, strategy_id)` (`archived=False, active=True`).
  - `delete_strategy(s, strategy_id)` — refuses if locked; deletes its signals' actions, nulls `signal_id` and `strategy_id` on orders pointing at it or its signals, deletes signals and `AccountStrategy` rows, then the strategy.
  - `scanned_symbol_ids(s, st: Strategy) -> set[int]` — watchlist items of `st.watchlist_ids`, or of all watchlists when empty.
  - `unique_account_name(s, base: str) -> str` in `accounts.py` — `base`, else `"base 2"`, `"base 3"`…
- Name rules: stripped, 1–60 chars, unique (case-sensitive like accounts); unknown watchlist ids → `ValueError`.

- [ ] **Step 1: Write failing tests** in `test_strategies.py`: create validates definition and name; duplicate names; a FILLED order locks, a CANCELLED one doesn't; `update_strategy(definition=...)` on a locked strategy raises `StrategyLocked` while rename / watchlist_ids / active succeed; narrowing lists supersedes the dropped symbol's NEW BUY signal but not the kept one; duplicate naming sequence; delete of an unlocked strategy removes its signals, signal actions and assignments; delete of a locked one raises `StrategyInUse`; `unique_account_name`.
- [ ] **Step 2: Run, expect failures.**
- [ ] **Step 3: Implement** `strategies.py` and `unique_account_name`; switch `routes_import._default_name` to keep its current output (its tests must still pass — it uses the " (…last4)" suffix, so only reuse the helper where the output is unchanged, otherwise leave it).
- [ ] **Step 4: Run the full suite and ruff.**
- [ ] **Step 5: Commit** `feat(strategies): create, edit, lock, duplicate, archive, delete`.

### Task 3: Signals and sizing per strategy

**Files:**
- Modify: `backend/invstr/engine/signals.py`, `backend/invstr/paper/orders.py` (`place_order`), `backend/invstr/api/routes_orders.py` (`_buy_sizing`, preview response)
- Test: `backend/tests/engine/test_signals_strategies.py`, additions to `backend/tests/api/test_api.py`

**Interfaces:**
- Consumes: `scanned_symbol_ids` (Task 2).
- Produces:
  - `strategy_stop_pct(s, strategy_id: int) -> Decimal` in `signals.py` (from `StrategyDef.stop_pct`).
  - `generate_signals` loops over every strategy (active, paused and archived): BUYs only for `active` ones over `scanned_symbol_ids`; SELLs for owned positions for every strategy; SELLs for imported holdings only for active, assigned ones.
  - `visible_signals`: a SELL whose position `strategy_id == sig.strategy_id` is visible regardless of `Strategy.active`; everything else still needs `active`.
  - `fundable_flags(...)` sizes each BUY with `strategy_stop_pct(sig.strategy_id)` and, within one call, adds each funded signal's planned loss and exposure (CAD) to that symbol's `planned`/`exposure` before sizing the next signal for the same symbol.
  - `suggest(..., stop_pct: Decimal | None = None)` — used instead of the account's when given.
  - `place_order`: a BUY with a signal, `stop_mode == "PCT"` and `stop_value is None` gets the strategy's stop %.
  - Order preview response gains `default_stop_pct: str` — the strategy's stop when `signal_id` is set, else the account's; `_buy_sizing` passes it to `suggest`.

- [ ] **Step 1: Write failing tests:**
  - strategy with `watchlist_ids=[wl2]` signals only wl2's stocks;
  - paused strategy: no BUY, but its owned position gets a SELL that `visible_signals` shows; imported holding gets no SELL from it;
  - archived strategy: same as paused;
  - `test_fundable_accumulates_exposure_per_symbol`: two strategies, same stock, concentration 10%, each alone sizes to 8% → second is marked `NO_ROOM` or sized to the remaining 2%;
  - fundable sizing uses strategy stop 5% vs account 10% (shares double vs the account-stop sizing when risk-bound);
  - `place_order` from a signal with default stop stores `stop_value == 5`;
  - API: preview with `signal_id` returns `default_stop_pct == "5"`; without, the account's.
- [ ] **Step 2: Run, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Full suite and ruff.**
- [ ] **Step 5: Commit** `feat(signals): per-strategy lists, stops, and sells after pausing`.

### Task 4: Automatic trading in the daily run

**Files:**
- Create: `backend/invstr/paper/autotrade.py`
- Modify: `backend/invstr/engine/daily_run.py` (`run_day`), `backend/invstr/accounts.py` (`_EDITABLE` gains `auto_trade`; `update_account` accepts a bool), `backend/invstr/api/schemas.py` (`AccountSettingsBody.auto_trade: bool | None`), `backend/invstr/api/routes_accounts.py` (`_settings_view` returns `auto_trade`)
- Test: `backend/tests/paper/test_autotrade.py`, `backend/tests/engine/test_daily_run.py` additions

**Interfaces:**
- Consumes: `visible_signals`, `fundable_flags`, `place_order`, `OrderRequest`, `strategy_stop_pct`.
- Produces: `auto_trade(s, d: date, *, account_id: int) -> list[str]` — places orders, returns notes for the run message (e.g. `"auto: skipped AAA sell: sell order 12 is already pending"`). `now = datetime.combine(d, RUN_TIME, tzinfo=TORONTO)` (import `RUN_TIME` from `invstr.calendar`). Sells first: MARKET DAY sell of all shares for each visible SELL whose position is owned by the signal's strategy and `source == "APP"`. Then buys: `fundable_flags(visible BUYs, d)`, each `fundable` view → MARKET DAY buy of `view.sizing.shares` with `signal_id`. `ValueError`/`DuplicateOrder` from one order → note, continue.
- `run_day`: after `generate_signals`, for each account with `auto_trade` (id order) `notes += auto_trade(s, d, account_id=...)`, then snapshots. Notes go in the Run message but don't make it PARTIAL.

- [ ] **Step 1: Write failing tests** (`test_autotrade.py`, using `tests/paper/helpers.py`):
  - buys strongest first while cash lasts; the order has `signal_id`, `strategy_id`, `stop_value` = strategy stop, `fill_on` = next session after `d`;
  - sells an owned position on its SELL; never sells an imported or manual one;
  - account with `auto_trade` off: no orders;
  - `test_unfundable_signals_are_left`: zero cash → no buys; USD signal with no FX → no buy; no exception;
  - `test_rerun_places_nothing_twice`: calling `auto_trade` twice for the same day places each order once.
  - daily run: a two-day catch-up where day 1 signals a buy → day 2's run fills it at day 2's open.
  - API: `PUT settings {"auto_trade": true}` round-trips.
- [ ] **Step 2: Run, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Full suite and ruff.**
- [ ] **Step 5: Commit** `feat(autotrade): accounts can trade their signals automatically`.

### Task 5: Metrics and API

**Files:**
- Create: `backend/invstr/paper/metrics.py`, `backend/invstr/api/routes_strategies.py`
- Modify: `backend/invstr/api/app.py` (include router), `backend/invstr/api/routes_settings.py` (remove the old `GET /api/strategies`, now served by the new router with a compatible superset), `backend/invstr/api/schemas.py`
- Test: `backend/tests/paper/test_metrics.py`, `backend/tests/api/test_strategies_api.py`

**Interfaces:**
- Consumes: Task 2 service, Task 4 `auto_trade` field, valuation helpers (`twr` points, `account_value`).
- Produces in `metrics.py` (pure, no account knowledge):
  - `@dataclass TradeStats: closed: int, win_rate: Decimal | None, avg_gain_pct: Decimal | None, avg_loss_pct: Decimal | None, realized_cad: Decimal`
  - `trade_stats(trades: list[Trade]) -> TradeStats` — SELL trades only; win = `realized_pnl > 0`; % = `realized_pnl / (avg_cost × shares) × 100` (skip trades with `avg_cost is None` for %); CAD = Σ `realized_pnl × fx_rate`; percentages to 2 dp.
  - `cumulative_returns(points: list[tuple[date, Decimal, Decimal]]) -> list[tuple[date, Decimal]]` — (date, total_cad, net_deposits_cad) → cumulative chained return in %, 0 at the first point; same link formula as `valuation._chain` and the same deposit handling as `twr` (reuse its point source).
  - `max_drawdown(series: list[tuple[date, Decimal]]) -> Decimal` — largest peak-to-trough fall of `(1+r)` in %, as a non-positive number; 0 for empty.
- Routes (`routes_strategies.py`, prefix `/api`):
  - `GET /strategies?archived=false|true` → `[{id, name, definition, watchlist_ids, active, archived, locked, accounts: [{id, name}], stats: TradeStats, open_value_cad}]`. Account settings' strategy checkboxes keep working from `id`/`name`; the frontend filters out archived.
  - `POST /strategies` {name, definition, watchlist_ids} → 201; `PUT /strategies/{id}` partial {name?, definition?, watchlist_ids?, active?} → 409 on `StrategyLocked`, 422 on `ValueError`; `POST /strategies/{id}/duplicate` → 201; `POST /strategies/{id}/archive`, `/restore`; `DELETE /strategies/{id}` → 204, 409 on `StrategyInUse`; 404 for unknown ids.
  - `POST /strategies/{id}/test` {name?: str, starting_cash_cad?: Decimal} → 201 `{account_id, name}`: `create_account(unique_account_name(name or strategy.name), platform="Paper test", starting_cash_cad=cash or app setting)`, `set_account_strategies(s, id, [strategy_id])`, `auto_trade=True`. 409 for an archived strategy.
  - `GET /compare?include_all=false` → `[{account_id, name, strategies: [names], auto_trade, series: [{date, return_pct}], return_pct, max_drawdown_pct, stats: TradeStats, invested_pct}]` over auto accounts (all with `include_all=true`); trade stats over the account's strategy-owned positions; `invested_pct` = open holdings value / total on the latest snapshot day; accounts without snapshots have empty series and null figures.

- [ ] **Step 1: Write failing tests.** Metrics: a win of +10% and a loss of −5% → `closed=2, win_rate=50.00, avg_gain_pct=10.00, avg_loss_pct=-5.00`; USD trade converted by `fx_rate`; series [100, 110, 99] with no deposits → [0, 10, −1] and drawdown −10.00; a deposit mid-series doesn't move the return. API: CRUD happy paths and each error code above; test endpoint creates an auto account with only that strategy and the default starting cash; compare lists only auto accounts by default and all with `include_all=true`; the existing account-settings tests still pass.
- [ ] **Step 2: Run, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Full suite and ruff.**
- [ ] **Step 5: Commit** `feat(strategies): strategy and comparison API`.

### Task 6: Strategies page and builder

**Files:**
- Create: `frontend/src/pages/Strategies.tsx`, `frontend/src/pages/Strategies.test.tsx`, `frontend/src/strategyText.ts` (+ `strategyText.test.ts`)
- Modify: `frontend/src/api.ts`, `frontend/src/App.tsx` (route `/strategies`), `frontend/src/components/Shell.tsx`, `frontend/src/pages/Accounts.tsx` (Settings link on phones; hide archived strategies; "Trade signals automatically" checkbox in `SettingsPanel`), `frontend/src/styles.css`

**Interfaces:**
- Consumes: Task 5 routes, `auto_trade` in account settings.
- Produces: `describeStrategy(def: StrategyDef): string` → e.g. `"Buy when RSI 14 < 30 · Sell when RSI 14 > 70 · Stop 10%"` (ops: above `>`, below `<`, crosses above `crosses above`, crosses below `crosses below`; indicator labels RSI, SMA, EMA, Close, Open, High, Low, Volume, Avg volume; multiple rows joined with " and " for buy, " or " for sell). API types `StrategyDef`, `Condition`, `Operand`, `StrategyRow`, `TradeStats`, `CompareRow` and calls `getStrategiesFull(archived)`, `createStrategy`, `updateStrategy`, `duplicateStrategy`, `archiveStrategy`, `restoreStrategy`, `deleteStrategy`, `testStrategy`, `getCompare(includeAll)`.
- Page: `PageHeader` "Strategies" with "New strategy" (primary). One card per strategy: name, `describeStrategy`, lists ("All watchlists" or names), accounts using it, stats line, a Pause switch, actions Edit (or "Rules locked — duplicate to change" when locked: Edit then only allows name/lists), Duplicate, Test this strategy, Archive (locked) or Delete (unlocked, with a confirm). An "Archived" toggle lists archived ones with Restore.
- Builder `Drawer`: name; "Buy when all of" and "Sell when any of" condition rows `[indicator][period if needed] [op] [Number|indicator][value or period]`, add/remove (1–5); stop %; "Stocks to scan" — All watchlists or checkboxes; hint "Signals are ranked by how far past the first buy rule the stock is."; Save shows API errors.
- Test drawer: account name (default strategy name), starting cash (placeholder "Default"), "Start test" → closes and refreshes compare.
- Nav: sidebar order Home, Activity, Watchlists, Strategies, Accounts, Settings; phone tab bar Home, Activity, Lists, Strategies, Accounts (Settings hidden from the tab bar via a flag on the link).

- [ ] **Step 1: Write failing tests:** `describeStrategy(SEED)` exact string; page lists strategies with description; builder creates a strategy (POST body checked) and blocks Save with 0 sell rows; locked strategy's edit hides rule editing; Delete asks before calling DELETE; Test this strategy posts `{name, starting_cash_cad}`; account settings toggle sends `auto_trade`; Shell renders "Strategies" in both navs and no Settings in the tab bar.
- [ ] **Step 2: Run, expect failures.** `npx vitest run`
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** `npx vitest run`, `npx tsc --noEmit -p .`, `npm run build` all pass.
- [ ] **Step 5: Commit** `feat(ui): strategies page, builder and strategy tests`.

### Task 7: Compare section and Home line

**Files:**
- Create: `frontend/src/components/CompareChart.tsx`
- Modify: `frontend/src/pages/Strategies.tsx` (Compare section below the cards), `frontend/src/pages/Home.tsx`, tests for both

**Interfaces:**
- Consumes: `getCompare`, dashboard data (add `auto_trade: boolean` to the dashboard `account` object in `routes_dashboard.py` and its type).
- Compare: heading "Compare"; "Include all accounts" checkbox; range tabs (1M, 3M, 1Y, All — same as Home) that cut each series by date and rebase it to 0% at the first point in range; `CompareChart` draws one SVG line per account (series colors from a fixed list of 6 tokens defined in `theme.css` for light and dark), a legend whose items toggle lines; table columns: Account, Strategies, Return, Largest drop, Trades, Win rate, Avg gain, Avg loss, In holdings — "—" for nulls. Empty state: "No strategy tests yet. Use Test this strategy on a strategy to start one."
- Home: when `account.auto_trade`, under the signals heading: "Trades its signals automatically. Signals left here weren't bought (not enough cash or room)."

- [ ] **Step 1: Write failing tests:** compare table renders a row per account with formatted figures; legend click hides a line; range tab rebases (series [0,10,−1] cut to the last two points → [0, −10.00]); empty state copy; Home shows the auto line only for auto accounts. Backend: dashboard returns `auto_trade`.
- [ ] **Step 2: Run, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** frontend checks plus backend suite and ruff.
- [ ] **Step 5:** Update `CLAUDE.md` (strategies: lists, lock, pause/archive sells, strategy stop; automatic trading step in the daily run pipeline) and commit `feat(ui): compare strategy tests`.
