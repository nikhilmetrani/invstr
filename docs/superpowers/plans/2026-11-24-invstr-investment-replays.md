# Investment-Strategy Replays Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replay an investment strategy over the last 1–36 months through the daily pipeline, against buy-and-hold, and let every replay (investment or day) choose its stock list.

**Architecture:** Replays of both kinds share one table (`day_replays`, gaining `kind`), one machinery module (progress, stop, one-at-a-time, accounts, stock lists) and one API (`/api/replays`). An investment replay gets its prices first (batched daily history into `bars`, FX coverage), then walks each run day for a hidden REPLAY account: fills, stops, the replay's own signals (rows in `signals` scoped by `replay_id`), the same trading code as `auto_trade`, a snapshot. Live code ignores replay signals and REPLAY accounts everywhere.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, SQLite; pandas; yfinance, ib_async; React 19 + TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-investment-replays-design.md`

## Global Constraints

- The app never places real orders; IBKR stays read-only; replays use IBKR client id +5.
- Money is `Decimal` (`cash()`, `px()`); shares `Decimal` to 4 places (`qty()`); never float for money; don't sum TEXT in SQL.
- Engine functions flush; callers commit. A replay commits at most once per replayed day and never holds a write across a network call.
- Migrations: Alembic, this plan adds **0013** only.
- REPLAY accounts and replay signals never appear in, or change, live data: Home, Signals, Holdings, live Compare rows, Claude scorecard, rule locking, the daily run.
- One replay at a time across both kinds (`ALREADY_RUNNING = "a replay is already running"`).
- Investment replay: months 1–36, default 6; starting cash default C$25,000 and US$25,000; "settings from" copies `risk_pct, concentration_pct, stop_pct, commission_per_trade, fx_fee_kind, fx_fee_value` from an INVESTING account.
- Stock list values: `"STRATEGY"` (UI "The strategy's stocks") and `"BROADER"` (UI "A broader list (S&P 500 + TSX 60)"). Default `STRATEGY`, except a day strategy with `use_scan`, default `BROADER`.
- Buy-and-hold: neither side counts dividends; valued on stored `close`; equal CAD weight over the replay's stock list at the first day's close; no fees.
- Copy is plain sentence case; UI actions sit in the drawer action bar (`DrawerActions`); status areas have fixed height.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Don't commit `docker-compose.yml`.
- Backend commands from `backend/`: `.uv/bin/uv run pytest -q`, `.uv/bin/uv run ruff check .`. Frontend from `frontend/`: `npm test -- --run`, `npx tsc --noEmit -p .`, `npm run build`.

## Review Focus

1. A replay whose strategy is paused or archived still buys (live gating needs active + assigned) — Task 4 test `test_replay_signals_trade_even_when_the_strategy_is_paused`.
2. A live run on a day with an investment replay's positions open: no live SELL signals for them, no extra fetches — Task 1 tests.
3. The strategy is edited while a replay runs: the replay keeps the rules it started with — Task 5 test `test_replay_uses_the_rules_it_started_with`.
4. A broader-list stock Yahoo and IBKR both lack: dropped and named in the note, replay still DONE — Task 5 test `test_stock_without_prices_is_dropped_and_noted`.
5. Deleting a replay (or its strategy) removes its signals and their actions, no FK errors — Task 1 test `test_deleting_a_replay_removes_its_signals`.

---

### Task 1: Schema 0013 and live isolation

**Files:**
- Create: `backend/alembic/versions/0013_investment_replays.py`, `backend/tests/test_migration_0013.py`
- Modify: `backend/invstr/models.py` (DayReplay, Signal), `backend/invstr/engine/signals.py` (`_upsert`, `generate_signals`, `visible_signals`), `backend/invstr/engine/daily_run.py` (`_day_symbols`), `backend/invstr/strategies.py:151`, `backend/invstr/mcp/read_tools.py:232`, any other `select(Signal)` in `invstr/` (grep), `backend/invstr/day/replay.py` (`delete_replay`), `backend/invstr/strategies.py` (`delete_strategy`)
- Test: `backend/tests/engine/test_replay_isolation.py`

**Interfaces:**
- Produces: `DayReplay.kind: str` ("DAY"|"INVESTING", default "DAY"), `DayReplay.stocks: str` ("STRATEGY"|"BROADER", default "STRATEGY"), `DayReplay.definition: dict | None` (JSON copy of the strategy's definition at start), `DayReplay.months: int | None`, `DayReplay.cash_cad: Decimal | None`, `DayReplay.cash_usd: Decimal | None` (DecimalText); `Signal.replay_id: int | None` (FK `day_replays.id`).
- Produces: `_upsert(..., replay_id: int | None = None)` — the key and the SUPERSEDED update both include `Signal.replay_id == replay_id` / `IS NULL`.
- Produces: `visible_signals(s, *, account_id, today, replay_id: int | None = None)` — with `replay_id`, reads only that replay's NEW signals and skips the active/assigned checks for BUYs; without it, reads only `replay_id IS NULL`.

- [ ] **Step 1: Write failing tests** in `tests/engine/test_replay_isolation.py`:
  - `test_live_signals_ignore_replay_account_positions` — a REPLAY account (create_account kind="REPLAY") holding an OPEN APP position owned by an active, assigned INVESTING strategy whose sell rule fires on day d: `generate_signals(s, d, late=False)` returns no SELL for it.
  - `test_daily_fetch_list_ignores_replay_accounts` — that position's symbol and a PENDING order of the REPLAY account on another symbol are not in `_day_symbols(s)`.
  - `test_replay_and_live_signals_coexist_and_stay_apart` — a live BUY signal and a replay BUY (`replay_id=rep.id`) with the same (run_date, strategy, symbol) both insert; `visible_signals(s, account_id=live_acc, today=d)` returns only the live one; `visible_signals(..., account_id=replay_acc, replay_id=rep.id)` only the replay one; a later live `_upsert` doesn't supersede the replay signal.
  - `test_deleting_a_replay_removes_its_signals` — replay signals with a SignalAction and an Order referencing them: `delete_replay` then `delete_strategy` of an untraded strategy succeed, and no Signal with that `replay_id` remains.
  - In `tests/test_migration_0013.py`: `test_0013_adds_and_drops_replay_columns_and_signal_scope` — new columns present after upgrade, absent after `_downgrade(eng, "0012")` (pattern: `tests/test_migration_0012.py`).
- [ ] **Step 2: Run** `.uv/bin/uv run pytest -q tests/engine/test_replay_isolation.py tests/test_migration_0013.py` — expect failures.
- [ ] **Step 3: Migration 0013.** Add the DayReplay columns (`kind` and `stocks` NOT NULL with server defaults `'DAY'` / `'STRATEGY'`), `signals.replay_id` (batch_alter_table), drop `uq_signals_buy`/`uq_signals_sell` and recreate them with `AND replay_id IS NULL` in `sqlite_where`; add `uq_replay_signals_buy (replay_id, run_date, strategy_id, symbol_id) WHERE side='BUY' AND replay_id IS NOT NULL` and `uq_replay_signals_sell (replay_id, run_date, strategy_id, position_id) WHERE side='SELL' AND replay_id IS NOT NULL`. Mirror the indexes in `Signal.__table_args__`.
- [ ] **Step 4: Isolation.** Live queries: `generate_signals` and `_day_symbols` join `Account` and exclude `kind == "REPLAY"` for positions and orders; every live `select(Signal)` adds `Signal.replay_id.is_(None)`; `_upsert` and `visible_signals` as in Interfaces. Deletion: `delete_replay` deletes the replay's SignalActions and Signals after `delete_account`; `delete_strategy` keeps working when replay signals exist (its `sig_ids` query already covers them by `strategy_id`; check the order of deletes against orders' `signal_id` FK).
- [ ] **Step 5: Run** the two test files, then the full backend suite and ruff — all pass.
- [ ] **Step 6: Commit** `feat(replays): schema 0013, replay-scoped signals, REPLAY accounts out of the live run`.

### Task 2: Shared replay machinery and the stock-list choice for day replays

**Files:**
- Create: `backend/invstr/replays/__init__.py`, `backend/invstr/replays/common.py`
- Modify: `backend/invstr/day/replay.py`, `backend/invstr/api/routes_day.py` (imports only), `backend/invstr/mcp/write_tools.py` (imports only), `backend/invstr/api/app.py` (`fail_interrupted` import)
- Test: `backend/tests/day/test_replay.py` (add), `backend/tests/replays/test_common.py` (do NOT add an `__init__.py` named `mcp`; `tests/replays/__init__.py` is fine)

**Interfaces (move from `day/replay.py` to `replays/common.py`, behaviour unchanged):**
- `BUSY`, `ALREADY_RUNNING`, `INTERRUPTED`, `KEPT`, `STOPPED_BEFORE`, `START_CASH`, `_COPIED_ACCOUNT_FIELDS`, `ReplayError`, `Stopped` (was `_Stopped`), `check_stop(s, replay_id) -> None`, `begin(s, rep, text, total, span, unit) -> None`, `advance(s, rep, done) -> None`, `busy(s) -> bool`, `get_replay(s, replay_id) -> DayReplay` (was `_replay`), `stop_replay`, `delete_replay`, `fail_interrupted`, `give_way(clock, sleep) -> None` (DAY_LOCK wait during market hours).
- New: `run_replay_job(session_factory, replay_id, body: Callable[[Session, DayReplay], int]) -> None` — QUEUED→RUNNING, honours `stop_requested` before start (STOPPED, `STOPPED_BEFORE`), calls `body` (returns days done so far through a mutable holder or attribute, implementer's choice), maps `Stopped` → STOPPED with the existing messages, other exceptions → FAILED with the text; `day.replay.run_replay` becomes a thin caller (signature unchanged).
- New: `make_replay_account(s, *, strategy, start: date, name: str, cash: tuple[tuple[str, Decimal], ...], settings_account_id: int | None, kind: str) -> Account` — REPLAY account, cash deposited `start - 1 day`, auto trade on, only this strategy; copies `_COPIED_ACCOUNT_FIELDS` from `settings_account_id` (must be `kind`: DAY for day replays, INVESTING for investment) — day replays keep copying day settings as today.
- New: `strategy_stocks(s, st) -> set[int]` = `scanned_symbol_ids(s, st)`; `starter_stocks(s, currencies: set[str]) -> set[int]` (creates missing STARTER_LIST symbols, as `_candidates` does today; never adds them to a watchlist).
- `day.replay.start_replay(..., stocks: str | None = None)` stores `stocks` (None → default rule in Global Constraints); `rep.kind = "DAY"`.
- Day stock lists: scan strategy — candidates = `STRATEGY`: `strategy_stocks` in its markets; `BROADER`: today's `_candidates` (strategy stocks ∪ every DayScan stock ∪ starter list). Non-scan strategy — watched stocks = `STRATEGY`: `watchlist_symbols` (live rule); `BROADER`: that ∪ `starter_stocks` in its markets.

- [ ] **Step 1: Failing tests** (add to `tests/day/test_replay.py`):
  - `test_scan_replay_with_the_strategys_stocks_ranks_only_those` — STARTER_LIST monkeypatched to `[("NEWCO","USD","NASDAQ")]`, `stocks="STRATEGY"`: NEWCO never fetched (daily or minute) and no NEWCO symbol created.
  - `test_default_stock_list` — scan strategy → `rep.stocks == "BROADER"`; non-scan → `"STRATEGY"`; explicit value kept; unknown value raises `ValueError("stocks must be STRATEGY or BROADER")`.
  - `test_non_scan_broader_watches_the_starter_list` — a starter stock with minute bars that cross the rule is traded.
- [ ] **Step 2: Run** — new tests fail, existing pass.
- [ ] **Step 3: Extract `replays/common.py`** and update imports; then add `stocks`. All existing replay tests keep passing unchanged except imports of moved names.
- [ ] **Step 4: Run** `tests/day tests/api/test_day_api.py tests/mcp_tools` (whatever the MCP test dir is) and full suite + ruff.
- [ ] **Step 5: Commit** `refactor(replays): shared machinery; day replays choose their stock list`.

### Task 3: Batched full daily history

**Files:**
- Modify: `backend/invstr/data/yahoo.py`, `backend/invstr/data/ibkr.py`, `backend/invstr/data/store.py`
- Test: `backend/tests/data/test_yahoo_daily_many.py` (add), `backend/tests/data/test_store_history.py` (new)

**Interfaces:**
- `YahooSource.fetch_bars_many(refs: list[SymbolRef], start: date, end: date) -> dict[SymbolRef, list[Bar]]` — one `yf.download` (`auto_adjust=False`, `group_by="ticker"`), full `Bar`s with `adj_close`, NaN rows dropped (`_num`), missing tickers left out; raises `SourceUnavailable` on a failed download.
- `IbkrSource.fetch_bars_many(refs, start, end) -> dict[SymbolRef, list[Bar]]` — `fetch_bars`' work for each ref over ONE `_run` connection; a failing ref is left out.
- `store.store_history(s, symbol: Symbol, bars: list[Bar], source: str) -> int` — only for a symbol with no stored bar (raises `ValueError("symbol already has bars")` otherwise); stores finite bars (`_finite`, `_to_row`); flushes; returns rows stored. This is the "no stored history" branch of `ensure_bars`, so `bars` keeps its invariant (a symbol's history starts with a full fetch).
- `store.fetch_history_many(sources, refs, start, end) -> dict[SymbolRef, tuple[list[Bar], str]]` — first source with bars per ref; sources with `fetch_bars_many` take the batch, others `fetch_bars` per ref (pattern: `day.replay.fetch_daily`).

- [ ] **Step 1: Failing tests:** `test_fetch_bars_many_reads_full_bars_in_one_batch` (monkeypatched `yf.download`, as in `test_yahoo_daily_many.py`, asserting `adj_close` and `high/low` carried and a NaN row dropped); `test_ibkr_fetch_bars_many_uses_one_connection` (FakeIB pattern from `tests/day/test_ibkr_intraday.py`); `test_store_history_only_for_symbols_without_bars`; `test_fetch_history_many_falls_back_per_stock`.
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** — pass, plus full suite and ruff.
- [ ] **Step 5: Commit** `feat(data): batched full daily history for replays`.

### Task 4: Replay signals and shared trading

**Files:**
- Modify: `backend/invstr/engine/signals.py`, `backend/invstr/paper/autotrade.py`
- Test: `backend/tests/engine/test_replay_signals.py`

**Interfaces:**
- `strategy_series(sd: StrategyDef, df: pd.DataFrame) -> pd.DataFrame` in `engine/signals.py` — columns `buy` (bool), `sell` (bool), `rank` (float|NaN), `ind` (first buy operand) computed once over a whole frame with the live `buy_mask`, `sell_mask`, `strength`, `operand_series`. Indicators are causal, so row *d* depends only on rows ≤ *d*.
- `replay_signals(s, d: date, *, replay_id: int, strategy_id: int, sd: StrategyDef, account_id: int, series: dict[int, pd.DataFrame]) -> list[Signal]` — BUY for each symbol whose `series[sid]` has row *d* with `buy` and a finite `rank`; SELL for each OPEN position of `account_id` owned by `strategy_id` without a PENDING sell whose symbol's `sell` is true on *d*; written with `_upsert(..., replay_id=replay_id)`, `close` from the stored bar of *d*.
- `trade_signals(s, d: date, *, account_id: int, signals: list[Signal]) -> list[str]` in `paper/autotrade.py` — the body of `auto_trade` after it computes `signals` (sells of positions the strategy owns, then `fundable_flags` buys strongest first, MARKET DAY orders at `RUN_TIME`, refusals as notes). `auto_trade` = auto-trade check + `trade_signals(s, d, account_id=..., signals=visible_signals(s, account_id=..., today=d))`.

- [ ] **Step 1: Failing tests:**
  - `test_strategy_series_matches_the_live_daily_check` — for SEED_RSI_DEF on `make_bars` data, for each of the last 30 days `series.loc[d, "buy"] == bool(buy_mask(sd, get_frame(s, sid, d)).loc[d])` and the same for `sell` (use ≥ 450 bars so the 400-row live window is full).
  - `test_replay_signals_trade_even_when_the_strategy_is_paused` — paused, archived strategy; replay account; `replay_signals` then `trade_signals(..., signals=visible_signals(s, account_id=acc, today=d, replay_id=rep.id))` places a BUY order with `signal_id` of the replay signal; next day `fill_orders_for` fills it.
  - `test_auto_trade_unchanged` — existing `tests/paper` autotrade tests pass untouched (run them).
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** — pass; full suite; ruff.
- [ ] **Step 5: Commit** `feat(replays): replay-scoped signals and trade_signals shared with auto trading`.

### Task 5: The investment replay

**Files:**
- Create: `backend/invstr/paper/replay.py`
- Modify: `backend/invstr/day/replay.py` (`replay_result` dispatches by kind, or move results into `replays/common.py`)
- Test: `backend/tests/paper/test_invest_replay.py`

**Interfaces:**
- `start_invest_replay(s, strategy_id, *, months=6, stocks="STRATEGY", cash_cad=Decimal(25000), cash_usd=Decimal(25000), account_id=None, created_by=None, reason=None, today: date) -> DayReplay` — INVESTING strategies only (`ValueError("only investment strategies can be replayed here")`), months 1–36 (`ValueError("months must be between 1 and 36")`), cash ≥ 0 and not both 0, one at a time; `start` = first run day (`is_run_day`) on or after `today` minus `months` calendar months, `end` = last run day before `today`; stores `kind="INVESTING"`, `definition` copy, `months`, cash, `stocks`; account via `make_replay_account` (name `"Replay: {strategy} {start}–{end}"`, `unique_account_name`).
- `run_invest_replay(session_factory, replay_id, *, daily_sources: list, clock=None, sleep=time.sleep) -> None` — via `run_replay_job`.
- Phase 1 (`begin`/`advance`, spans: history (0, 30), FX (30, 35), replaying (35, 100)):
  - Stock list: `strategy_stocks(s, st)` (`STRATEGY`) or that ∪ `starter_stocks(s, {"CAD","USD"})` (`BROADER`).
  - Covered = has bars and `max(date) >= end - 5 days`. Uncovered with no bars → `fetch_history_many(daily_sources, refs, end - HISTORY_DAYS, end)` in batches of 100, `store_history` each, commit per batch; uncovered with stale bars → `ensure_bars` per stock. All bar writes for a batch happen while holding `RUN_LOCK` (acquire with the existing wait-then-`ReplayError("daily run busy")` pattern, 600 s), network calls outside any pending write.
  - FX: if `fx_on_or_before(s, start)` is None or any replayed day lacks a rate within 5 days, fetch `fetch_usd_cad(start - 10 days, end)` from the daily sources and store as `ensure_fx` does.
  - Stocks with no bar on or before `end` after this: dropped, listed in `source_note` as `"No prices for X, Y; left out"`.
- Phase 2: `series` = `strategy_series` per stock on `get_frame(s, sid, end, lookback=400 + sessions in range)`; for each run day *d*, oldest first: `fill_orders_for(s, d, fx, account_id=acc)`, `process_stops(...)`, `replay_signals(...)`, `trade_signals(..., signals=visible_signals(s, account_id=acc, today=d, replay_id=rep.id))`, `snapshot(...)`; commit; `check_stop`; `advance`. `fx` is `fx_on_or_before(s, d)` as an `FxResult`. The strategy rules come from `rep.definition`, never the live strategy row. After the last day: cancel the account's PENDING orders (`cancel_order`), note `"N orders still pending at the end were cancelled"` in `message`.
- Results: `replay_result` for INVESTING returns the common fields plus `kind`, `stocks`, `months`, `series` (`[{date, return_pct}]` from `cumulative_returns` of snapshots), `buy_and_hold: {return_pct, largest_drop_pct, series}` (algorithm below), `trades_per_month`, `months_rows: [{month: "YYYY-MM", trades, pnl_cad}]`; `replay_month(s, replay_id, month: str) -> list[dict]` (same shape as `replay_day`).

Buy-and-hold:
```
total_cad = cash_cad + cash_usd * fx(start)
holders   = stocks with a bar on start;  per = total_cad / len(holders)
shares_i  = per / (close_i(start) * (fx(start) if USD else 1))
value(d)  = Σ shares_i * last_close_on_or_before(i, d) * (fx(d) if USD else 1)
series    = [(d, (value(d) / total_cad - 1) * 100)]   # Decimal, as cumulative_returns gives
largest_drop = max_drawdown(series)
```

- [ ] **Step 1: Failing tests** (fixtures: two stocks with `make_bars` ≥ 450 days, one USD; rates; an INVESTING strategy with a simple close-above rule):
  - `test_replay_trades_like_the_daily_pipeline` — a buy on day *d* (signal on *d*'s close) fills at *d+1*'s open, its stop is the strategy's stop %, the snapshot count equals the run days + 1.
  - `test_replay_uses_the_rules_it_started_with` — edit the strategy's definition after `start_invest_replay`; trades follow the original.
  - `test_buy_and_hold_line` — known closes → exact `return_pct` (e.g. both stocks +10% → `"10.00"`), and USD converted at each day's rate.
  - `test_broader_list_fetches_history_once_in_batches` — STARTER_LIST monkeypatched to 3 stocks without bars, a batch source: one batch call, rows in `bars`, a second replay fetches nothing.
  - `test_stock_without_prices_is_dropped_and_noted` — status DONE, note names it.
  - `test_pending_orders_at_the_end_are_cancelled`, `test_stop_between_days_keeps_days_replayed`, `test_live_data_untouched` (after a replay: `visible_signals` for a live account unchanged, `generate_signals` output unchanged, `is_locked(strategy)` False).
  - `test_validation` — kind, months bounds, cash, settings account kind.
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** — pass; full suite; ruff.
- [ ] **Step 5: Commit** `feat(replays): investment strategy replays with buy-and-hold`.

### Task 6: API and Claude tools

**Files:**
- Modify: `backend/invstr/api/routes_day.py` (move replay routes out), `backend/invstr/api/schemas.py`, `backend/invstr/services/day.py` → replay views move to `backend/invstr/services/replays.py`, `backend/invstr/api/app.py`, `backend/invstr/mcp/read_tools.py`, `backend/invstr/mcp/write_tools.py`
- Create: `backend/invstr/api/routes_replays.py`
- Test: `backend/tests/api/test_replays_api.py` (move day replay API tests from `test_day_api.py` here, re-pathed), MCP tests for the tools

**Interfaces:**
- Router prefix `/api/replays` (registered before the SPA catch-all, like other routers); `/api/day/replays*` removed.
  - `GET /api/replays?kind=DAY|INVESTING` (no kind = all, newest first) → `replay_result` rows.
  - `POST /api/replays` body `ReplayBody {strategy_id, days?: int, months?: int, stocks?: "STRATEGY"|"BROADER", cash_cad?: Decimal, cash_usd?: Decimal, account_id?: int}` — the strategy's kind picks `start_replay` (days) or `start_invest_replay` (months, cash); 201; errors as today (404 unknown, 409 busy, 422 invalid). Launch thread: `launch_replay(state, id)` dispatches by `rep.kind`, investment with `daily_sources=state.replay_daily_sources`.
  - `GET /api/replays/{id}`, `POST /api/replays/{id}/stop`, `DELETE /api/replays/{id}`, `GET /api/replays/{id}/days/{day}`, `GET /api/replays/{id}/months/{YYYY-MM}`.
- MCP: `list_replays`/`get_replay` return both kinds (`get_replay(replay_id, day=None, month=None)`); `start_replay` takes `strategy_id, reason, days=20, months=6, stocks=None, cash_cad=None, cash_usd=None, account_id=None` and dispatches by kind; summary names kind, period, stock list; two-step unchanged.

- [ ] **Step 1: Failing tests:** start an investment replay via API (body with months/stocks/cash) → 201 and `kind == "INVESTING"`; `?kind=` filter; month drill-down; stop/delete on the new paths; old `/api/day/replays` → 404 (falls to SPA? assert not 2xx JSON replay); MCP `start_replay` preview summary for an investment strategy mentions "6 months" and the stock list.
- [ ] **Step 2–4:** run, implement, run full suite + ruff.
- [ ] **Step 5: Commit** `feat(replays): /api/replays for both kinds; Claude can start investment replays`.

### Task 7: Replay UI for investment strategies, stock choice everywhere, docs

**Files:**
- Modify: `frontend/src/api.ts`, `frontend/src/components/ReplayPanel.tsx`, `frontend/src/components/ReplayPanel.test.tsx`, `frontend/src/pages/Strategies.tsx`, `frontend/src/pages/Strategies.test.tsx`, `docs/day-trading.md`, `CLAUDE.md`
- Create: `docs/replays.md` (user note: how investment replays work, buy-and-hold, dividends left out of both, survivorship note)

**Interfaces:**
- `api.ts`: replay functions re-pathed to `/api/replays`; `startReplay(body: {strategy_id; days?; months?; stocks?; cash_cad?; cash_usd?; account_id?})`; `getReplays(kind?)`; `getReplayMonth(id, month)`; `ReplayRow` gains `kind`, `stocks`, `months: number | null`, `series?`, `buy_and_hold?: {return_pct; largest_drop_pct; series}`, `trades_per_month?`, `months_rows?`.
- `ReplayPanel({ strategyId, kind })`: start form — DAY: trading days (as today); INVESTING: months (1–36, default 6), starting cash CAD and USD (default 25000 each), settings from (INVESTING accounts, optional). Both: stock list radio (labels from Global Constraints; default per rule; for a non-scan day strategy with BROADER, note "Watching about 560 stocks minute by minute takes much longer."; for INVESTING with months > 3 and BROADER, note "The broader list is today's index members, so it still favours stocks that survived."). Result for INVESTING: return vs buy-and-hold line (both with largest drop), the chart Compare uses (reuse/extract its chart component) with two lines "Replay" and "Buy and hold", month table with trade drill-down; note "Estimate. Dividends are left out of both." Progress, Stop, delete as today.
- `Strategies.tsx`: investment cards get `Replay` (icon `refresh`) opening the drawer `Replay {name}` with `kind="INVESTING"`; the Investing tab shows `ReplayList kind="INVESTING"` under Compare (columns: Replay (estimate), Strategy, Months, Stocks, Status, Return, Buy and hold, Largest drop, Win rate); the Day tab list passes `kind="DAY"`.

- [ ] **Step 1: Failing tests:** ReplayPanel INVESTING posts `{strategy_id, months: 6, stocks: "STRATEGY", cash_cad: 25000, cash_usd: 25000}` and shows "Buy and hold" return when done; stock radio default BROADER for a scan day strategy (pass the strategy's `use_scan` in props); Strategies investing card has a Replay button and the Investing tab lists investment replays only.
- [ ] **Step 2–4:** run, implement, run `npm test -- --run`, `npx tsc --noEmit -p .`, `npm run build`.
- [ ] **Step 5: Docs:** `docs/replays.md`; `docs/day-trading.md` points to it for the stock list; CLAUDE.md "Day trading" replay sentence generalised and a new "Replays" bullet (shared table/kind, `/api/replays`, replay-scoped signals, REPLAY exclusion rule, migration 0013).
- [ ] **Step 6: Commit** `feat(replays): investment replay UI, stock list choice, docs`.
