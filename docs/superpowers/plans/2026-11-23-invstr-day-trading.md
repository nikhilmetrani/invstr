# Day Trading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Day-trading paper accounts and strategies: a morning scan picks stocks in play, a live loop trades 1-minute bars with bracket exits and account limits, the owner can place bracket buys, strategies can be replayed over recent days, and Claude can read it all and create/replay day strategies with approval.

**Architecture:** A new package `invstr/day/` holds intraday data (sources, storage, indicators), the day strategy schema, one trading engine (`day/engine.py`) shared by the live loop and by replays, the scan, the live loop and replay. Day accounts reuse the existing ledger (positions, trades, cash entries, snapshots) so valuation, TWR, trade stats and Compare keep working. A replay runs the same engine against a hidden `REPLAY` account, which is how it is guaranteed to use the live rules. Day bracket orders get their own table; the daily order engine (`paper/orders.py`) is untouched apart from refusing day accounts.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, SQLite, pandas, ib_async, yfinance, APScheduler, the `mcp` SDK, pytest; React 19, TanStack Query 5, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-23-invstr-day-trading-design.md`

## Global Constraints

- Follow `CLAUDE.md`: Decimal money/shares (`cash()`, `px()`, `qty()`), engine functions flush and callers commit, every ledger query filters by `account_id`, migrations through Alembic, no SQLite savepoints.
- **The app never places real orders.** IBKR stays read-only; nothing in `day/` calls an order API.
- Investment strategies, accounts and the daily run behave exactly as today (existing tests pass unchanged except where a task says otherwise).
- Kinds: `Account.kind` ∈ `INVESTING | DAY | REPLAY` (existing rows `INVESTING`); `Strategy.kind` ∈ `INVESTING | DAY` (existing rows `INVESTING`). A DAY account runs only DAY strategies; REPLAY accounts are hidden everywhere except their replay.
- Intraday timestamps are stored as naive UTC, minute start; shown in Toronto time.
- Defaults: scan top N **20**; slippage **0.05%**; no new buys after **15:30**; sell at close **on**; replay **20** trading days, max **60**; Yahoo keeps ~**7** days of 1-minute bars and ~**60** days of 5-minute bars.
- Day test account defaults (builder's call, recorded here): C$25,000 + US$25,000; risk per trade 0.5%; max daily loss 2% of account value at the open; max trades per day 10; max open positions 5; max size per position 25%; commission as the account default.
- Limit refusals and data problems are logged as plain-words `day_events`; nothing is refused silently.
- IBKR client ids: existing +0…+3; new **+4 live intraday feed and morning scan**, **+5 replay history**. Update `docker-compose.yml` comment, `docs/deploy-synology.md`, `CLAUDE.md`.
- The live loop never takes `RUN_LOCK`; it has its own `DAY_LOCK`. Imports, watchlist backfills and Claude's writes keep working during market hours.
- Without `ibkr` in `DATA_SOURCES`, or when IBKR can't serve intraday bars, Yahoo is the stand-in; every stored intraday bar and scan row records its source, and the UI says when Yahoo was used.
- Backend checks from `backend/`: `.uv/bin/uv run pytest -q`, `.uv/bin/uv run ruff check .`; frontend: `npx vitest run`, `npx tsc --noEmit -p .`, `npm run build`. The NAS image (`scripts/build-image.sh`) must still build.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A bar that touches both stop and target: the stop fills (Task 4 test).
2. A US half day (close 13:00) and a TSX-only holiday: sell-at-close uses each stock's own market close; no TSX buys on a TSX holiday (Task 4 / Task 6 tests).
3. Max daily loss reached by open losses alone (no realized loss yet): new buys refused, logged; with "also sell everything" on, positions sold on the next bar (Task 5 test).
4. Gateway drop mid-morning: buys pause with a log line; on return the missed bars are fetched and a stop crossed during the gap fills at the stop (or the open of the first bar beyond it), in time order (Task 6 test).
5. A DAY account must not be touched by the daily run's fills/signals/autotrade/plans, imports or the investment order ticket, and a REPLAY account must not appear in account lists, Compare's live section or the scorecard (Task 1 tests).

---

### Task 1: Kinds, day settings, ledger columns and guards

**Files:** Create `backend/alembic/versions/0010_day_trading.py`; modify `backend/invstr/models.py`, `backend/invstr/accounts.py`, `backend/invstr/strategies.py`, `backend/invstr/engine/daily_run.py`, `backend/invstr/engine/signals.py`, `backend/invstr/paper/orders.py` (`place_order`), `backend/invstr/paper/imports.py` and `paper/wealthsimple.py` (refuse DAY targets), `backend/invstr/paper/plans.py` (refuse DAY), `backend/invstr/services/strategies.py` (`compare_rows`), `backend/invstr/services/scorecard.py`; tests `backend/tests/test_migration_0010.py`, `backend/tests/day/test_kinds.py` (new dir `tests/day/` with `__init__.py`).

**Interfaces (produces):**
- `Account.kind: str` (`INVESTING|DAY|REPLAY`, server default `INVESTING`); `Strategy.kind: str` (`INVESTING|DAY`, server default `INVESTING`).
- Table `day_account_settings` (PK `account_id`): `max_daily_loss_kind` (`CAD|PCT`), `max_daily_loss_value` Decimal, `also_sell_on_loss_limit` bool (false), `max_trades_per_day` int, `max_open_positions` int, `max_position_pct` Decimal, `no_buys_after` str `"HH:MM"` ("15:30"), `slippage_pct` Decimal ("0.05"), `sell_at_close` bool (true), `sell_at_close_from` date|None (when a change takes effect: next close). Risk per trade reuses `Account.risk_pct`, commission reuses `commission_per_trade`.
- `Position.target_price: Decimal|None`, `Position.opened_at: datetime|None`; `Trade.filled_at: datetime|None` (naive UTC; NULL for daily trades).
- Tables (created here, used later): `intraday_bars` (PK `symbol_id`,`ts`; `open/high/low/close` float, `volume` int, `source` str), `day_orders` (id, account_id, strategy_id|None, symbol_id, side `BUY|SELL`, shares Decimal, order_type `MARKET|LIMIT`, limit_price|None, stop JSON|None, target JSON|None, position_id|None, status `PENDING|FILLED|CANCELLED|REFUSED`, placed_at, fill_after (ts of the bar it may fill on or after), filled_at|None, trade_id|None, created_by|None (`claude` never used here; NULL = owner; strategy orders carry strategy_id), note), `day_events` (id, ts, account_id|None, strategy_id|None, symbol_id|None, kind `BUY|SELL|SKIP|LIMIT|SCAN|DATA|INFO`, text), `day_scans` (id, date, market `US|CA`, symbol_id, rank, gap_pct float|None, rel_volume float|None, source, reason), `day_replays` (id, strategy_id, account_id (REPLAY), days int, start date, end date, status `QUEUED|RUNNING|DONE|FAILED`, progress int 0–100, message, source_note, created_by|None, reason|None, started_at|None, finished_at|None).
- `accounts.create_account(..., kind: str = "INVESTING", day_settings: dict | None = None)`; `accounts.day_settings(s, account_id) -> DaySettings` (frozen dataclass of the columns above); `accounts.update_day_settings(s, account_id, **changes)` (a change to `sell_at_close` sets `sell_at_close_from` to the next session date); `list_accounts` excludes `REPLAY`; `set_account_strategies` refuses a strategy whose kind doesn't match the account (`ValueError("… is a day-trading strategy" / "… is an investment strategy")`).
- `create_strategy(..., kind: str = "INVESTING")`; `clean_definition(definition, kind)` validates with `StrategyDef` (INVESTING) or `DayStrategyDef` (DAY, Task 3 — until then DAY definitions are accepted as dicts by a placeholder that Task 3 replaces).
- Guards: `run_day` skips DAY and REPLAY accounts for fills, stops, autotrade and plans but still snapshots DAY accounts; `generate_signals` ignores DAY strategies; `place_order` raises `ValueError("day-trading accounts use bracket orders")` on a DAY/REPLAY account; imports and plans refuse DAY/REPLAY accounts with `ValueError`; `compare_rows` and `scorecard` ignore DAY and REPLAY accounts (Task 8 adds a day section).

- [ ] Failing tests: migration up/down on a copy with data (existing accounts/strategies become INVESTING); `list_accounts` hides REPLAY; DAY account assigned an INVESTING strategy → ValueError; `run_day` with a DAY account holding an OPEN position with a stop below the bar's low → no STOP trade, but an `AccountSnapshot` row exists; `generate_signals` with an active assigned DAY strategy → no Signal rows for it; `place_order` on DAY account refused; import into DAY account refused; `save_plan` on DAY account refused; `compare_rows(include_all=True)` excludes DAY/REPLAY; `update_day_settings(sell_at_close=False)` on a weekday sets `sell_at_close_from` to the next session.
- [ ] Implement; full suite + ruff; commit `feat(day): account and strategy kinds, day settings, ledger columns`.

### Task 2: Intraday data: sources, storage, gateway check

**Files:** Create `backend/invstr/day/__init__.py`, `backend/invstr/day/data.py` (types + storage), `backend/invstr/day/yahoo_intraday.py`, `backend/invstr/day/ibkr_intraday.py`, `backend/invstr/day/check.py` (CLI); modify `backend/invstr/config.py` only if needed, `backend/invstr/api/app.py` (build intraday sources, keep them on `app.state`); tests `backend/tests/day/test_data.py`, `backend/tests/day/test_yahoo_intraday.py`, `backend/tests/day/test_ibkr_intraday.py` (fakes, no network).

**Interfaces (produces):**
- `MinuteBar(ts: datetime, open: float, high: float, low: float, close: float, volume: int)` frozen dataclass (ts naive UTC, minute start).
- `ScanHit(ticker: str, currency: str, exchange: str, gap_pct: float|None, rel_volume: float|None, reason: str)`.
- `class IntradaySource(Protocol)`: `name: str`; `fetch_minutes(ref: SymbolRef, day: date, bar_minutes: int = 1) -> list[MinuteBar]` (regular hours only); `scan(market: Literal["US","CA"], limit: int) -> list[ScanHit]` (raise `SourceUnavailable` if unsupported); `max_history_days(bar_minutes: int) -> int`.
- `YahooIntraday`: yfinance `interval="1m"` (≤7 days back) or `"5m"` (≤60 days); `scan("US")` uses Yahoo predefined screens `day_gainers` + `most_actives` (dedupe, keep price ≥ $5); `scan("CA")` raises `SourceUnavailable`. `max_history_days`: 1→7, 5→60.
- `IbkrIntraday(host, port, client_id)`: `fetch_minutes` via `reqHistoricalDataAsync(barSizeSetting="1 min"|"5 mins", whatToShow="TRADES", useRTH=True)` with market data type 3 (delayed) requested first then live if available; `scan` via `reqScannerDataAsync` with `ScannerSubscription(instrument="STK", locationCode="STK.US.MAJOR"|"STK.CA", scanCode="TOP_PERC_GAIN"|"HOT_BY_VOLUME", abovePrice=5, aboveVolume=200000)`, merged and deduped; `max_history_days`: 1→60, 5→60. Read-only connection (`readonly=True`).
- `intraday_sources(config) -> list[IntradaySource]`: `[IbkrIntraday(+4), YahooIntraday()]` when `ibkr` is configured, else `[YahooIntraday()]`; `replay_sources(config)` same with client id +5.
- `fetch_with_fallback(sources, ref, day, bar_minutes) -> tuple[list[MinuteBar], str]` (first source that returns bars; source name).
- Storage: `store_minutes(s, symbol_id, bars, source)` (upsert by `(symbol_id, ts)`, never overwrite an `ibkr` bar with a `yahoo` one); `load_minutes(s, symbol_id, start_ts, end_ts) -> pd.DataFrame` indexed by ts with `open, high, low, close, volume, source`; `resample(df, minutes: int) -> pd.DataFrame` (5-minute bars aligned to 9:30 Toronto; open first, high max, low min, close last, volume sum).
- `python -m invstr.day.check` prints, for the configured gateway: can it fetch 1-minute bars for AAPL and RY (TSX) today/last session, delayed or live; does each scanner location return rows; then exits 0. Used once by the owner on the NAS (`docker exec`), documented in `docs/deploy-synology.md`.

- [ ] Failing tests: `store_minutes` upsert and ibkr-over-yahoo precedence; `resample` to 5 minutes from fixture 1-minute bars (alignment at 9:30 Toronto, OHLCV aggregation); Yahoo parsing of a fixture DataFrame (tz conversion to naive UTC, drops NaN rows and pre/post-market); Yahoo `scan("CA")` raises; `fetch_with_fallback` returns Yahoo bars when the IBKR fake raises `SourceUnavailable`; IBKR scanner merge/dedupe on fake scanner rows.
- [ ] Implement; full suite + ruff; commit `feat(day): intraday sources, storage and gateway check`.

### Task 3: Intraday indicators, day strategy schema, library

**Files:** Create `backend/invstr/day/indicators.py`, `backend/invstr/day/rules.py`, `backend/invstr/day/library.py`, `backend/invstr/day/text.py`; modify `backend/invstr/strategies.py` (`clean_definition` uses `DayStrategyDef` for DAY), `backend/invstr/seed.py` (`add_day_strategy_library`, setting key `day_strategy_library`), `frontend/src/strategyText.ts` only if shared wording is reused (else leave); tests `backend/tests/day/test_indicators.py`, `backend/tests/day/test_rules.py`.

**Interfaces (produces):**
- Indicators on one day's bars plus prior days where needed (`df` = this session's bars, `history` = previous sessions' bars at the same bar size): `vwap(df)`, `opening_range_high(df, minutes)`, `opening_range_low(df, minutes)` (NaN until the range is complete), `relative_volume(df, history, days)` (cumulative volume so far ÷ average cumulative volume at the same time over the last `days` sessions), `gap_pct(df, prev_close)`, `day_high(df)`, `day_low(df)` (so far, inclusive), `minutes_since_open(df)`; RSI/SMA/EMA reuse `invstr.indicators` on bar closes.
- `DayOperand`: `kind: "indicator"|"number"`; `indicator ∈ {close, open, high, low, volume, vwap, or_high, or_low, rel_volume, gap_pct, day_high, day_low, minutes_since_open, rsi, sma, ema, avg_volume, lowest_low, highest_high}`; `params` (period 2–200 for rsi/sma/ema/avg_volume/lowest_low/highest_high in bars; `minutes` 1–60 for or_high/or_low; `days` 2–30 for rel_volume); `scale: float = 1.0` (0 < scale ≤ 10, e.g. 0.99 = "VWAP − 1%", 2 = "2 × average volume"); `bars_ago: int = 0` (0–60).
- `DayCondition`: `left`, `op ∈ {above, below, crosses_above, crosses_below, rising, falling}`, `right: DayOperand|None` (required except for rising/falling), `bars: int = 3` (rising/falling: strictly rising/falling over the last `bars` bars, 2–20).
- `StopSpec`: `kind ∈ {PCT, LEVEL}`, `pct` (0–50) or `level ∈ {or_low, vwap, day_low}` + `buffer_pct` (0–5). `TargetSpec`: `kind ∈ {PCT, R, LEVEL, NONE}`, `pct` | `r` (0.5–10) | `level ∈ {vwap, day_high, or_high}`.
- `DayStrategyDef`: `markets: list["US"|"CA"]` (1–2), `use_scan: bool = True`, `top_n: int = 20` (1–50), `watchlist_ids` live on the Strategy row as today, `bar_minutes: 1|5`, `entry_from: "HH:MM"` (≥ 09:30), `entry_until: "HH:MM"` (≤ 15:59, after entry_from), `buy_all: list[DayCondition]` (1–5), `sell_any: list[DayCondition]` (0–5), `stop: StopSpec`, `target: TargetSpec`. A LEVEL stop or target that is not on the right side of the entry price at fill time falls back to PCT 1% stop / no target, logged (engine, Task 4).
- `buy_signal(defn, df, history, prev_close) -> bool` (last bar), `sell_signal(...) -> bool`, `strength(defn, df, history, prev_close) -> float` (first buy condition's relative distance, as `strategy/rules.strength`); `level_value(level, df) -> float`.
- `describe_day_strategy(defn) -> str` (plain words, used by API and Claude).
- `DAY_LIBRARY` (names exact): "ORB + VWAP", "VWAP pullback", "Gap and go", "VWAP reclaim", "Stretched below VWAP"; each expressible in `DayStrategyDef` per spec 3.4 (e.g. ORB + VWAP: close crosses_above or_high(5) and close above vwap; stop LEVEL or_low; target R 2; bar_minutes 1; entry 09:35–11:30; top_n 20; markets US+CA). Seeded once by `add_day_strategy_library`, inactive by default so nothing trades until assigned.

- [ ] Failing tests: VWAP on a 3-bar fixture equals hand-computed value; opening range NaN before 5 minutes and fixed after; relative volume against two prior fixture sessions; `scale` and `bars_ago` change a condition's outcome as expected; rising over 3 bars; validation errors (entry_until before entry_from, rising/falling with a right operand, above/below without one, LEVEL stop without level, period 1); every `DAY_LIBRARY` entry validates and `describe_day_strategy` mentions its stop and target; seeding twice adds once and a deleted one is not re-added.
- [ ] Implement; full suite + ruff; commit `feat(day): intraday indicators, day strategy rules and library`.

### Task 4: Engine part 1 — bracket orders, fills, exits, close

**Files:** Create `backend/invstr/day/engine.py`, `backend/invstr/day/orders.py`, `backend/invstr/day/events.py`; tests `backend/tests/day/test_orders.py`, `backend/tests/day/test_exits.py`.

**Interfaces (produces):**
- `BracketRequest(symbol_id: int, shares: Decimal|None, risk_sized: bool, order_type: "MARKET"|"LIMIT", limit_price: Decimal|None, stop: StopSpec, target: TargetSpec, strategy_id: int|None = None, note: str = "")` (shares None ⇒ size from risk per trade and the stop distance).
- `place_bracket(s, account_id, req, *, at: datetime) -> DayOrder` (PENDING, `fill_after` = the next bar after `at`; refuses non-DAY accounts and a symbol whose market is closed at `at`; checks limits via Task 5's `check_buy` once it exists — this task calls a stub `check_buy` that always allows, replaced in Task 5); `cancel_day_order(s, account_id, order_id)`; `sell_now(s, account_id, position_id, *, at)` (a PENDING SELL MARKET order).
- `log(s, *, at, kind, text, account_id=None, strategy_id=None, symbol_id=None) -> DayEvent` in `day/events.py`.
- `process_bar(s, account_id, symbol_id, bar: MinuteBar, *, settings: DaySettings, close_ts: datetime) -> list[DayEvent]` in `day/engine.py`, in this order for that stock: (1) fill PENDING orders whose `fill_after <= bar.ts`: market buys at `bar.open × (1 + slippage)`, limit buys when `low <= limit` at `min(open, limit)` (+ slippage), sells at `open × (1 − slippage)`; buys create a new Position (`opened_at`, `stop_price`, `target_price` computed from the specs at the fill price; strategy_id), trades with `filled_at`, cash via existing `paper/cash.py` (auto-convert CAD→USD with the FX fee only when USD is short); commission per trade as today; (2) for OPEN positions of that stock: stop if `low <= stop` (fill at `min(open, stop)`), else target if `high >= target` (fill at `max(open, target)`); both touched in one bar ⇒ stop; minus slippage on sells; (3) if `bar.ts` is the last bar before `close_ts` and sell-at-close applies (`sell_at_close` and today ≥ `sell_at_close_from`, or the setting was on before the change), sell remaining OPEN positions of that stock at `bar.close × (1 − slippage)` with reason `CLOSE`. Trade reasons: `MANUAL|SIGNAL|STOP|TARGET|RULE|CLOSE|LIMIT`.
- `session_close_ts(currency: str, day: date) -> datetime|None` (from the exchange calendar, handles half days; None on a holiday) — add to `invstr/calendar.py`.
- A DAY order unfilled at its market's close is CANCELLED with a note.

- [ ] Failing tests: market bracket buy fills at next bar's open + 0.05%, position has stop/target from PCT and R specs; limit buy not reached stays PENDING then CANCELLED at close; stop and target both touched → STOP trade at the stop; gap below stop fills at the open; target hit fills at max(open, target) minus slippage; sell-at-close on the last bar before close; US half-day close at 13:00 sells at the 12:59 bar; sell-at-close off ⇒ position stays OPEN overnight; change applied mid-day takes effect from the next close; USD buy with only CAD cash converts with the fee; `place_bracket` on an INVESTING account refused; `sell_now` fills on the next bar.
- [ ] Implement; full suite + ruff; commit `feat(day): bracket orders, fills, stops, targets and sell at close`.

### Task 5: Engine part 2 — strategy entries and account limits

**Files:** Create `backend/invstr/day/limits.py`; modify `backend/invstr/day/engine.py` (add `run_minute`), `backend/invstr/day/orders.py` (real `check_buy`); tests `backend/tests/day/test_limits.py`, `backend/tests/day/test_entries.py`.

**Interfaces (produces):**
- `check_buy(s, account_id, *, at, symbol_id, est_cost_cad, settings) -> str | None` (None = allowed, else the reason text used in the log/HTTP 422): order of checks — no buys after `no_buys_after`; daily loss limit reached (realized today + open P&L in CAD ≤ −limit; PCT is of the previous session's snapshot total, or the starting cash on the first day); max trades per day (filled + pending BUYs today); max open positions (OPEN + pending buys); max size per position (`est_cost_cad` > pct × account value); cash only (cost incl. commission/slippage/FX fee > spendable).
- `run_minute(s, account_id, *, minute: datetime, bars: dict[int, MinuteBar], watch: list[int], context: MinuteContext) -> list[DayEvent]`: for each symbol with a bar, `process_bar` (Task 4); then if the account's `auto_trade` is on, for each assigned active DAY strategy and each watched symbol in that strategy's list (scan top_n for its markets ∪ its watchlists) inside its entry window, with no buy by that strategy in that stock today: evaluate `buy_signal` on the strategy's bar size (5-minute strategies evaluate only when a 5-minute bar completes); candidates ranked by `strength` across strategies; each candidate → `check_buy` → `place_bracket` (risk-sized, strategy's stop/target) or a `SKIP` event with the reason; `sell_any` true on an OPEN position owned by that strategy → `sell_now` (reason RULE). When the daily loss limit is first reached: one `LIMIT` event; if `also_sell_on_loss_limit`, `sell_now` every OPEN position.
- `MinuteContext` carries the per-symbol day DataFrames, history for relative volume and previous closes, so `run_minute` does no data fetching (the live loop and replay build it).

- [ ] Failing tests: each limit refuses with its own reason and logs a SKIP (no buys after 15:30; trades 10/10; open 5/5; position > 25%; cash short); daily loss reached by open losses only → refuses and logs one LIMIT event; with also-sell → all positions get SELL orders filled next bar; two strategies signal the same minute → stronger one first, the second refused when max open is reached; one buy per stock per strategy per day; 5-minute strategy ignores intermediate minutes; strategy outside its entry window doesn't buy; `sell_any` sells only that strategy's position; paused strategy doesn't buy but its open position's stop/target still work; manual `place_bracket` now hits the same limits.
- [ ] Implement; full suite + ruff; commit `feat(day): strategy entries and account limits`.

### Task 6: Morning scan and live loop

**Files:** Create `backend/invstr/day/scan.py`, `backend/invstr/day/live.py`; modify `backend/invstr/scheduler.py` (start the live job), `backend/invstr/api/app.py` (wire `DayLive` into the app state and lifespan); tests `backend/tests/day/test_scan.py`, `backend/tests/day/test_live.py`.

**Interfaces (produces):**
- `run_scan(s, sources, *, day: date, at: datetime) -> list[DayScan]`: for each market that is open today and needed by an active assigned DAY strategy with `use_scan`, call `source.scan(market, limit=50)` with fallback; create missing `Symbol` rows (ticker/currency/exchange, no watchlist); rank by opening-range relative volume once the first 5 minutes of bars are stored (fallback: scanner order); save `day_scans` rows; one `SCAN` event ("Morning scan: 20 stocks in play (US 14, TSX 6), from IBKR"). If no source can scan: `DATA` event and strategies use their watchlists only.
- `watch_list(s, account_id, day) -> list[int]`: union over the account's assigned active DAY strategies of (scan top_n for its markets ∪ its watchlists) ∪ symbols of OPEN positions and PENDING day orders in the account.
- `class DayLive`: `__init__(session_factory, sources, *, clock)`; `tick() -> None` called every minute by the scheduler from 09:30 to 16:30 Toronto on weekdays: no-op if neither market is open today; runs the scan once a day after 09:35 + data delay; fetches new completed bars for all watched symbols (via `fetch_with_fallback`, storing them), and for each new minute in time order calls `run_minute` per DAY account, one transaction per minute, under `DAY_LOCK` (a `RunLock` instance in `day/live.py`); remembers the last processed minute per symbol so restarts and gaps catch up in order. If fetching fails for all sources: one `DATA` event ("Prices unavailable since 10:42; new buys paused"), no buys until bars resume; on resume, missed bars are processed in order (stops/targets settle on them) and a `DATA` event says so.
- `live_state(s, account_id, *, now) -> dict` (used by the API in Task 8): `as_of` (latest processed bar ts), `delayed: bool`, `source`, today's P&L CAD, limits used (`daily_loss {used, limit}`, `trades {used, limit}`, `open {used, limit}`), cash by currency, sell_at_close, open positions (stock, strategy, shares, entry, last, stop, target, P&L), today's closed trades (time, stock, buy, sell, reason, P&L), today's scan, last 200 events.
- Scheduler: `sched.add_job(day_live.tick, "cron", day_of_week="mon-fri", hour="9-16", minute="*", id="day-live")` plus guard inside `tick` for 09:30–16:30; skipped entirely when no DAY account exists.

- [ ] Failing tests (fake sources and clock): scan creates symbols and saves ranked rows; scan unavailable → DATA event and watchlist-only; `tick` before 09:30 or on a weekend does nothing; a TSX holiday skips CA symbols while US trades; two ticks process each new minute once and in order; sources fail for three ticks then recover → one DATA pause event, no buys during the gap, the missed minutes processed in order on recovery and a stop crossed in the gap fills; `tick` doesn't acquire `RUN_LOCK` (a held RUN_LOCK doesn't block it, and Claude's write tools aren't refused because of the loop); `live_state` shape on a seeded day.
- [ ] Implement; full suite + ruff; commit `feat(day): morning scan and live loop`.

### Task 7: Replay

**Files:** Create `backend/invstr/day/replay.py`, `backend/invstr/day/starter_list.py` (S&P 500 + TSX 60 tickers as `[(ticker, currency, exchange)]`, current as of writing, a comment saying so); tests `backend/tests/day/test_replay.py`.

**Interfaces (produces):**
- `start_replay(s, strategy_id, *, days: int = 20, account_id: int | None = None, created_by: str|None = None, reason: str|None = None, today: date) -> DayReplay` (QUEUED; DAY strategies only; `1 <= days <= 60`; creates a REPLAY account named `"Replay: <strategy> <start>–<end>"` with the day test defaults or the settings copied from `account_id`'s DAY settings, the strategy assigned, auto_trade on; refuses if another replay is QUEUED/RUNNING with `ValueError("a replay is already running")`).
- `replay_days(strategy, today, sources) -> list[date]`: the last `days` sessions of the strategy's markets, cut to what the best available source holds for the strategy's bar size (Yahoo 1-minute ⇒ ~7); the cut is recorded in `source_note` ("Yahoo keeps 7 days of 1-minute prices; replayed 7 of 20 days").
- Two-pass universe per day: candidates = strategy watchlists ∪ every symbol ever in `day_scans` ∪ `STARTER_LIST`; pass 1 uses daily bars (fetch missing via existing `backfill_bars`, which takes RUN_LOCK — wait/retry if busy) to keep the top 3×top_n by gap % and volume vs 20-day average; pass 2 fetches 1-minute bars for those (via `replay_sources`, stored for reuse) and ranks by opening-range relative volume → top_n. If `use_scan` is false, the universe is the watchlists only.
- `run_replay(session_factory, replay_id, sources) -> None` runs day by day, minute by minute through `run_minute` (same engine as live) against the REPLAY account, one transaction per day, updating `progress` and `message` ("Day 6 of 20 · fetching prices"); FAILED with the error text on exception. Runs in a background thread started by the API; it yields to the live loop: before each IBKR history request during market hours it waits while `DAY_LOCK` is held.
- `replay_result(s, replay_id) -> dict`: status, progress, source_note, return %, largest drop, win rate, trades per day, average win/loss %, and per day: date, trades, P&L; each day's trades on request (`replay_day(s, replay_id, day)`).
- Deleting a replay deletes its REPLAY account ledger (`accounts.delete_account` allows REPLAY even if last).

- [ ] Failing tests (fake sources): replay of a 3-day fixture produces the same trades as feeding the same bars through `run_minute` on a DAY account (live/replay parity); Yahoo-only source cuts a 1-minute 20-day replay to 7 days with the note; second replay refused while one runs; universe pass 1 keeps gappers and drops quiet stocks; REPLAY account hidden from `list_accounts`; FAILED status carries the error; delete removes the REPLAY ledger.
- [ ] Implement; full suite + ruff; commit `feat(day): replay recent days`.

### Task 8: Day API

**Files:** Create `backend/invstr/api/routes_day.py`, `backend/invstr/services/day.py`; modify `backend/invstr/api/app.py` (router), `backend/invstr/api/routes_strategies.py` (accept/return `kind`; `GET /api/strategies?kind=`; "Test this strategy" for DAY creates a DAY account with day defaults), `backend/invstr/api/routes_accounts.py` (create DAY accounts; GET/PATCH day settings), `backend/invstr/services/strategies.py` (`compare_rows(kind=...)` adds trades per day for DAY); tests `backend/tests/api/test_day_api.py`.

**Interfaces (produces):**
- `GET /api/day/accounts/{id}/live` → `live_state`; `POST /api/day/accounts/{id}/orders` (BracketRequest JSON; 422 with the limit reason when refused); `POST /api/day/accounts/{id}/orders/preview` (same body; returns shares, est cost CAD, stop, target, risk CAD, warnings, without placing); `DELETE /api/day/accounts/{id}/orders/{order_id}`; `POST /api/day/accounts/{id}/positions/{pid}/sell`; `GET /api/day/scans?date=`; `GET/POST /api/day/replays` (POST `{strategy_id, days, account_id?}` starts it in a background thread; 409 if one is running); `GET /api/day/replays/{id}`, `GET /api/day/replays/{id}/days/{date}`, `DELETE /api/day/replays/{id}`; `GET /api/compare?kind=DAY`; `GET/PATCH /api/accounts/{id}/day-settings`; `POST /api/accounts` accepts `kind: "DAY"` with starting cash per currency (`cad`, `usd`) and optional day settings (defaults from Global Constraints).
- `services/day.py` holds the view logic shared with MCP (Task 11): `day_accounts`, `live_state` passthrough, `replay_rows`, `replay_detail`, `scan_rows`.
- Trade JSON for day trades includes `filled_at` and reason.

- [ ] Failing tests: create a DAY account with settings; PATCH settings validates (no_buys_after format, pct ranges); bracket order placed and refused (limit reason in the 422 body); preview doesn't write; replay start/409/detail/delete; `/api/strategies?kind=DAY` lists the day library; compare DAY section excludes REPLAY; existing API tests unchanged.
- [ ] Implement; full suite + ruff; commit `feat(day): day trading API`.

### Task 9: Live page and bracket ticket

**Files:** Create `frontend/src/pages/DayTrading.tsx`, `frontend/src/pages/DayTrading.test.tsx`, `frontend/src/components/BracketTicket.tsx`, `frontend/src/components/BracketTicket.test.tsx`, `frontend/src/components/DayLog.tsx`; modify `frontend/src/App.tsx` (route `/day` and `/day/:accountId`), `frontend/src/components/Shell.tsx` (nav item "Day trading", shown when a DAY account exists), `frontend/src/api.ts`, `frontend/src/styles.css`.

**Interfaces:** consumes Task 8 endpoints. Layout per spec 3.7 (mockup `.superpowers/brainstorm/*/content/live-page-v2.html`): account picker; "Prices as of HH:MM (15 min delayed) · updates every minute" (and "from Yahoo (stand-in)" when source is yahoo); strip with today's P&L, meters for daily loss / trades / open, cash, sell-at-close; Open positions table with the stop→target bar and "Sell now"; Today's trades with reason tags (target, stop, rule, close, manual); Watching today with "see all and why" (scan rows: rank, gap %, relative volume, reason); collapsible right log panel (state in localStorage, try/catch), stacked below on narrow screens. Refetch every 60 s while either market is open (`refetchInterval`), otherwise no polling. "Buy" button in the top action bar opens `BracketTicket` in the existing `Drawer`: stock search, shares or "size from risk", market/limit, stop (%, level, price) and target (%, ×risk, level, none), live preview from the preview endpoint, refusal reason shown inline.

- [ ] Failing tests: page renders strip numbers, positions with stop/target bar, trades with reason tags and the delayed/Yahoo note from a mocked live payload; log panel collapses and remembers; ticket shows the preview and the 422 limit reason; "Sell now" calls the endpoint; nav item hidden with no DAY account.
- [ ] Implement; vitest + tsc + build; commit `feat(day): live day trading page and bracket ticket`.

### Task 10: Day strategies, replays, Compare and account settings in the UI

**Files:** Create `frontend/src/components/DayStrategyForm.tsx` (+ test), `frontend/src/components/DayConditionRows.tsx`, `frontend/src/components/ReplayPanel.tsx` (+ test), `frontend/src/dayStrategyText.ts` (+ test, mirrors `describe_day_strategy`); modify `frontend/src/pages/Strategies.tsx` (Investing / Day trading tabs; DAY cards show markets, bar size, entry window, stop/target in words; actions "Replay recent days", "Run it live" (= Test this strategy), duplicate/pause/archive as today; Compare tab gains a Day trading section from `/api/compare?kind=DAY` with trades per day; replays listed separately, labelled "Replay (estimate)"), `frontend/src/pages/Accounts.tsx` (create a day-trading account; DAY account settings section with the limits from spec 3.5; strategy picker lists only matching-kind strategies), `frontend/src/api.ts`.

**Interfaces:** consumes Task 8. Builder fields per `DayStrategyDef` (Task 3): markets, use scan + top N, watchlists, bar size, entry from/until, buy-all rows (operand with scale and bars-ago, ops incl. rising/falling), sell-any rows, stop spec, target spec. ReplayPanel: days (default 20, max 60), source note, progress bar with message while running (poll every 5 s), results table and per-day drill-down.

- [ ] Failing tests: tabs filter by kind; DAY form validates entry window and requires a level for LEVEL stop; `dayStrategyText` matches backend wording for the ORB + VWAP definition fixture; replay panel shows progress then results, and the "estimate" label; Accounts shows day settings only for DAY accounts and filters the strategy picker by kind.
- [ ] Implement; vitest + tsc + build; commit `feat(day): day strategy builder, replays and compare in the UI`.

### Task 11: Claude tools, docs

**Files:** Modify `backend/invstr/mcp/read_tools.py`, `backend/invstr/mcp/write_tools.py`, `backend/invstr/services/strategies.py` / `services/day.py` as needed; `docs/claude-desktop.md`, `docs/deploy-synology.md` (client ids +4/+5, `python -m invstr.day.check`, data package note), `docker-compose.yml` (comment: ids 17-22), `CLAUDE.md`; tests `backend/tests/mcp/test_day_tools.py`.

**Interfaces:**
- Read tools: `list_accounts`/`get_account` include `kind` (REPLAY never listed); `get_day_live(account_id)` (= live_state); `get_day_scans(date=None)`; `list_replays()`, `get_replay(replay_id, day=None)`; `get_intraday(ticker_or_symbol_id, date=None, bar_minutes=1)` (bars plus VWAP, opening range, relative volume; max one session); `list_strategies(kind=None)` and `compare_strategies(kind=None)` accept `kind`.
- Write tools (two-step, attributed, same contract as today): `create_strategy`/`update_strategy`/`duplicate_strategy` accept DAY definitions (validated with `DayStrategyDef`, summary via `describe_day_strategy`); `set_strategy_active`/`archive_strategy` work for DAY; `start_replay(strategy_id, days=20, account_id=None, reason)` (summary states days, source cut, universe); `start_strategy_test` for a DAY strategy creates a DAY test account with the day defaults (summary lists cash and limits). No tool places, cancels or sells day orders; `place_paper_order` refuses DAY accounts with the existing message.
- Each confirmed write adds a `claude_actions` row as today.

- [ ] Failing tests: DAY strategy created via preview/confirm with attribution; invalid DAY definition refused in preview; `start_replay` two-step creates a replay; `place_paper_order` on a DAY account refused; read tools return live state and replay results; no day-order tools listed.
- [ ] Implement; update docs and `CLAUDE.md` (day package, kinds, live loop, DAY_LOCK, replay, client ids, Yahoo stand-in); full backend + frontend checks; commit `feat(day): Claude tools for day trading and docs`.
