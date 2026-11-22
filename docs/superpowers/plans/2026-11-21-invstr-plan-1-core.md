# invstr Plan 1: Core (data, signals, paper account, dashboard, NAS deploy) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A self-hosted app on the Synology DS220+ that computes daily RSI 30/70 signals on the owner's watchlists, sizes them with the owner's risk rules, and lets the owner act on them in a CAD/USD paper account from a dashboard.

**Architecture:** A Python/FastAPI backend owns everything: SQLite state, price fetching (IBKR via IB Gateway, Yahoo as fallback), the indicator and rule engine, the paper-trading ledger, and a scheduled daily run with catch-up. A React/TypeScript single-page app, built to static files, is served by the same FastAPI process. Docker Compose runs two containers: `app` and `ib-gateway`.

**Tech Stack:** Python 3.12, uv, FastAPI, SQLAlchemy 2.0 + Alembic (SQLite), pydantic v2 + pydantic-settings, pandas, ib_async, yfinance, pandas_market_calendars, APScheduler 3.x, pytest. Frontend: Vite, React 18, TypeScript, TanStack Query, React Router, lightweight-charts, Vitest + Testing Library. Docker Compose, `gnzsnz/ib-gateway`.

**Spec:** `docs/superpowers/specs/2026-11-21-invstr-design.md`

**Out of scope for this plan (later plans):** Plan 2: strategy builder UI, backtester, comparison screen, MACD/Bollinger indicators. Plan 3: IBKR scanner. Later: Tailscale and app login.

## Global Constraints

- The app **never** places orders with IBKR. The gateway runs with `READ_ONLY_API=yes`, and no code calls `placeOrder`.
- Base currency CAD. Cash is held separately in CAD and USD. All risk and valuation maths are in CAD at that day's USD/CAD rate (CAD per 1 USD).
- Starting paper cash: **100,000 CAD**, deposited once on first start.
- FX conversion charge: **1.5%** of the CAD value of each conversion, charged in CAD, as its own ledger entry.
- Stop: **10%** below average cost (`stop = avg_cost × 0.90`), one stop per position, reset when shares are added.
- Sizing: max loss = portfolio × risk %; risk per share = price − stop; shares = floor(min(by_risk, by_cap)); existing planned loss (from cost basis) and existing exposure count against the budgets account-wide.
- Default settings: risk % = 1.0, concentration % = 10.0, commission per trade = 0 (CAD or USD, in the trade's currency).
- RSI = 14-period Wilder on adjusted daily closes. The first strategy, "RSI 30/70": buy when RSI < 30, sell when RSI > 70.
- Buy rules: ALL. Sell rules: ANY. Positions belong to the strategy that opened them (strategy_id NULL = manual).
- Fills: at the **open** of the fill date. Fill date = today if before 09:30 America/Toronto on a trading day, otherwise the next trading day for that stock's exchange.
- Ordering within a day: pending sells, then pending buys by rank (manual first, then strongest signal first), then stops.
- Stop fill: `open` if `open < stop` (gap down), else `stop`. Triggered when `low <= stop`.
- Daily run: weekdays 17:00 America/Toronto. Retry every 30 minutes until 09:00 the next day on failure. Catch up all missed trading days in order on startup and on each run.
- Markets: US (USD, NYSE calendar) and Canada (CAD, TSX calendar). A day is a run day if either exchange is open.
- Money is `Decimal`, stored as TEXT in SQLite. Cash is quantized to 0.01 and prices to 0.0001, using ROUND_HALF_UP.
- Every dashboard state about data freshness is explicit: last run time, data source used, late or missing days, gateway status.
- Commit after every task. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A stock with no bar on its fill date** (exchange holiday, such as US Thanksgiving 2026-11-26 when TSX is open; a halt; a delisting). Its order stays PENDING and fills on the next day that has a bar, with nothing crashing and nothing filled at a made-up price. Test in Task 7.
2. **Long outage catch-up** (IBKR and the app down for 6 trading days). Stops are processed for every missed day in date order, so a stop hit on day 2 isn't filled at day 6's price, and signals from earlier days are marked late. Test in Task 9.
3. **Running the same day twice** (restart mid-run, manual trigger during a scheduled run). No duplicate fills, signals or snapshots. Test in Task 9.
4. **A buy the cash can't fully fund once the 1.5% FX charge is included.** Shares are reduced, and neither CAD nor USD cash ever goes negative. Test in Task 7.
5. **No FX rate for the day from either source.** The last known rate is used and the run is flagged stale on the dashboard. If no rate has ever been fetched, the run fails clearly. Test in Task 6.

---

## File Structure

```
invstr/
  .gitignore                      # .superpowers/, data/, node_modules, dist, .env, __pycache__
  CLAUDE.md
  README.md
  docker-compose.yml
  .env.example
  Dockerfile
  scripts/build-image.sh          # buildx linux/amd64 → dist/invstr-image.tar.gz
  docs/deploy-synology.md
  backend/
    pyproject.toml
    alembic.ini
    alembic/                      # env.py + versions/
    invstr/
      config.py                   # Config (env vars)
      db.py                       # engine, sessions, DecimalText type, init_db
      models.py                   # ORM tables
      money.py                    # D(), cash(), px()
      app_settings.py             # AppSettings (DB-backed user settings)
      seed.py                     # first-start data
      calendar.py                 # trading days, fill dates
      indicators.py               # rsi, sma, ema
      strategy/rules.py           # StrategyDef, masks, strength
      sizing.py                   # size_position
      data/types.py               # Bar, SymbolRef, BarSource, SourceUnavailable
      data/yahoo.py               # YahooSource
      data/ibkr.py                # IbkrSource
      data/store.py               # ensure_bars, ensure_fx, get_frame, bar_on
      paper/cash.py               # deposit, balances, convert
      paper/positions.py          # open_positions, exposure_for_symbol
      paper/orders.py             # place_order, cancel_order, fill_orders_for
      paper/stops.py              # process_stops
      paper/valuation.py          # account_value, snapshot, twr
      engine/signals.py           # generate_signals, fundable_flags
      engine/daily_run.py         # run_day, catch_up
      gateway.py                  # GatewayMonitor
      scheduler.py                # start_scheduler
      api/app.py                  # create_app, static mount
      api/schemas.py
      api/routes_dashboard.py
      api/routes_account.py
      api/routes_orders.py
      api/routes_watchlists.py
      api/routes_settings.py
      api/routes_runs.py
    scripts/ibkr_smoke.py         # manual check against a live gateway
    tests/…                       # mirrors invstr/; tests/conftest.py has fixtures
  frontend/
    package.json, vite.config.ts, tsconfig.json, index.html
    src/main.tsx, App.tsx, api.ts, format.ts
    src/pages/Dashboard.tsx, Account.tsx, Watchlists.tsx, Settings.tsx
    src/components/StatusBar.tsx, SignalTable.tsx, PositionsTable.tsx, AccountChart.tsx
    src/**/*.test.tsx
```

---

### Task 1: Repository, backend skeleton, database schema, seed

**Files:**
- Create: `.gitignore`, `backend/pyproject.toml`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial.py`, `backend/invstr/{__init__,config,db,models,money,app_settings,seed}.py`
- Test: `backend/tests/conftest.py`, `backend/tests/test_db_seed.py`, `backend/tests/test_money.py`

**Interfaces:**
- Produces:
  - `Config` (pydantic-settings, env prefix none): `db_path: str = "/data/invstr.db"`, `ib_host: str = "ib-gateway"`, `ib_port: int = 4003`, `ib_client_id: int = 17`, `data_sources: list[str] = ["ibkr","yahoo"]`, `static_dir: str | None = None`, `tz: str = "America/Toronto"`.
  - `make_engine(db_path: str) -> Engine` (SQLite, `foreign_keys=ON`, WAL), `make_session_factory(engine) -> sessionmaker[Session]`, `init_db(engine) -> None` (runs Alembic `upgrade head` programmatically).
  - `DecimalText` SQLAlchemy TypeDecorator: Decimal ↔ TEXT.
  - `money.D(x) -> Decimal` (from str/int/float via `str()`), `money.cash(x) -> Decimal` (0.01), `money.px(x) -> Decimal` (0.0001), all ROUND_HALF_UP.
  - `AppSettings` dataclass: `risk_pct=Decimal("1.0")`, `concentration_pct=Decimal("10.0")`, `stop_pct=Decimal("10")`, `fx_charge_pct=Decimal("1.5")`, `commission_per_trade=Decimal("0")`, `starting_cash_cad=Decimal("100000")`, `relogin_weekday: int = 6` (Sunday). `get_app_settings(s) -> AppSettings`, `update_app_settings(s, **changes) -> AppSettings` (rejects unknown keys and risk/concentration outside (0, 100]).
  - `seed(s: Session, today: date) -> None` (idempotent).
  - ORM models (all money/price columns `DecimalText`):
    - `Symbol(id, ticker, exchange, currency ∈ {"USD","CAD"}, con_id: int|None, name)`, unique (ticker, currency).
    - `Watchlist(id, name unique)`, `WatchlistItem(watchlist_id, symbol_id)` PK both.
    - `Strategy(id, name unique, definition: JSON, active: bool)`.
    - `Bar(symbol_id, date, open, high, low, close, adj_close, volume: int, source)` PK (symbol_id, date). Prices are stored as REAL floats here; Decimal starts at the ledger boundary.
    - `FxRate(date PK, usd_cad: DecimalText, source)`.
    - `CashEntry(id, date, currency, amount, kind ∈ {DEPOSIT,BUY,SELL,FX_CONVERT,FX_CHARGE,COMMISSION}, trade_id: int|None, note, created_at)`.
    - `Position(id, strategy_id|None, symbol_id, shares: int, avg_cost, stop_price, opened_on, closed_on|None, status ∈ {OPEN,CLOSED})`.
    - `Trade(id, position_id, side ∈ {BUY,SELL}, shares, price, currency, fill_date, reason ∈ {SIGNAL,MANUAL,STOP}, commission, realized_pnl|None, fx_rate)`.
    - `Order(id, strategy_id|None, symbol_id, side, position_id|None, signal_id|None, rank_score: float|None, risk_pct|None, concentration_pct|None, fill_on: date, status ∈ {PENDING,FILLED,REJECTED,CANCELLED}, note, created_at)`.
    - `Signal(id, run_date, strategy_id, symbol_id, side, close, indicator_value: float|None, rank_score: float, late: bool, status ∈ {NEW,ACTED,SKIPPED,SUPERSEDED}, position_id|None)`, unique (run_date, strategy_id, symbol_id, side).
    - `AccountSnapshot(date PK, total_cad, net_deposits_cad, usd_cad, stale_fx: bool)`.
    - `Run(id, market_date, started_at, finished_at|None, status ∈ {OK,PARTIAL,FAILED}, sources: JSON, late: bool, missing_symbols: JSON, message)`.
    - `SettingKV(key PK, value TEXT)`.

- [ ] **Step 1: `git init`, write `.gitignore`, create `backend/pyproject.toml`** with the dependencies above (`fastapi>=0.115`, `uvicorn[standard]>=0.30`, `sqlalchemy>=2.0.30`, `alembic>=1.13`, `pydantic>=2.7`, `pydantic-settings>=2.3`, `pandas>=2.2`, `ib_async>=1.0`, `yfinance>=0.2.50`, `pandas_market_calendars>=4.4`, `apscheduler>=3.10,<4`. Dev: `pytest`, `httpx`, `ruff`). Run `cd backend && uv sync`. Expected: lockfile created, no errors.

- [ ] **Step 2: Write failing tests**

```python
# tests/conftest.py provides: `engine` (tmp_path sqlite, init_db applied), `s` (Session, rolled back after test)
def test_seed_creates_starting_deposit_once(s):
    seed(s, date(2026, 11, 23)); seed(s, date(2026, 11, 24))
    deposits = s.scalars(select(CashEntry).where(CashEntry.kind == "DEPOSIT")).all()
    assert len(deposits) == 1
    assert deposits[0].amount == Decimal("100000.00") and deposits[0].currency == "CAD"
    assert deposits[0].date == date(2026, 11, 23)

def test_seed_creates_active_rsi_strategy_and_main_watchlist(s):
    seed(s, date(2026, 11, 23))
    st = s.scalars(select(Strategy)).one()
    assert st.name == "RSI 30/70" and st.active
    assert s.scalars(select(Watchlist)).one().name == "Main"

def test_decimal_roundtrip(s):  # DecimalText keeps exact value
    ...insert CashEntry amount=D("0.10")+D("0.20"); reload; assert == Decimal("0.30")

def test_settings_defaults_and_validation(s):
    assert get_app_settings(s).risk_pct == Decimal("1.0")
    assert update_app_settings(s, risk_pct=Decimal("2")).risk_pct == Decimal("2")
    with pytest.raises(ValueError): update_app_settings(s, risk_pct=Decimal("0"))
    with pytest.raises(ValueError): update_app_settings(s, bogus=1)

# test_money.py
def test_cash_rounds_half_up(): assert cash("2.105") == Decimal("2.11")
def test_px_four_places(): assert px(45.123456) == Decimal("45.1235")
```

The RSI 30/70 definition JSON comes from `StrategyDef` in Task 3. For this task, seed the literal dict `{"buy_all":[{"left":{"kind":"indicator","indicator":"rsi","params":{"period":14}},"op":"below","right":{"kind":"number","value":30}}],"sell_any":[{"left":{"kind":"indicator","indicator":"rsi","params":{"period":14}},"op":"above","right":{"kind":"number","value":70}}],"stop_pct":10}`. Task 3 adds a test that it parses.

- [ ] **Step 3: Run** `uv run pytest -q`. Expected: FAIL (imports missing).
- [ ] **Step 4: Implement** the modules and the initial Alembic migration (autogenerate from `models.py`, then review it by hand).
- [ ] **Step 5: Run** `uv run pytest -q && uv run ruff check .`. Expected: all pass, no lint errors.
- [ ] **Step 6: Commit** `feat: backend skeleton, schema, seed`. The commit includes `portfolio_risk.py` as reference material, unchanged.

---

### Task 2: Cash ledger and FX conversion

**Files:**
- Create: `backend/invstr/paper/cash.py`
- Test: `backend/tests/paper/test_cash.py`

**Interfaces:**
- Consumes: `CashEntry`, `money.cash`.
- Produces:
  - `class InsufficientCash(Exception)`
  - `deposit(s, amount_cad: Decimal, on: date, note: str = "") -> CashEntry` (ValueError if ≤ 0).
  - `balances(s, as_of: date | None = None) -> dict[str, Decimal]` → `{"CAD": …, "USD": …}` (always both keys).
  - `cad_cost_of_usd(usd: Decimal, rate: Decimal, charge_pct: Decimal) -> Decimal` = cash(usd × rate × (1 + charge_pct/100)).
  - `convert(s, *, from_ccy: str, to_ccy: str, amount: Decimal, amount_is: Literal["from","to"], rate: Decimal, charge_pct: Decimal, on: date, note: str = "") -> list[CashEntry]`. Writes FX_CONVERT out, FX_CONVERT in, and FX_CHARGE (CAD, −1.5% of the CAD value). Raises InsufficientCash if the debited currency would go negative, including the charge.
  - `fx_charges_total(s) -> Decimal` (positive number).
  - `net_deposits_cad(s, as_of: date) -> Decimal`.

- [ ] **Step 1: Write failing tests**

```python
def test_deposit_and_balances(s):
    deposit(s, D("100000"), date(2026,11,23))
    assert balances(s) == {"CAD": D("100000.00"), "USD": D("0.00")}

def test_buy_usd_charges_1_5_percent_in_cad(s):
    deposit(s, D("1000"), d0)
    convert(s, from_ccy="CAD", to_ccy="USD", amount=D("100"), amount_is="to", rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    assert balances(s) == {"CAD": D("857.90"), "USD": D("100.00")}   # 1000 − 140 − 2.10
    assert fx_charges_total(s) == D("2.10")

def test_sell_usd_charge_taken_from_cad_received(s):
    ...USD 100 → CAD at 1.40: CAD +140.00, FX_CHARGE −2.10, USD −100

def test_convert_more_than_available_raises_and_writes_nothing(s):
    deposit(s, D("100"), d0)
    with pytest.raises(InsufficientCash):   # 71 USD costs 99.40 + 1.49 charge = 100.89 CAD
        convert(s, from_ccy="CAD", to_ccy="USD", amount=D("71"), amount_is="to", rate=D("1.40"), charge_pct=D("1.5"), on=d0)
    assert balances(s)["CAD"] == D("100.00")

def test_cad_cost_of_usd(): assert cad_cost_of_usd(D("100"), D("1.40"), D("1.5")) == D("142.10")
def test_deposit_rejects_non_positive(s): ...
def test_net_deposits_as_of(s): two deposits on different dates; as_of between returns first only
```

- [ ] **Step 2: Run** `uv run pytest tests/paper/test_cash.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Balances are `SUM(amount)` grouped by currency.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: paper cash ledger with FX conversion charge`.

---

### Task 3: Indicators and strategy rules

**Files:**
- Create: `backend/invstr/indicators.py`, `backend/invstr/strategy/rules.py`
- Test: `backend/tests/test_indicators.py`, `backend/tests/strategy/test_rules.py`

**Interfaces:**
- Produces:
  - `rsi(close: pd.Series, period: int = 14) -> pd.Series`: Wilder. The first `period` values are NaN. The seed average gain/loss is the simple mean of the first `period` changes, then `avg = (prev*(period-1) + x)/period`. All-gain windows give 100, all-loss windows give 0, and when both averages are 0 the value is 50.
  - `sma(s, n) -> pd.Series`, `ema(s, n) -> pd.Series` (`ewm(span=n, adjust=False)`; first n−1 values NaN).
  - `Operand` (pydantic): `kind: Literal["indicator","number"]`, `indicator: Literal["rsi","sma","ema","close","open","high","low","volume","avg_volume"] | None`, `params: dict[str,int] = {}`, `value: float | None`. Validation: indicator kinds need `indicator`, number needs `value`.
  - `Condition`: `left: Operand`, `op: Literal["above","below","crosses_above","crosses_below"]`, `right: Operand`.
  - `StrategyDef`: `buy_all: list[Condition]` (min 1), `sell_any: list[Condition]` (min 1), `stop_pct: float = 10.0`.
  - `operand_series(op: Operand, df: pd.DataFrame) -> pd.Series`. `df` has columns open, high, low, close, adj_close, volume, with a date index. Price indicators and "close" use **adj_close**. "open/high/low" are scaled by adj_close/close. `avg_volume` = sma(volume, params["period"]).
  - `condition_mask(c: Condition, df) -> pd.Series[bool]` (NaN → False; crosses_above: left>right today and left<=right on the previous row).
  - `buy_mask(d: StrategyDef, df)` (AND), `sell_mask(d, df)` (OR).
  - `strength(d: StrategyDef, df) -> pd.Series[float]`: from the first buy condition, "below": `(right−left)/abs(right)`; "above": `(left−right)/abs(right)`; crosses use the same formula as their direction. If right is 0, use `abs(left - right)`.

- [ ] **Step 1: Write failing tests**

```python
def test_rsi_matches_reference_loop():  # reference Wilder implementation written plainly in the test
    close = pd.Series(np.random.default_rng(1).normal(0, 1, 300).cumsum() + 100)
    pd.testing.assert_series_equal(rsi(close), reference_rsi(close), check_names=False, atol=1e-9)
def test_rsi_extremes(): rising → last == 100; falling → last == 0; flat → last == 50
def test_rsi_warmup_nan(): rsi(series_of_30)[:14].isna().all() and not isna at index 14
def test_sma_ema_basic(): sma([1,2,3,4],2) → [nan,1.5,2.5,3.5]; ema first n-1 NaN

def test_seeded_rsi_definition_parses(): StrategyDef.model_validate(SEED_RSI_DEF)  # import seed constant
def test_rsi_30_70_buy_and_sell_masks(): df where rsi is 25 on last row → buy_mask.iloc[-1]; 75 → sell_mask
def test_crosses_above(): left [1,2,3] right number 2 → [False, False, True]
def test_all_vs_any(): two buy conds one false → False; two sell conds one true → True
def test_strength_rsi_27_vs_30(): ≈ 0.1
def test_close_operand_uses_adj_close(): df with close 100 adj_close 50 → series value 50
def test_operand_validation(): Operand(kind="number") raises
```

`reference_rsi` is about 15 lines in the test file: a plain Python loop of Wilder's method.

- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.** Move the seed dict from Task 1 to `strategy/rules.py` as `SEED_RSI_DEF` and import it in `seed.py`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: indicators and strategy rule engine`.

---

### Task 4: Position sizing

**Files:**
- Create: `backend/invstr/sizing.py`
- Test: `backend/tests/test_sizing.py`

**Interfaces:**
- Produces:
  - `stop_for(price: Decimal, stop_pct: Decimal) -> Decimal` = px(price × (1 − stop_pct/100)).
  - `SizingInput` (frozen dataclass): `portfolio_value_cad, risk_pct, concentration_pct, stop_pct, price, fx_to_cad: Decimal` and `existing_planned_loss_cad = D(0)`, `existing_exposure_cad = D(0)`.
  - `Sizing` (frozen): `shares: int, stop_price: Decimal, max_loss_cad, cap_cad, by_risk: int, by_cap: int, limited_by: Literal["risk","cap"], cost_cad: Decimal`.
  - `size_position(i: SizingInput) -> Sizing`. `by_risk = floor((max_loss − existing_planned_loss) / ((price − stop) × fx))`, `by_cap = floor((cap − existing_exposure) / (price × fx))`, both clamped ≥ 0. Shares = min, and `limited_by` names the smaller (ties → "cap"). ValueError if price − stop ≤ 0 or price ≤ 0.

- [ ] **Step 1: Write failing tests**

```python
def test_owner_example_cad():   # $100k, 1%, 10% cap, $50, 10% stop
    r = size_position(SizingInput(D("100000"), D("1"), D("10"), D("10"), D("50"), D("1")))
    assert (r.shares, r.stop_price, r.max_loss_cad, r.cap_cad) == (200, D("45.0000"), D("1000"), D("10000"))
def test_usd_stock_converted(): price 50 USD, fx 1.40 → 142 shares
def test_existing_position_reduces_room(): existing_planned_loss 500, exposure 5000 → 100 shares
def test_over_cap_gives_zero(): existing_exposure 12000 → 0 shares, limited_by "cap"
def test_risk_limited(): risk 0.5%, cap 50% → limited_by "risk"
def test_zero_stop_rejected(): stop_pct 0 → ValueError
```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: risk-based position sizing`.

---

### Task 5: Trading calendar and fill dates

**Files:**
- Create: `backend/invstr/calendar.py`
- Test: `backend/tests/test_calendar.py`

**Interfaces:**
- Produces (all `now` values are timezone-aware, converted to America/Toronto internally):
  - `exchange_open(currency: str, d: date) -> bool` (USD → NYSE calendar, CAD → TSX calendar, via `pandas_market_calendars`, cached per year).
  - `is_run_day(d: date) -> bool` (either open).
  - `run_days(start: date, end: date) -> list[date]` (inclusive).
  - `next_fill_date(now: datetime, currency: str) -> date`: today if `exchange_open` today and local time < 09:30, else the next day `exchange_open` is true.
  - `latest_completed_session(now: datetime) -> date | None`: the latest run day `d` with `d < today`, or `d == today` if local time ≥ 17:00.

- [ ] **Step 1: Write failing tests**

```python
TOR = ZoneInfo("America/Toronto")
def test_weekend_fills_monday(): next_fill_date(datetime(2026,11,21,10,tzinfo=TOR), "USD") == date(2026,11,23)
def test_premarket_fills_today(): (2026-11-23 08:00) → 2026-11-23
def test_after_open_fills_tomorrow(): (2026-11-23 10:00) → 2026-11-24
def test_us_thanksgiving(): exchange_open("USD", date(2026,11,26)) is False; exchange_open("CAD", ...) is True; is_run_day True
def test_us_order_skips_thanksgiving(): next_fill_date(2026-11-25 12:00, "USD") == date(2026,11,27)
def test_christmas_closed_both(): is_run_day(date(2026,12,25)) is False
def test_latest_completed_session(): Sat 2026-11-21 10:00 → Fri 2026-11-20; Mon 2026-11-23 16:59 → 2026-11-20; 17:00 → 2026-11-23
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5: Commit** `feat: trading calendar and fill-date rules`.

---

### Task 6: Price and FX data (IBKR, Yahoo fallback, cache)

**Files:**
- Create: `backend/invstr/data/{types,yahoo,ibkr,store}.py`, `backend/scripts/ibkr_smoke.py`
- Test: `backend/tests/data/test_store.py`, `backend/tests/data/test_yahoo_symbol.py`, `backend/tests/fakes.py`

**Interfaces:**
- Produces:
  - `Bar` (frozen dataclass): `date, open, high, low, close, adj_close: float, volume: int`.
  - `SymbolRef`: `ticker: str, currency: str, exchange: str, con_id: int | None`.
  - `class SourceUnavailable(Exception)`.
  - `BarSource` Protocol: `name: str`, `fetch_bars(ref: SymbolRef, start: date, end: date) -> list[Bar]`, `fetch_usd_cad(start: date, end: date) -> dict[date, Decimal]`. Raises `SourceUnavailable` when the source can't be reached.
  - `YahooSource()`, plus `yahoo_symbol(ref) -> str`. USD stays as-is with "." replaced by "-". For CAD: "." → "-" and append ".TO" (RCI.B → RCI-B.TO). FX ticker `"CAD=X"`.
  - `IbkrSource(host, port, client_id)`. Connects per call batch with a 10 s timeout, running in its own asyncio event loop so it is safe from worker threads. Bars come from `reqHistoricalData` with `whatToShow="TRADES"` (raw) merged with `"ADJUSTED_LAST"` (adj_close). USD stocks use `Stock(t,"SMART","USD")`; CAD stocks use `Stock(t,"SMART","CAD", primaryExchange="TSE")`. FX comes from `Forex("USDCAD")` MIDPOINT. Extras: `search_symbols(q: str) -> list[SymbolRef]` (reqMatchingSymbols, STK only, USD/CAD only) and `ping() -> bool`.
  - `FetchResult` dataclass: `source: str | None, new_bars: int, missing: bool`.
  - `ensure_bars(s, symbol: Symbol, through: date, sources: list[BarSource]) -> FetchResult`. Fetches from (last stored date − 5 days) or (through − 10 years) when there's no history. Tries sources in order, moving on after SourceUnavailable or an empty result. Upserts bars. If any overlapping stored `adj_close` differs from the new one by more than 0.01% (a split or dividend adjustment), it re-fetches the full 10-year history from that source and replaces the stored bars. `missing` is true if no bar for `through` exists after fetching and the symbol's exchange was open that day.
  - `FxResult`: `rate: Decimal, rate_date: date, stale: bool, source: str | None`.
  - `ensure_fx(s, through: date, sources) -> FxResult`. Stale if `rate_date < through`. Raises `RuntimeError("no USD/CAD rate available")` if there's no rate at all.
  - `get_frame(s, symbol_id: int, end: date, lookback: int = 400) -> pd.DataFrame` (the columns `rules.operand_series` expects).
  - `bar_on(s, symbol_id, d) -> Bar | None`, `last_close_on_or_before(s, symbol_id, d) -> Bar | None`.
  - `tests/fakes.py`: `FakeSource(name, bars: dict[str, list[Bar]], fx: dict[date, Decimal], down: bool = False)`, plus `make_bars(start: date, closes: list[float], …) -> list[Bar]`, used by every later backend test.

- [ ] **Step 1: Write failing tests**

```python
def test_fallback_to_second_source_when_first_down(s): FakeSource("ibkr", down=True), FakeSource("yahoo", …) → result.source == "yahoo"; bars stored with source "yahoo"
def test_incremental_fetch_requests_only_recent_window(s): second call's requested start == last_date − 5 days (FakeSource records calls)
def test_adjustment_change_triggers_full_refetch(s): stored adj_close 100; overlap returns 50 → all stored rows replaced
def test_missing_when_no_source_has_the_day(s): both down → missing True, no exception
def test_not_missing_on_exchange_holiday(s): USD symbol, through=2026-11-26 → missing False
def test_fx_uses_last_known_and_flags_stale(s):   # Review Focus 5
    store FxRate 2026-11-20 = 1.40; sources down; ensure_fx(s, date(2026,11,23), …) → (D("1.40"), date(2026,11,20), stale=True)
def test_fx_with_no_history_raises(s): RuntimeError
def test_yahoo_symbol(): ("RCI.B","CAD") → "RCI-B.TO"; ("BRK.B","USD") → "BRK-B"; ("SHOP","CAD") → "SHOP.TO"
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS). `YahooSource` and `IbkrSource` aren't unit-tested beyond `yahoo_symbol`. They are thin wrappers checked manually in Step 5.
- [ ] **Step 5: Manual smoke check (needs a running gateway, so skip if one isn't available, and say so in the task report).** Run `uv run python scripts/ibkr_smoke.py --host 127.0.0.1 --port 4001`. It prints the last 5 AAPL bars, the last 5 SHOP (TSE) bars, today's USD/CAD and `search_symbols("shop")`. Then run `uv run python scripts/ibkr_smoke.py --yahoo` for the same checks via Yahoo.
- [ ] **Step 6: Commit** `feat: price and FX data with IBKR/Yahoo fallback and cache`.

---

### Task 7: Paper trading engine (positions, orders, fills, stops, valuation)

**Files:**
- Create: `backend/invstr/paper/{positions,orders,stops,valuation}.py`
- Test: `backend/tests/paper/test_orders.py`, `test_stops.py`, `test_valuation.py`

**Interfaces:**
- Consumes: `cash.*`, `size_position`, `stop_for`, `next_fill_date`, `bar_on`, `last_close_on_or_before`, `FxResult`, `AppSettings`.
- Produces:
  - `positions.open_positions(s, strategy_id: int | None | Ellipsis = ...) -> list[Position]` (Ellipsis = all).
  - `positions.exposure_for_symbol(s, symbol_id, price: Decimal, fx: Decimal) -> tuple[Decimal, Decimal]` → (planned_loss_cad, exposure_cad) summed over all open positions in that symbol. Planned loss = shares × (avg_cost − stop_price) × fx, from cost basis as in `portfolio_risk.py`.
  - `orders.class DuplicateOrder(Exception)`.
  - `orders.place_order(s, *, side, symbol_id, strategy_id, now: datetime, signal_id=None, position_id=None, rank_score=None, risk_pct=None, concentration_pct=None) -> Order`. `fill_on = next_fill_date(now, symbol.currency)`. SELL requires an OPEN `position_id`. Raises DuplicateOrder for a second PENDING order with the same (side, symbol, strategy) or the same position. When placed from a signal, it sets that signal's status to ACTED.
  - `orders.cancel_order(s, order_id) -> None` (PENDING only; the linked signal goes back to NEW).
  - `FillResult` dataclass: `order_id, status, shares: int, price: Decimal | None, note: str`.
  - `orders.fill_orders_for(s, d: date, fx: FxResult, settings: AppSettings) -> list[FillResult]`. Takes PENDING orders with `fill_on <= d` whose symbol has a bar on `d` (others are untouched). Processes sells first, then buys ordered by `rank_score` descending with NULL (manual) first.
    - **Buy:** portfolio value = `valuation.account_value(s, previous run day).total_cad`. Size at bar.open with `fx_to_cad` = fx.rate for USD and 1 for CAD, using the order's overrides or the settings. Cap shares by `max_affordable_shares`. If 0, REJECTED with note "no room under risk limits" or "not enough cash". Otherwise auto-convert the USD shortfall (`convert(... amount_is="to")`), debit the cost and commission, and merge into the OPEN position for (strategy_id, symbol_id) or create one. The new avg_cost is the weighted average, and `stop_price = stop_for(avg_cost, settings.stop_pct)`. Write a Trade (reason SIGNAL if `signal_id`, else MANUAL) with fx_rate.
    - **Sell:** the whole position at bar.open. Credit proceeds minus commission in the stock's currency, set `realized_pnl = (price − avg_cost) × shares − commission` (in the stock's currency), and close the position.
  - `orders.max_affordable_shares(price: Decimal, currency: str, bal: dict[str, Decimal], rate: Decimal, charge_pct: Decimal, commission: Decimal) -> int`. For USD: usable = USD + CAD / (rate × (1+charge)). Never lets either balance go negative.
  - `stops.process_stops(s, d: date, settings) -> list[Trade]`. For each OPEN position with a bar on `d` and `low <= stop_price`, sell at `open if open < stop else stop`, with reason STOP.
  - `Valuation` dataclass: `cad_cash, usd_cash, holdings_cad, total_cad: Decimal, usd_cad: Decimal, stale_fx: bool`.
  - `valuation.account_value(s, d: date, fx: FxResult | None = None) -> Valuation` (holdings at the last close ≤ d; fx from the FxRate table ≤ d if not given).
  - `valuation.snapshot(s, d, fx: FxResult) -> AccountSnapshot` (upsert).
  - `valuation.twr(s, start: date, end: date) -> Decimal` (chained daily: `(V_t − F_t)/V_{t−1}`, where F_t = deposits dated in (prev snapshot date, t]; the first snapshot is the base).

- [ ] **Step 1: Write failing tests** (fixtures: seeded DB, FakeSource bars loaded through `ensure_bars`, `fx = FxResult(D("1.40"), d, False, "fake")`)

```python
def test_signal_buy_fills_at_next_open_resized(s): order placed Sat 2026-11-21 for CAD stock; bar 2026-11-23 open 50 → 200 shares @ 50.0000, stop 45.0000, CAD cash 90000.00
def test_usd_buy_auto_converts_with_charge(s): USD stock open 50, fx 1.40 → 142 shares; USD balance 0.00 after (shortfall exactly converted); FX_CHARGE == cash(142*50*1.40*0.015)
def test_insufficient_cash_reduces_shares_never_negative(s):   # Review Focus 4
    portfolio 100000 CAD but only 5000 CAD cash (rest in a held position), USD stock open 50 → sized 142, cash allows floor(5000 / (50*1.40*1.015)) == 70 → 70 shares; balances both >= 0
def test_zero_room_rejects_with_reason(s): existing exposure at cap → REJECTED, note "no room under risk limits"
def test_order_waits_when_no_bar(s):   # Review Focus 1
    USD order fill_on 2026-11-26 (no NYSE bar) → fill_orders_for(…2026-11-26) leaves it PENDING; next day fills
def test_sells_before_buys_and_rank_order(s): two buys rank 0.3 and 0.1 with cash for one → 0.3 fills, 0.1 REJECTED "not enough cash"; a pending sell on the same day funds first
def test_add_to_position_resets_stop_to_avg_cost(s): 100 @ 50 then 100 @ 40 → avg 45, stop 40.5000
def test_positions_separate_per_strategy(s): same symbol bought by strategy A and manual → two OPEN positions; exposure_for_symbol sums both
def test_duplicate_pending_order_rejected(s): DuplicateOrder
def test_cancel_returns_signal_to_new(s)

def test_stop_hit_fills_at_stop(s): stop 45, bar open 47 low 44 → sold @ 45, reason STOP
def test_gap_down_fills_at_open(s): stop 45, bar open 40 → sold @ 40
def test_stop_not_hit(s): low 45.01 → still OPEN

def test_twr_ignores_deposits(s): V 100000 → deposit 10000 next day, flat prices → twr == 0
def test_twr_gain(s): 100000 → 110000 no deposits → D("0.10")
def test_account_value_mixed_currencies(s): CAD 1000, USD 100, 10 sh USD stock @ 20, fx 1.40 → total 1000 + 140 + 280 = 1420
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** in the order positions → valuation → orders → stops.
- [ ] **Step 4: Run** `uv run pytest tests/paper -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: paper trading engine with fills, stops and valuation`.

---

### Task 8: Signal generation

**Files:**
- Create: `backend/invstr/engine/signals.py`
- Test: `backend/tests/engine/test_signals.py`

**Interfaces:**
- Consumes: `StrategyDef`, `buy_mask`, `sell_mask`, `strength`, `operand_series`, `get_frame`, `open_positions`, `size_position`, `exposure_for_symbol`, `account_value`, `max_affordable_shares`.
- Produces:
  - `universe(s) -> list[Symbol]` (the union of all watchlist items).
  - `generate_signals(s, d: date, *, late: bool) -> list[Signal]`. For each active strategy:
    - **BUY** for every universe symbol with a bar on `d` where `buy_mask` is true on `d`. Skip symbols where the strategy already has an OPEN position or a PENDING buy.
    - **SELL** for each OPEN position owned by that strategy where `sell_mask` is true on `d`, skipping positions with a PENDING sell.
    - `rank_score = strength` on `d` (0 for sells). `indicator_value` = the first condition's left operand on `d`. `close` = raw close.
    - Upsert on (run_date, strategy_id, symbol_id, side), so reruns don't duplicate.
    - Mark older NEW signals for the same (strategy, symbol, side) SUPERSEDED.
  - `SignalView` dataclass: `signal: Signal, sizing: Sizing | None, cost_cad: Decimal | None, fundable: bool`.
  - `fundable_flags(s, signals: list[Signal], today: date, settings) -> list[SignalView]`. For NEW buy signals, size at the signal's close with the latest fx, then walk in rank order deducting cost from a copy of the balances (with the FX charge for USD). Mark `fundable=False` once a signal doesn't fit. Sells are always fundable.

- [ ] **Step 1: Write failing tests**

```python
def test_buy_signal_when_rsi_below_30(s): watchlist symbol with falling closes → one BUY, rank > 0, indicator_value < 30
def test_no_buy_if_strategy_already_holds(s)
def test_sell_only_for_owning_strategy(s): manual position in same symbol + RSI > 70 → no SELL; strategy-owned position → SELL with position_id
def test_rerun_same_day_no_duplicates(s): generate twice → same count
def test_newer_signal_supersedes_older(s): day1 BUY NEW, day2 BUY → day1 SUPERSEDED
def test_older_signal_kept_if_not_replaced(s): day1 BUY; day2 RSI recovered → day1 still NEW
def test_late_flag_set(s)
def test_fundable_flags_rank_order(s): cash for one position; two signals → strongest fundable, other not
def test_inactive_strategy_ignored(s)
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5: Commit** `feat: daily signal generation with ranking and funding flags`.

---

### Task 9: Daily run, catch-up, scheduler, gateway monitor

**Files:**
- Create: `backend/invstr/engine/daily_run.py`, `backend/invstr/scheduler.py`, `backend/invstr/gateway.py`
- Test: `backend/tests/engine/test_daily_run.py`, `backend/tests/test_gateway.py`

**Interfaces:**
- Produces:
  - `run_day(s, d: date, sources: list[BarSource], *, late: bool) -> Run`. If a Run with status OK exists for `d`, return it unchanged. Otherwise, in one transaction: `ensure_fx` → `ensure_bars` for (universe ∪ open-position symbols ∪ pending-order symbols) → `fill_orders_for` → `process_stops` → `generate_signals` → `snapshot`. Status is OK, or PARTIAL if any symbol is `missing`, or if fx is stale (message "stale FX rate from <date>"). `sources` records the source name per symbol. Any exception rolls back, then a FAILED Run is written in a fresh transaction with the message, and the exception is re-raised.
  - `days_to_run(s, now: datetime) -> list[date]`: from the day after the last OK run (or only `latest_completed_session(now)` if there's never been a run) through `latest_completed_session(now)`, run days only, plus any PARTIAL days in that window.
  - `catch_up(session_factory, now: datetime, sources) -> list[Run]`: runs each day in order, each in its own session. `late=True` for all but the last. Stops at the first FAILED day, so later days don't run out of order.
  - `RunLock` (a module-level `threading.Lock` wrapper): `catch_up` is skipped (returns []) if a run is already in progress.
  - `GatewayStatus` dataclass: `connected: bool, checked_at: datetime, last_connected_at: datetime | None, relogin_due_at: datetime, relogin_warning: bool`.
  - `GatewayMonitor(ping: Callable[[], bool], relogin_weekday: int, clock: Callable[[], datetime])` with `.check() -> GatewayStatus` and `.status -> GatewayStatus | None`. `relogin_due_at` is the next `relogin_weekday` at 01:00 America/Toronto. `relogin_warning` is true when that's under 24 h away.
  - `start_scheduler(config, session_factory, sources, monitor) -> BackgroundScheduler`. Jobs: catch-up at startup (+5 s); cron mon–fri 17:00 America/Toronto → catch-up; on a FAILED result, schedule a one-off retry in 30 min if now < 09:00 the next day; gateway `monitor.check` every 5 min.

- [ ] **Step 1: Write failing tests**

```python
def test_run_day_end_to_end(s): seeded DB, watchlist with falling stock, FakeSource → Run OK; BUY signal exists; snapshot exists
def test_run_day_idempotent(s):   # Review Focus 3
    place order; run_day twice for same d → one Trade, signal count unchanged, one snapshot
def test_partial_when_symbol_missing(s): one symbol has no bar → PARTIAL, missing_symbols lists it, other fills happen
def test_partial_day_rerun_fills_late_bar(s): rerun after bar arrives → order fills, no duplicate of earlier fills
def test_failed_run_recorded_and_rolled_back(s): sources raise RuntimeError in ensure_fx with no fx history → Run FAILED, no fills
def test_catch_up_processes_stops_in_date_order(session_factory):   # Review Focus 2
    position stop 45; bars: day1 low 46, day2 low 44 (open 46), days3–6 low 30 → exactly one STOP trade at 45 on day2
def test_catch_up_marks_late(session_factory): 6 missed days → first 5 Runs late, last not; signals from day1 late=True
def test_first_ever_run_only_latest_session(session_factory)
def test_catch_up_stops_at_failed_day(session_factory)

def test_gateway_relogin_warning(): clock Sat 2026-11-21 02:00 Toronto, weekday 6 → due Sun 2026-11-22 01:00, warning True; clock Thu → False
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS). The scheduler wiring itself isn't unit-tested. It's covered by the Task 10 API smoke run and the Task 13 container check.
- [ ] **Step 5: Commit** `feat: daily run with catch-up, retries and gateway monitor`.

---

### Task 10: HTTP API

**Files:**
- Create: `backend/invstr/api/{app,schemas,routes_dashboard,routes_account,routes_orders,routes_watchlists,routes_settings,routes_runs}.py`
- Test: `backend/tests/api/test_api.py` (FastAPI TestClient, temp DB, FakeSource, scheduler off)

**Interfaces:**
- Produces: `create_app(config: Config, *, sources: list[BarSource] | None = None, start_jobs: bool = True, clock: Callable[[], datetime] | None = None) -> FastAPI`. It runs `init_db`, then `seed`. It builds sources from `config.data_sources` if none are passed, and mounts `config.static_dir` at `/` with SPA fallback to `index.html` if set. All money is serialized as strings. Endpoints:

| Method & path | Body / query | Returns |
|---|---|---|
| GET `/api/health` | | `{ok: true}` |
| GET `/api/dashboard` | | `{account: {total_cad, cad_cash, usd_cash, change_pct (twr since first snapshot), open_count, usd_cad, stale_fx}, gateway: GatewayStatus, last_run: Run\|null, problems: [str] (FAILED/PARTIAL/stale runs in last 10 run days), buy_signals: [SignalView+ticker,currency,strategy_name,run_date,late], sell_signals: [...+shares,unrealized_pnl], auto_closed: [STOP trades in the last 7 days], positions: [...], pending_orders: [...]}` |
| POST `/api/signals/{id}/act` | `{risk_pct?, concentration_pct?}` | Order (409 on DuplicateOrder) |
| POST `/api/signals/{id}/skip` | | Signal (status SKIPPED) |
| POST `/api/orders` | `{symbol_id, side, position_id?, risk_pct?, concentration_pct?}` (manual, strategy_id null) | Order |
| DELETE `/api/orders/{id}` | | 204 |
| GET `/api/account` | | Valuation + `fx_charges_total`, positions grouped `{CAD: [...], USD: [...]}` |
| GET `/api/account/ledger` | `?limit=200` | CashEntry + Trade rows, newest first |
| GET `/api/account/history` | | `[{date, total_cad, net_deposits_cad}]` |
| POST `/api/account/deposit` | `{amount_cad}` | balances |
| POST `/api/account/convert` | `{from_ccy, to_ccy, amount, amount_is}` (latest rate, settings charge) | balances (400 on InsufficientCash) |
| GET/POST `/api/watchlists`, DELETE `/api/watchlists/{id}` | `{name}` | |
| POST `/api/watchlists/{id}/items` / DELETE `/api/watchlists/{id}/items/{symbol_id}` | `{ticker, currency, exchange, con_id?}` (creates Symbol if new) | |
| POST `/api/watchlists/{id}/import` | CSV text, header `ticker,currency` (exchange optional) | `{added, skipped: [{row, reason}]}` |
| GET `/api/symbols/search` | `?q=` | SymbolRef[] via IbkrSource; 503 `{detail: "IBKR gateway not connected"}` if down |
| GET/PUT `/api/settings` | AppSettings fields | AppSettings (422 on invalid) |
| GET `/api/runs` | `?limit=30` | Run[] |
| POST `/api/runs` | | 202, triggers `catch_up` in a background thread (409 if locked) |

- [ ] **Step 1: Write failing tests** covering: health; dashboard shape on a fresh DB (100000 CAD, no signals, `last_run` null); act → order PENDING with `fill_on` Monday when the clock is Saturday; act twice → 409; skip; deposit then account shows the new balance; convert over balance → 400; CSV import with one bad row → `added: 1, skipped: [{row: 2, …}]`; settings PUT with risk_pct 0 → 422; search with gateway down → 503; and a full flow (seed, watchlist add, `POST /api/runs` with FakeSource → dashboard shows a BUY signal with `fundable: true`).
- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5: Local smoke:** `DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' uv run uvicorn invstr.api.app:dev_app --reload` (`dev_app` = `create_app(Config())`), then `curl localhost:8000/api/dashboard`. Expected: JSON with `total_cad: "100000.00"`.
- [ ] **Step 6: Commit** `feat: HTTP API`.

---

### Task 11: Frontend scaffold and dashboard

**Files:**
- Create: `frontend/` (Vite React TS template), `src/{main,App,api,format}.ts(x)`, `src/pages/Dashboard.tsx`, `src/components/{StatusBar,SignalTable,PositionsTable}.tsx`
- Test: `src/pages/Dashboard.test.tsx`, `src/format.test.ts`

**Interfaces:**
- Consumes: the API table in Task 10.
- Produces: `api.ts` with typed functions (`getDashboard()`, `actOnSignal(id, overrides?)`, `skipSignal(id)`, `cancelOrder(id)`, …) and TS types mirroring the schemas (money as `string`). `format.ts`: `money(value: string, ccy: "CAD"|"USD") -> string` (e.g. "$10,110 CAD"), `pct(value: string) -> string` ("+4.3%"). The nav is Dashboard | Paper account | Watchlists | Settings, with routes added in Task 12.

The dashboard layout matches the approved mockup (spec §4.5):
- **StatusBar:** account value with change since start; cash CAD and USD; open positions; gateway (Connected or Disconnected, re-login countdown, highlighted when `relogin_warning`); last run time and source. `problems` show as a red banner.
- **Buy signals:** Stock, Strategy, Close, RSI, Stop, Shares, Cost (CAD), **Paper buy** / Skip. A small "adjust" control next to Paper buy lets the owner override risk % and concentration % for that one trade (spec §4.2), sent as the act body. Rows with `fundable: false` are dimmed with "not enough cash". `late` rows get a "late · <date>" tag.
- **Sell signals:** **Paper sell** / Hold. Hold is local only and hides the row for the session; the signal stays NEW.
- **Pending orders** with fill date and Cancel. **Closed automatically.** **Open positions.**
- A footnote: "Orders fill at the next market open. Shares are re-sized at the fill price."

- [ ] **Step 1:** `npm create vite@latest frontend -- --template react-ts`, then add `@tanstack/react-query react-router-dom lightweight-charts`, dev `vitest @testing-library/react @testing-library/jest-dom jsdom`. Vite dev proxy: `/api` → `http://localhost:8000`.
- [ ] **Step 2: Write failing tests**

```tsx
test("renders buy signal row and posts act on click")  // mock fetch dashboard → row "AMD"; click "Paper buy" → fetch called with POST /api/signals/1/act
test("unfundable signal is dimmed and labelled")        // fundable false → text "not enough cash"
test("problem banner shows when problems non-empty")
test("relogin warning highlighted")
// format.test.ts
test("money formats CAD") // money("10110.4","CAD") === "$10,110 CAD"
test("pct signs")         // pct("0.043") === "+4.3%"
```

- [ ] **Step 3–4:** Run `npm test -- --run` (FAIL), implement, run (PASS). Also `npm run build` and `npx tsc --noEmit`. Expected: no errors.
- [ ] **Step 5: Visual check:** run the backend from Task 10's smoke and `npm run dev`, open the dashboard, and compare it with the approved mockup at `.superpowers/brainstorm/*/content/dashboard.html`.
- [ ] **Step 6: Commit** `feat: dashboard UI`.

---

### Task 12: Paper account, watchlists and settings pages

**Files:**
- Create: `src/pages/{Account,Watchlists,Settings}.tsx`, `src/components/AccountChart.tsx`
- Test: `src/pages/Account.test.tsx`, `src/pages/Watchlists.test.tsx`, `src/pages/Settings.test.tsx`

**Behaviour:**
- **Account:** totals; CAD and USD cash shown separately; holdings in two tables (CAD, USD) with shares, avg cost, last, stop, gain/loss, days held, strategy, and a Sell button (manual order); FX charges paid to date; an account value chart (lightweight-charts line from `/api/account/history`); a ledger table (date, kind, currency, amount, note) where FX_CHARGE rows are visible; a Deposit form (CAD); a Convert form (from/to, amount, "amount is from/to"); a manual Buy (symbol search → POST `/api/orders`).
- **Watchlists:** list, create, delete; symbol search (shows "IBKR not connected, search unavailable" on 503); add/remove; CSV import by paste or file upload, showing skipped rows with reasons.
- **Settings:** risk %, concentration %, commission per trade, re-login weekday. Validation errors from 422 shown inline. A **Run now** button (POST `/api/runs`) and the last 30 runs with status, source and message.

- [ ] **Step 1: Write failing tests:** Account shows separate "CAD cash" and "USD cash" and lists an FX_CHARGE ledger row; deposit form posts `{amount_cad: "5000"}`; Watchlists shows the 503 message; CSV import shows a skipped row reason; Settings shows the 422 message for risk 0.
- [ ] **Step 2–3:** Run (FAIL), implement, run (PASS), then `npm run build`.
- [ ] **Step 4: Commit** `feat: account, watchlists and settings pages`.

---

### Task 13: Docker packaging, NAS deployment docs, CLAUDE.md

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `.env.example`, `scripts/build-image.sh`, `docs/deploy-synology.md`, `README.md`, `CLAUDE.md`

**Decisions:**
- `Dockerfile`: stage 1 `node:20-alpine` builds `frontend/dist`. Stage 2 `python:3.12-slim` installs with `uv sync --frozen --no-dev`, copies `backend/` and the built frontend to `/app/static`, and runs `uvicorn invstr.api.app:prod_app --host 0.0.0.0 --port 8000` (`prod_app = create_app(Config())`). Env `STATIC_DIR=/app/static`, `TZ=America/Toronto`. Healthcheck curls `/api/health`.
- `docker-compose.yml`:
  - `app`: image `invstr:latest`, ports `8080:8000`, volume `./data:/data`, env `IB_HOST=ib-gateway`, `IB_PORT=4003`, depends_on `ib-gateway`, `restart: unless-stopped`, `mem_limit: 512m`.
  - `ib-gateway`: image `ghcr.io/gnzsnz/ib-gateway:stable`, env from `.env` (`TWS_USERID`, `TWS_PASSWORD`, `TRADING_MODE=live`, `READ_ONLY_API=yes`, `TWOFA_TIMEOUT_ACTION=restart`, `RELOGIN_AFTER_TWOFA_TIMEOUT=yes`, `AUTO_RESTART_TIME=11:59 PM`, `TIME_ZONE=America/Toronto`, `JAVA_HEAP_SIZE=768`), no host port published except `127.0.0.1:5900:5900` (VNC, for troubleshooting the login), `restart: unless-stopped`.
  - Check each gateway env var name against the image's README at the pinned version before committing, and record the version in a comment.
- `.env.example` holds placeholders only. `.env` is gitignored.
- `scripts/build-image.sh`: `docker buildx build --platform linux/amd64 -t invstr:latest --load .`, then `docker save invstr:latest | gzip > dist/invstr-image.tar.gz`.
- `docs/deploy-synology.md`, step by step for DS220+ Container Manager:
  1. Create `/volume1/docker/invstr/` with `data/`, `docker-compose.yml` and `.env`.
  2. Import the image tar (Container Manager → Image → Import).
  3. Create a Project from the compose file.
  4. Approve IBKR 2FA on the phone at first start, and weekly after that.
  5. Open `http://<nas-ip>:8080`.
  6. Back up `data/invstr.db` with Hyper Backup.
  7. Check market data subscriptions in the IBKR portal (Settings → Market Data Subscriptions).
  8. Note on 2 GB RAM.
  9. Upgrading: import the new image and rebuild the project. The database migrates on start.
- `README.md`: what the app is, local dev commands, link to the deploy doc.
- `CLAUDE.md`, with the required prefix, covering: commands (backend `uv sync`, `uv run pytest -q`, a single test `uv run pytest tests/paper/test_orders.py::test_gap_down_fills_at_open -q`, `uv run ruff check .`, run API; frontend `npm run dev`, `npm test -- --run`, `npm run build`; image `scripts/build-image.sh`). Architecture in brief: the daily run pipeline order, money as Decimal/TEXT, position ownership by strategy, the IBKR → Yahoo fallback, the never-place-real-orders rule, and pointers to the spec and plans.

- [ ] **Step 1:** Write the files.
- [ ] **Step 2: Verify:** `docker compose config` (Expected: valid). `scripts/build-image.sh` (Expected: `dist/invstr-image.tar.gz` created). `docker run --rm -p 8080:8000 -e DATA_SOURCES='["yahoo"]' -v "$PWD/tmpdata:/data" invstr:latest`, then `curl -s localhost:8080/api/health` (Expected: `{"ok":true}`). `curl -s localhost:8080/` (Expected: HTML containing `<div id="root">`). The amd64 image runs under emulation on Apple Silicon, so a slow start is fine.
- [ ] **Step 3: Commit** `chore: docker packaging, Synology deploy guide, CLAUDE.md`.

---

## After Plan 1

Deferred to Plan 2 along with backtesting: the per-strategy performance breakdown (data is already captured, since every position has `strategy_id`) and a strategy list with active toggles. In Plan 1 the seeded RSI 30/70 is the only strategy.

Deploy to the NAS and use the app for a week or two before starting Plan 2 (strategy builder, backtester, comparison). Daily use will show whether the signal, sizing and fill rules feel right, and backtests reuse exactly those rules.
