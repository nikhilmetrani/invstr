# invstr Plan 1b: Accounts, Order Ticket and New Look — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the single paper account into many: each has its own cash, holdings, settings (including an FX fee as % or fixed CAD) and strategies, and can be seeded from real holdings. Every trade goes through an order ticket with shares, market/limit and stop. The UI is rebuilt in the approved "clean and calm" look, with light, dark and auto themes, for phone and desktop.

**Architecture:**
- **Data:** a new `accounts` table; `account_id` is stamped on every ledger row (cash, positions, orders, snapshots, flows). Settings that shape trading move from the global key-value store onto the account row.
- **Daily run:** the run still fetches data once per day. Fills, stops and snapshots then loop over accounts. Signals are generated once per strategy and stock, and each account records its own action on each signal in `signal_actions`.
- **API:** account-scoped routes live under `/api/accounts/{account_id}/…`.
- **Frontend:** the React SPA is restyled around a responsive app shell, theme tokens and one `OrderTicket` component.

**Tech Stack:** unchanged from Plan 1 (FastAPI, SQLAlchemy 2, Alembic, SQLite, pandas, ib_async, yfinance; Vite, React 19, TanStack Query, React Router 7, lightweight-charts, Vitest). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-22-invstr-accounts-and-trading-ui-design.md`, which builds on `docs/superpowers/specs/2026-11-21-invstr-design.md`. Read both.

**Branch:** continue on `feat/plan-1-core`. Plan 1 is not merged yet, and this plan changes its schema before anything ships.

## Global Constraints

- **No real orders.** The app never sends orders to a brokerage. IBKR use is read-only (`READ_ONLY_API=yes`). Reading positions and account values is allowed; placing orders is not.
- **Money:** always `Decimal` stored as TEXT, quantized with `cash()` (0.01) / `px()` (0.0001), ROUND_HALF_UP. Never use float for money.
- **Transactions:** engine and store functions `flush`; API requests and `run_day` `commit`.
- **Accounts never leak into each other.** Every ledger query filters by `account_id`.
- **Plan 1 data survives.** The migration moves all existing rows into account 1, named `"Paper account"`, carrying over the current settings values.
- **FX fee:** `fx_fee_kind` is `"PCT"` or `"FIXED"`. PCT is a percentage of the CAD side of the conversion. FIXED is a CAD amount charged once per conversion. In both cases the fee is its own `FX_CHARGE` cash entry in CAD.
- **Imported holdings get no automatic stop** (`stop_price` NULL). A position with a NULL stop is never sold by `process_stops`.
- **Risk budget for a NULL-stop holding** counts a planned loss of `shares × current price × fx × account.stop_pct / 100`.
- **Shares typed on the ticket are the shares ordered.** They are not re-sized at fill. They are reduced only when cash is short.
- **Over-limit is warned, not blocked.** The ticket shows the risk and concentration maximum, and placing more than that is allowed.
- **Every trade goes through the ticket.** Plan 1's one-click auto-sized "Paper buy" is removed.
- **Limit fills on daily bars:**
  - Buy: fills when `low ≤ limit`, at `min(open, limit)`.
  - Sell: fills when `high ≥ limit`, at `max(open, limit)`.
- **Order duration:** `tif` is `"DAY"` or `"GTC"`. A DAY order that isn't filled on its `fill_on` session (bar present, limit not reached) becomes `EXPIRED`.
- **Pending limit buys reserve** `shares × limit + commission` in the order's currency for the buying-power display.
- **Fractional imported shares** are floored to whole shares, and each floored row is reported.
- **IBKR client ids:** `IB_CLIENT_ID` + 0 is used by runs, +1 by the gateway check, +2 by search, and +3 (new) by import.
- **Theme:** the setting is `"auto"`, `"light"` or `"dark"` and lives in global settings. Auto follows `prefers-color-scheme`.
- **Look:** follow the mockups `.superpowers/brainstorm/93921-1795357891/content/trading-look.html` (option A) and `desktop-a.html`.
- **Layout:** works at 360px phone width with no horizontal scroll, and on desktop at ≥1100px in three columns.
- **Commands:** backend `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`; frontend `cd frontend && npm test -- --run && npx tsc --noEmit`.

## Review Focus

1. **Two accounts holding the same stock.** A stop, sell, split or valuation in one must not touch the other. *Test in Task 3: `test_stop_in_one_account_leaves_other`.*
2. **A partial sell followed by another partial sell.** Realized P&L across the two sells must equal one full sell of the same shares at the same prices, buy commissions included once. *Task 3: `test_two_partial_sells_equal_one_full_sell`.*
3. **A USD limit buy under the fixed FX fee that cash can only partly cover.** It is cut down so that neither CAD nor USD goes negative after the fixed fee. *Task 3: `test_fixed_fee_usd_buy_reduced_not_negative`.*
4. **A re-import on the same day as the first import.** The value chart doesn't jump and TWR for that day is 0. *Task 6: `test_reimport_same_day_twr_zero`.*
5. **A DAY limit order whose fill day has no bar** (a data gap). It waits instead of expiring. *Task 3: `test_day_limit_waits_when_bar_missing`.*

---

## File Structure

Backend (`backend/invstr/`):
- `alembic/versions/0002_accounts.py`: **new**. Schema plus data migration.
- `models.py`: add `Account`, `AccountStrategy`, `SignalAction`, `AccountFlow`, and new columns.
- `accounts.py`: **new**. `AccountSettings` view, get/create/update/list accounts, strategy assignment.
- `app_settings.py`: global settings only (`relogin_weekday`, `starting_cash_cad`, `theme`).
- `fees.py`: **new**. FX fee maths.
- `paper/cash.py`, `paper/positions.py`, `paper/valuation.py`, `paper/stops.py`, `paper/orders.py`: scoped by account; orders v2.
- `paper/imports.py`: **new**. Import snapshot / re-import, CSV template parsing.
- `sizing.py`: stop override.
- `engine/signals.py`, `engine/daily_run.py`: per-account loops, signal actions.
- `data/ibkr.py`: `read_portfolio`.
- `api/routes_accounts.py`: **new**. Accounts CRUD, summary, settings, import.
- `api/routes_dashboard.py`, `routes_account.py`, `routes_orders.py`: account-scoped.
- `api/schemas.py`: new and changed bodies.

Frontend (`frontend/src/`):
- `theme.css`: **new**. Tokens for light and dark.
- `styles.css`: rewritten.
- `App.tsx`: shell plus routes.
- `components/Shell.tsx`: **new**. Sidebar or bottom tabs, account switcher, theme switch.
- `components/OrderTicket.tsx`: **new**.
- `components/ValueChart.tsx`: replaces `AccountChart.tsx`.
- `components/HoldingsList.tsx`, `components/SignalList.tsx`: replace `PositionsTable.tsx`, `SignalTable.tsx`, `StatusBar.tsx`.
- `pages/Home.tsx`: replaces `Dashboard.tsx` and `Account.tsx`.
- `pages/Activity.tsx`: **new**.
- `pages/Accounts.tsx`: **new**.
- `pages/Import.tsx`: **new**.
- `pages/Settings.tsx`, `pages/Watchlists.tsx`: restyled.
- `api.ts`: v2 types and calls.

---

### Task 1: Accounts schema and migration

**Files:**
- Create: `backend/alembic/versions/0002_accounts.py`, `backend/invstr/accounts.py`, `backend/tests/test_accounts.py`, `backend/tests/test_migration_0002.py`
- Modify: `backend/invstr/models.py`, `backend/invstr/app_settings.py`, `backend/invstr/seed.py`, `backend/tests/paper/helpers.py`

**Interfaces:**
- Produces, as models:
  - `Account(id, name unique, platform str default "", created_at, risk_pct, concentration_pct, stop_pct, commission_per_trade, fx_fee_kind "PCT"|"FIXED", fx_fee_value)`. All money/percent columns are `DecimalText`.
  - `AccountStrategy(account_id, strategy_id)`, with a composite PK.
  - `SignalAction(signal_id, account_id, status "ACTED"|"SKIPPED", position_id nullable)`, with PK `(signal_id, account_id)`.
  - `AccountFlow(id, account_id, date, amount_cad DecimalText, kind "IMPORT"|"REIMPORT", note)`. These are non-cash value flows used by TWR.
- New columns:
  - `account_id` (NOT NULL, FK) on `cash_entries`, `positions` and `orders`.
  - `account_snapshots`: PK becomes `(account_id, date)`.
  - `Position.source` (`"APP"`|`"IMPORT"`, default `"APP"`). `Position.stop_price` becomes nullable. `Position.status` adds `"REPLACED"`.
  - `Order.shares int`, `Order.order_type "MARKET"|"LIMIT"`, `Order.limit_price nullable`, `Order.tif "DAY"|"GTC"`, `Order.stop_mode "PCT"|"PRICE"|"NONE"`, `Order.stop_value nullable`. Status adds `"EXPIRED"`. Drop `Order.risk_pct` and `Order.concentration_pct`. `Trade.buy_commission_alloc` (DecimalText, default 0; see Task 3).
  - `Signal.status` keeps only `NEW|SUPERSEDED`. Per-account ACTED/SKIPPED move into `SignalAction`.
- Signal uniqueness: replace the constraint with two partial unique indexes:
  - BUY: `(run_date, strategy_id, symbol_id)` where `side='BUY'`;
  - SELL: `(run_date, strategy_id, position_id)` where `side='SELL'`.
- Produces in `accounts.py`:
  - `@dataclass AccountSettings(risk_pct, concentration_pct, stop_pct, commission_per_trade, fx_fee_kind, fx_fee_value)`
  - `get_account(s, account_id) -> Account`, which raises `LookupError`
  - `account_settings(s, account_id) -> AccountSettings`
  - `create_account(s, name, platform="", starting_cash_cad: Decimal | None = None, on: date | None = None) -> Account`. This copies account 1's settings, assigns the `"RSI 30/70"` strategy, and deposits starting cash when it is given.
  - `update_account(s, account_id, **changes) -> Account`. Validation: risk/concentration in (0, 100]; stop in (0, 100); commission ≥ 0; `fx_fee_kind` in {"PCT","FIXED"}; PCT value in [0, 100); FIXED value ≥ 0; a non-empty unique name.
  - `list_accounts(s) -> list[Account]`
  - `set_account_strategies(s, account_id, strategy_ids: list[int]) -> None`
  - `account_strategy_ids(s, account_id) -> set[int]`
- `app_settings.AppSettings` becomes `relogin_weekday: int = 6`, `starting_cash_cad: Decimal = 100000`, `theme: str = "auto"`, validated in {"auto","light","dark"}.

- [ ] **Step 1: Migration test.** In `tests/test_migration_0002.py`, build a Plan-1 database by running Alembic to `0001` and inserting one of each row with raw SQL: a deposit, an open position, a pending order, signals with ACTED/SKIPPED status, a snapshot, and settings KV rows with `fx_charge_pct=2.0` and `risk_pct=1.5`. Then upgrade to head and assert:

```python
def test_plan1_data_moves_to_account_1(plan1_db):
    s = plan1_db
    acc = s.get(Account, 1)
    assert acc.name == "Paper account" and acc.fx_fee_kind == "PCT"
    assert acc.fx_fee_value == Decimal("2.0") and acc.risk_pct == Decimal("1.5")
    assert {r.account_id for r in s.scalars(select(CashEntry))} == {1}
    assert {r.account_id for r in s.scalars(select(Position))} == {1}
    assert s.scalar(select(AccountStrategy)).account_id == 1
    acted = s.scalar(select(SignalAction).where(SignalAction.status == "ACTED"))
    assert acted.account_id == 1 and s.get(Signal, acted.signal_id).status == "NEW"
    o = s.scalar(select(Order))
    assert o.status == "CANCELLED" and "re-place" in o.note  # legacy auto-sized orders
    assert s.scalar(select(AccountSnapshot)).account_id == 1
```

Legacy pending orders have no share count, so the migration cancels them with the note `"cancelled by upgrade: re-place from the order ticket"`. Signals that were ACTED or SKIPPED become `NEW` plus a `SignalAction` for account 1. Positions keep their stops and get `source='APP'`. The global KV rows `risk_pct`, `concentration_pct`, `stop_pct`, `commission_per_trade` and `fx_charge_pct` are copied onto account 1 and deleted. Missing KV rows fall back to the Plan 1 defaults (1.0, 10.0, 10, 0, 1.5).

- [ ] **Step 2: Accounts tests.** In `tests/test_accounts.py`:
  - `test_create_account_copies_settings_and_assigns_rsi`
  - `test_create_account_deposits_starting_cash`: a `CashEntry` DEPOSIT with `account_id=new.id`
  - `test_update_account_validates`: each invalid value listed above raises `ValueError`
  - `test_duplicate_name_rejected`
  - `test_set_account_strategies_replaces`

- [ ] **Step 3: Run them.** Run `.uv/bin/uv run pytest tests/test_migration_0002.py tests/test_accounts.py -q`. Expected: FAIL (no models).

- [ ] **Step 4: Implement** the models, the migration (Alembic batch mode for SQLite), `accounts.py`, the slimmed `app_settings.py`, and `seed()`. On an empty database, `seed()` creates account 1 `"Paper account"` with the defaults above, assigns RSI 30/70, and makes the starting deposit with `account_id=1`.
  - Update `tests/paper/helpers.py` so every helper takes `account_id: int = 1`.
  - Existing tests elsewhere will fail until Tasks 2–5 land. That is expected: run only this task's tests and the migration test here.

- [ ] **Step 5: Verify.** Run the two test files and `.uv/bin/uv run ruff check .`. Expected: pass, lint clean.

- [ ] **Step 6: Commit.** `git commit -m "feat(accounts): accounts schema, per-account settings, migration from Plan 1"`

---

### Task 2: Account-scoped cash, FX fee, valuation and snapshots

**Files:**
- Create: `backend/invstr/fees.py`, `backend/tests/test_fees.py`
- Modify: `backend/invstr/paper/cash.py`, `backend/invstr/paper/valuation.py`, `backend/invstr/paper/positions.py`, `backend/tests/paper/test_cash.py`, `backend/tests/paper/test_valuation.py`

**Interfaces:**
- Consumes: `Account`, `AccountFlow`, `AccountSettings` (Task 1).
- Produces:
  - `fees.FxFee(kind: str, value: Decimal)` (frozen dataclass).
  - `fees.fx_fee_of(s, account_id) -> FxFee`.
  - `fees.fee_cad(fee: FxFee, cad_amount: Decimal) -> Decimal`: PCT gives `cash(cad_amount × value / 100)`; FIXED gives `cash(value)` when `cad_amount > 0`, else 0.
  - `fees.cad_needed_for_usd(usd: Decimal, rate: Decimal, fee: FxFee) -> Decimal`: CAD side plus fee.
- `cash.py`. Every function now takes `account_id` as a required keyword:
  - `deposit(s, amount_cad, on, note="", *, account_id)`
  - `withdraw(s, currency, amount, on, note="", *, account_id)`, which is new and records kind `"WITHDRAWAL"`
  - `balances(s, as_of=None, *, account_id)`
  - `spendable(s, on, *, account_id)`
  - `convert(s, *, account_id, from_ccy, to_ccy, amount, amount_is, rate, fee: FxFee, on, note="")`. The `charge_pct` parameter is replaced by `fee`.
  - `fx_charges_total(s, *, account_id)`
  - `net_deposits_cad(s, as_of, *, account_id)`: deposits minus withdrawals in CAD (USD withdrawals at that day's rate, from `fx_on_or_before`), plus the `AccountFlow` sum
  - `reserved(s, *, account_id) -> dict[str, Decimal]`: the sum over PENDING LIMIT BUY orders of `cash(shares × limit_price) + commission`, keyed by the symbol's currency
  - `cad_cost_of_usd` is removed; callers use `fees.cad_needed_for_usd`
- `positions.py`:
  - `open_positions(s, *, account_id, strategy_id=...)`
  - `exposure_for_symbol(s, symbol_id, price, fx, *, account_id, stop_pct) -> (planned_cad, exposure_cad)`. A NULL-stop position counts `shares × price × fx × stop_pct / 100`.
  - `apply_split(s, symbol_id, ratio)` stays cross-account, since splits apply to everyone. A NULL stop stays NULL.
- `valuation.py`:
  - `account_value(s, d, fx=None, *, account_id, fx_fresh_on=None)`
  - `snapshot(s, d, fx, *, account_id)`
  - `twr(s, start, end, *, account_id)`
  - `_held_on` filters by account and counts positions with `status in ("OPEN","CLOSED","REPLACED")` by date as today.
  - `all_accounts_summary(s, d) -> list[dict]` returns `{account_id, name, platform, total_cad, change_pct}` for each account, plus a final total row with `account_id: None`.

- [ ] **Step 1: Fee tests**, in `tests/test_fees.py`:

```python
def test_pct_fee():
    assert fee_cad(FxFee("PCT", D("1.5")), D("1000.00")) == D("15.00")

def test_fixed_fee_once_per_conversion():
    assert fee_cad(FxFee("FIXED", D("2.00")), D("1000.00")) == D("2.00")
    assert fee_cad(FxFee("FIXED", D("2.00")), D("0")) == D("0.00")

def test_cad_needed_for_usd_fixed():
    assert cad_needed_for_usd(D("100.00"), D("1.40"), FxFee("FIXED", D("2.00"))) == D("142.00")
```

- [ ] **Step 2: Scoping tests.** In `test_cash.py` and `test_valuation.py`, update the existing tests to pass `account_id=1`, and add:
  - `test_balances_are_per_account`: deposits into accounts 1 and 2 don't mix.
  - `test_convert_fixed_fee_records_fx_charge`: FIXED 2.00 gives an `FX_CHARGE` of −2.00 CAD in that account only.
  - `test_reserved_counts_pending_limit_buys`: a pending LIMIT BUY of 10 × 50.00 with commission 1.00 gives `{"CAD": 501.00, "USD": 0}`; MARKET orders don't count.
  - `test_twr_ignores_import_flow`: an `AccountFlow` of +10,000 on day 2 with a holding valued at 10,000 gives TWR 0.
  - `test_exposure_null_stop_uses_notional`: 100 shares at 50, fx 1, stop_pct 10 gives planned 500.
  - `test_all_accounts_summary_totals`.

- [ ] **Step 3:** Run and see the new tests fail.

- [ ] **Step 4: Implement.** `convert` checks balances per account. `max_affordable_shares` and `_usd_conversion` in `orders.py` switch to `FxFee` here, so the module still imports; Task 3 rewrites the rest.

- [ ] **Step 5:** Run `tests/test_fees.py tests/paper/test_cash.py tests/paper/test_valuation.py` and ruff. Expected: pass.

- [ ] **Step 6: Commit.** `git commit -m "feat(paper): account-scoped cash and valuation, FX fee as % or fixed"`

---

### Task 3: Orders v2 — ticket orders, limit fills, partial sells, per-account run

**Files:**
- Modify: `backend/invstr/paper/orders.py`, `backend/invstr/paper/positions.py`, `backend/invstr/paper/stops.py`, `backend/invstr/sizing.py`, `backend/invstr/engine/daily_run.py`, `backend/tests/paper/test_orders.py`, `backend/tests/paper/test_stops.py`, `backend/tests/engine/test_daily_run.py`, `backend/tests/test_sizing.py`

**Interfaces:**
- Consumes: Task 2's scoped cash, `FxFee`, and `account_settings`.
- Produces:
  - `sizing.SizingInput` gains `stop_price: Decimal | None = None`. When it is set it overrides `stop_pct`, and it must be strictly below `price`, else `ValueError`.
  - `@dataclass(frozen=True) OrderRequest(side, symbol_id, shares: int, order_type="MARKET", limit_price: Decimal | None = None, tif="DAY", stop_mode="PCT", stop_value: Decimal | None = None, position_id: int | None = None, signal_id: int | None = None)`. Validation:
    - shares ≥ 1;
    - LIMIT needs limit_price > 0, and MARKET must have none;
    - tif ∈ {DAY, GTC};
    - stop_mode PCT needs stop_value in (0, 100), or None, which means the account's stop_pct;
    - PRICE needs stop_value > 0;
    - NONE needs no stop_value;
    - SELL needs a position_id that is OPEN in this account, with `shares ≤ pos.shares`;
    - a BUY with signal_id takes its `strategy_id` from the signal, and needs the signal's strategy to be assigned to the account.
  - `place_order(s, req: OrderRequest, *, account_id, now) -> Order`. It records `SignalAction(ACTED)` for a signal. Duplicate rule: at most one PENDING order per (account, position_id) for sells. Buys are never duplicates, since each is the owner's explicit ticket.
  - `cancel_order(s, order_id, *, account_id)`. It deletes the order's `SignalAction`, so the signal reappears.
  - `fill_orders_for(s, d, fx, *, account_id) -> list[FillResult]`. Sells go first, then buys in placement (id) order. Fill rules:
    - **Market** fills at the open.
    - **Limit:** see Global Constraints. Not reached → stays PENDING (GTC), or `EXPIRED` with note `"limit not reached"` when DAY and `d >= fill_on`. No bar on d → wait.
    - **Buy shares** = `min(order.shares, max_affordable_shares(...))`. 0 gives `REJECTED "not enough cash"`. Reduced gives the note `"reduced from N shares: not enough cash"`.
    - **Stop at fill:** PCT gives `stop_for(fill_price, pct)`; PRICE gives `px(stop_value)`, but if `≥ fill_price` the stop is set to NULL with the note `"stop above fill price ignored"`; NONE gives NULL.
    - **Merging:** a buy merges into the account's OPEN `source='APP'` position with the same `strategy_id`. The merged position's stop is replaced by this order's stop.
  - `positions.sell_shares(s, pos, shares, *, price, on, reason, commission, fx_rate) -> Trade` replaces `close_position`. It handles partial and full sells. A full sell sets CLOSED and supersedes the position's NEW sell signals.
    - Uses `Trade.buy_commission_alloc` (added in Task 1's migration).
    - Each sell allocates `cash(unallocated_buy_commissions × shares / shares_before)`, or all of the remainder when the sell is full.
    - `realized_pnl = cash((price − avg_cost) × shares − sell_commission − alloc)`.
  - `process_stops(s, d, fx, *, account_id, skip_symbols)` skips NULL stops and uses `account_settings`.
  - `run_day`: after the data step, for each account in id order: `fill_orders_for`, `process_stops`, `snapshot`. `generate_signals` runs once, after all accounts' fills and stops. Then the snapshots are taken. The `Run` row is unchanged.

- [ ] **Step 1: Tests.** In `tests/paper/test_orders.py` (rewritten for v2) and `test_stops.py`:

```python
def test_market_buy_fills_typed_shares_at_open(s): ...          # 7 shares, not re-sized
def test_buy_reduced_when_cash_short(s): ...                    # note "reduced from 50 shares: not enough cash"
def test_limit_buy_fills_at_min_open_limit(s): ...              # open 52, low 48, limit 50 -> 50.0000
def test_limit_buy_gap_down_fills_at_open(s): ...               # open 47, limit 50 -> 47.0000
def test_limit_sell_fills_at_max_open_limit(s): ...             # open 58, high 61, limit 60 -> 60.0000
def test_day_limit_expires_when_not_reached(s): ...             # status EXPIRED, note "limit not reached"
def test_gtc_limit_waits_then_fills(s): ...
def test_day_limit_waits_when_bar_missing(s): ...               # Review Focus 5
def test_partial_sell_keeps_position_open(s): ...
def test_two_partial_sells_equal_one_full_sell(s): ...          # Review Focus 2
def test_fixed_fee_usd_buy_reduced_not_negative(s): ...         # Review Focus 3
def test_stop_price_mode_and_none_mode(s): ...
def test_adding_shares_replaces_stop_with_new_orders_stop(s): ...
def test_cancel_restores_signal_for_that_account_only(s): ...
def test_sell_more_than_held_rejected_at_place(s): ...
def test_stop_in_one_account_leaves_other(s): ...               # Review Focus 1
def test_null_stop_never_sold(s): ...
def test_run_day_processes_each_account(s): ...                 # in tests/engine/test_daily_run.py
```

Each test body sets up bars with `tests/paper/helpers.py`, and asserts the order status, trade shares/price and cash per account. For Review Focus 3, use CAD 1,000.00, USD 0, rate 1.40, FIXED fee 2.00, and a market buy of 10 at US$70.00. Exactly 10 needs 982.00 CAD, so it fills 10. Re-run with CAD 900.00: it fills 9 (630 × 1.40 = 882.00, + 2.00 fee = 884.00 ≤ 900), and both balances stay ≥ 0.

- [ ] **Step 2:** Run and see them fail.

- [ ] **Step 3: Implement** the interfaces above. Remove `close_position`; Plan 1 callers move to `sell_shares`. Update the existing sizing, stops and daily_run tests to pass `account_id=1`.

- [ ] **Step 4:** Run the full backend suite except `tests/api` (it is rewritten in Task 5): `.uv/bin/uv run pytest -q --ignore=tests/api`, plus ruff. Expected: pass.

- [ ] **Step 5: Commit.** `git commit -m "feat(orders): ticket orders with fixed shares, limit/DAY/GTC, partial sells, per-account run"`

---

### Task 4: Signals per account

**Files:**
- Modify: `backend/invstr/engine/signals.py`, `backend/tests/engine/test_signals.py`

**Interfaces:**
- Consumes: `SignalAction`, `account_strategy_ids`, scoped `exposure_for_symbol` and `account_value`.
- Produces:
  - `generate_signals(s, d, *, late) -> list[Signal]` changes:
    - **BUY** signals are generated for every universe symbol that meets an active strategy's buy rules, whatever any account holds.
    - **SELL** signals are generated for each OPEN position in any account whose owning strategy's sell rules fire. In addition, for each OPEN `source='IMPORT'` position, and for each strategy assigned to that position's account, one SELL with `strategy_id=that strategy` and `position_id=pos.id`.
    - A position with a PENDING sell order gets no new sell signal.
    - Supersession is keyed BUY by (strategy, symbol) and SELL by (strategy, position).
  - `visible_signals(s, *, account_id, today) -> list[Signal]`: NEW signals of strategies assigned to the account. It excludes signals with a `SignalAction` for this account, and SELLs whose position isn't in this account. It also excludes BUYs where this account already holds an OPEN `source='APP'` position of that strategy in that symbol, or has a PENDING BUY with that `signal_id`. Order: rank_score desc, then id.
  - `skip_signal(s, signal_id, *, account_id)` records `SignalAction(SKIPPED)`.
  - `fundable_flags(s, signals, today, *, account_id) -> list[SignalView]` works as today, with the account's balances minus `reserved()`, its `AccountSettings`, its `FxFee`, and notional planned loss for NULL stops.
  - `suggest(s, *, account_id, symbol_id, price, stop_price: Decimal | None, today) -> Sizing`: the ticket's suggestion and max, built from the account's value and the stop typed.

- [ ] **Step 1: Tests**:
  - `test_buy_signal_visible_only_in_accounts_running_strategy`
  - `test_skip_in_one_account_keeps_signal_in_other`
  - `test_imported_position_gets_sell_signal_from_each_assigned_strategy`: two strategies assigned give two SELLs for one imported position.
  - `test_imported_sell_signals_isolated_per_account`: the same stock imported in accounts 1 and 2 gives separate SELLs, each visible only in its own account.
  - `test_buy_hidden_where_strategy_already_holds`
  - `test_fundable_flags_respect_reserved_cash`
  - `test_suggest_uses_typed_stop`: price 100, stop 95, risk 1% of 100,000 gives by_risk 200.

- [ ] **Step 2:** Run and see them fail. **Step 3:** Implement. **Step 4:** Run `.uv/bin/uv run pytest -q --ignore=tests/api` and ruff. Expected: pass.

- [ ] **Step 5: Commit.** `git commit -m "feat(signals): per-account visibility, actions and sizing; sell signals for imported holdings"`

---

### Task 5: API v2

**Files:**
- Create: `backend/invstr/api/routes_accounts.py`
- Modify: `backend/invstr/api/app.py`, `routes_dashboard.py`, `routes_account.py`, `routes_orders.py`, `routes_settings.py`, `schemas.py`, `deps.py`; rewrite `backend/tests/api/test_api.py`

**Interfaces.** These are the routes the frontend tasks rely on. Every `{a}` must exist, else 404 `"account not found"`. Money is serialized as strings, as in Plan 1.
- `GET /api/accounts`: `[{id, name, platform, total_cad, change_pct}]`.
- `POST /api/accounts {name, platform?, starting_cash_cad?}`: 201, the account. A duplicate name gives 409.
- `GET /api/accounts/summary`: `all_accounts_summary(today)`.
- `GET|PUT /api/accounts/{a}/settings`: `{name, platform, risk_pct, concentration_pct, stop_pct, commission_per_trade, fx_fee_kind, fx_fee_value, strategy_ids}`. A `ValueError` gives 422.
- `GET /api/accounts/{a}/dashboard`: `{account{total_cad, cad_cash, usd_cash, buying_power{CAD,USD}, fx_fees_cad, change_pct, today_change_cad, usd_cad, stale_fx}, gateway, ibkr_enabled, last_run, problems, buy_signals, sell_signals, positions, pending_orders, recent_closed}`.
  - Each signal row includes `suggested_shares`, `max_shares`, `stop_price`, `fundable` and `unfundable_reason`.
  - Each position includes `id`, `source`, `strategy_name|null`, `stop_price|null`, `shares`, `avg_cost`, `last_price`, `market_value`, `unrealized_pnl`.
- `GET /api/accounts/{a}/history?range=1W|1M|3M|1Y|ALL`: `[{date, total_cad}]`.
- `GET /api/accounts/{a}/ledger`, `POST /api/accounts/{a}/deposit`, `POST /api/accounts/{a}/convert`: Plan 1 behaviour, scoped, using the account's `FxFee`.
- `POST /api/accounts/{a}/orders/preview` takes an `OrderRequest` body. It returns:
  - `{price_basis, suggested_shares, max_shares, stop_price, est_cost, currency, convert_cad, fx_fee_cad, total_cad, buying_power_after_cad, warnings: [str]}`.
  - `price_basis` is the limit price, or the last close for market orders.
  - Warnings use the exact texts `"over your risk limit (max N)"`, `"over your concentration limit"`, `"not enough cash for all shares"` and `"limit is above the last close"` (buy) / `"below the last close"` (sell).
  - `holdings` lists this account's OPEN positions in the symbol: `{id, source, strategy_name, shares}`.
- `POST /api/accounts/{a}/orders` takes an `OrderRequest`: 201, the order. A `ValueError` gives 422.
- `DELETE /api/accounts/{a}/orders/{id}`: 204.
- `POST /api/accounts/{a}/signals/{id}/skip`.
- `PUT /api/accounts/{a}/positions/{id}/stop {stop_price: str|null}`: sets or clears a holding's stop. A stop ≥ last close gives 422.
- `GET|PUT /api/settings`: global `{relogin_weekday, starting_cash_cad, theme}`.
- Removed: `/api/dashboard`, `/api/account*`, `/api/signals/{id}/act`, `/api/orders`.
- `GET /api/strategies`: `[{id, name}]`.

- [ ] **Step 1: Tests.** Rewrite `tests/api/test_api.py` around the routes above. Keep the Plan 1 behaviour tests (problems, late, gateway, search, runs), now account-scoped, and add:
  - `test_unknown_account_404`
  - `test_create_account_and_list`
  - `test_preview_warns_over_risk_but_place_allows`
  - `test_preview_fixed_fee_totals`
  - `test_order_from_signal_hides_it_in_that_account_only`
  - `test_set_and_clear_holding_stop`
  - `test_summary_total_row`
  - `test_settings_theme_validated`
- [ ] **Step 2:** Run and see them fail. **Step 3:** Implement. **Step 4:** Run the full backend suite and ruff. Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -m "feat(api): account-scoped API, order preview, accounts and summary"`

---

### Task 6: Importing holdings (snapshot, re-import, CSV, IBKR)

**Files:**
- Create: `backend/invstr/paper/imports.py`, `backend/tests/paper/test_imports.py`, `backend/tests/data/test_ibkr_portfolio.py`
- Modify: `backend/invstr/data/ibkr.py`, `backend/invstr/api/routes_accounts.py`, `backend/invstr/api/app.py`, `backend/tests/api/test_api.py`

**Interfaces:**
- Produces in `imports.py`:
  - `@dataclass ImportRow(ticker, exchange, currency, shares: Decimal, avg_cost: Decimal)`
  - `@dataclass PreviewRow(row: ImportRow, symbol_id: int | None, shares: int, status: "OK"|"FLOORED"|"UNMATCHED"|"INVALID", note: str)`
  - `parse_template_csv(text: str) -> list[ImportRow]`. The header must contain exactly `ticker,exchange,currency,shares,avg_cost`, in any order and case-insensitive, else `ValueError("CSV header must be ticker,exchange,currency,shares,avg_cost")`.
  - `preview(s, rows: list[ImportRow]) -> list[PreviewRow]`, which matches existing `Symbol(ticker, currency)`:
    - otherwise UNMATCHED; the UI resolves these through search and `POST /api/symbols`;
    - shares < 1 after flooring, or a currency not in {CAD, USD}, or avg_cost ≤ 0 → INVALID;
    - a fractional value → FLOORED, note `"12.5 → 12"`.
  - `import_snapshot(s, *, account_id, rows: list[PreviewRow], cash: dict[str, Decimal], on: date, replace: bool) -> None`. Only OK and FLOORED rows are imported.
    - If the account has any OPEN position or non-zero cash and `replace` is False → `ValueError("account is not empty; confirm re-import")`.
    - **Replace:** cancel PENDING orders (note `"cancelled by re-import"`); set OPEN positions to `REPLACED` with `closed_on=on`; withdraw all cash per currency (`WITHDRAWAL`, note `"re-import"`); add `AccountFlow(kind="REIMPORT", amount_cad=-(old holdings value at on))`.
    - **Then:** create the `source='IMPORT'` positions, with `stop_price` NULL, `opened_on=on` and `avg_cost=px(avg_cost)`. Deposit each currency's cash (DEPOSIT, note `"imported cash"`; USD deposits use the same kind with `currency='USD'`). Add `AccountFlow(kind="IMPORT", amount_cad=new holdings value at on)`. Holdings value uses the last close ≤ on, falling back to avg_cost, with fx from `fx_on_or_before`.
    - Finally call `snapshot(s, on, fx, account_id=…)` when an fx rate exists.
  - `IbkrSource.read_portfolio(account_code: str | None) -> IbkrPortfolio(accounts: list[str], rows: list[ImportRow], cash: dict[str, Decimal])`. It uses `ib.managedAccounts()`, `ib.positions(account)` (STK in CAD/USD only; avgCost per share) and `ib.accountValues(account)` with tag `CashBalance` for CAD and USD.
    - With several accounts and `account_code=None`, it returns `accounts` and empty `rows`, so the UI asks which account.
    - Client id `ib_client_id + 3`.
- Endpoints:
  - `POST /api/accounts/{a}/import/preview {csv?: str, rows?: [ImportRow]}` returns `[PreviewRow]`.
  - `POST /api/accounts/{a}/import/ibkr {account_code?: str}` returns `{accounts, preview: [PreviewRow], cash}`. If IBKR isn't enabled → 409 `"IBKR not enabled"`; if unavailable → 503.
  - `POST /api/accounts/{a}/import {rows: [PreviewRow-like {symbol_id, shares, avg_cost}], cash: {CAD, USD}, replace: bool}` returns 200 with the account. Not empty and not `replace` → 409 with that message.

- [ ] **Step 1: Tests**:
  - `test_template_csv_parses_and_rejects_bad_header`
  - `test_preview_floors_fractional_and_flags_unmatched`
  - `test_import_creates_positions_without_stop`
  - `test_import_counts_as_flow_not_return`
  - `test_reimport_requires_confirmation`
  - `test_reimport_replaces_and_cancels_orders`
  - `test_reimport_same_day_twr_zero` (Review Focus 4)
  - `test_ibkr_read_portfolio_multi_account_asks`, using a fake `ib` object injected through `IbkrSource._run`, as the existing IBKR tests do
  - `test_import_endpoint_409_when_not_empty`
- [ ] **Step 2:** Run and see them fail. **Step 3:** Implement. **Step 4:** Run the full backend suite and ruff. Expected: pass.
- [ ] **Step 5: Commit.** `git commit -m "feat(import): import real holdings from CSV, manual rows or IBKR; re-import"`

---

### Task 7: Frontend shell, theme and API client

**Files:**
- Create: `frontend/src/theme.css`, `frontend/src/components/Shell.tsx`, `frontend/src/components/Shell.test.tsx`, `frontend/src/theme.ts`
- Modify: `frontend/src/App.tsx`, `frontend/src/main.tsx`, `frontend/src/api.ts`, `frontend/src/styles.css`

**Interfaces:**
- Produces:
  - `api.ts`: types and fetchers for every Task 5–6 route. These include `getAccounts()`, `getDashboard(a)`, `previewOrder(a, req)`, `placeOrder(a, req)`, `cancelOrder(a, id)`, `skipSignal(a, id)`, `setStop(a, posId, price|null)`, `getHistory(a, range)`, `getAccountSettings(a)`, `putAccountSettings(a, body)`, `createAccount(body)`, `getSummary()`, `getSettings()`, `putSettings(body)`, `importPreview(a, body)`, `importIbkr(a, code?)`, `importCommit(a, body)`, plus the existing watchlist, symbol and run calls. Export `type OrderRequest` mirroring the backend.
  - Routes:
    - `/` redirects to `/a/<last used or first account>`;
    - `/a/:accountId` → Home;
    - `/a/:accountId/activity`;
    - `/accounts` (with All accounts summary);
    - `/accounts/:accountId/import`;
    - `/watchlists`;
    - `/settings`.
  - The last-used account is kept in `localStorage` key `invstr.account`, wrapped in try/catch.
  - `theme.ts`: `applyTheme(t: "auto"|"light"|"dark")` sets `document.documentElement.dataset.theme`. `"auto"` removes the attribute so the media query applies. The last value is cached in `localStorage` key `invstr.theme` to avoid a flash on load.
  - `theme.css`:
    - Light tokens on `:root`: `--bg #fbfaf7`, `--panel #ffffff`, `--soft #f0eee8`, `--line #eeebe4`, `--ink #1d1d1f`, `--mute #8a8780`, `--up #1f8a4c`, `--dn #c8423b`, `--btn #1d1d1f`, `--btn-ink #fff`.
    - Dark tokens (`--bg #121316`, `--panel #1a1b1f`, `--soft #24262b`, `--line #2a2c31`, `--ink #ececec`, `--mute #8e9097`, `--up #3ccf7a`, `--dn #ff6b61`, `--btn #ececec`, `--btn-ink #121316`) under `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {…} }` and under `:root[data-theme="dark"]`.
    - Big numbers use a Georgia serif.
  - `Shell`:
    - ≥1100px: a left sidebar (logo "invstr", account switcher, nav Home / Activity / Watchlists / Accounts / Settings, Light/Dark/Auto segmented control at the bottom). The main area takes `children`, and the right column is an `aside` slot for the ticket.
    - <1100px: one column with a bottom tab bar (Home, Activity, Watchlists, Accounts, Settings), and the account switcher in the top bar.
    - The switcher lists accounts with their values and an "All accounts" link.

- [ ] **Step 1: Tests** in `Shell.test.tsx`:
  - `renders account switcher with accounts`
  - `switching account navigates to /a/:id and stores it`
  - `theme control sets data-theme`
  - `auto removes data-theme`
- [ ] **Step 2:** Run `npm test -- --run src/components/Shell.test.tsx`: fail. **Step 3:** Implement. Delete `StatusBar.tsx`, `SignalTable.tsx`, `PositionsTable.tsx`, `AccountChart.tsx` and the old `Dashboard`/`Account` pages and tests; temporary placeholder pages are fine until Tasks 8–10. **Step 4:** Run `npm test -- --run && npx tsc --noEmit`: pass.
- [ ] **Step 5: Commit.** `git commit -m "feat(ui): app shell, account switcher, light/dark/auto theme, v2 API client"`

---

### Task 8: Order ticket

**Files:**
- Create: `frontend/src/components/OrderTicket.tsx`, `frontend/src/components/OrderTicket.test.tsx`

**Interfaces:**
- Consumes: `previewOrder` and `placeOrder` (Task 7).
- Produces: `<OrderTicket accountId symbol={{id,ticker,currency,exchange,last_close}} side? signalId? positionId? onDone() onClose()/>`.
  - **Fields:**
    - Buy | Sell segmented control. Sell is disabled when the account has no holdings in the symbol.
    - Market | Limit segmented control.
    - Limit price, shown only for Limit.
    - Shares, a number input that defaults to `suggested_shares` from the first preview.
    - Stop, with modes "10%" (the account's default %), a custom %, a price, or None. Hidden for Sell.
    - Good for: Day | Until cancelled.
    - For Sell, a holding picker when `holdings.length > 1`, labelled `"<source or strategy> · N sh"`. Shares default to all of that holding.
  - **Preview:** debounced 300 ms, re-run on every change.
  - **Summary box:** est. cost, "Convert from CAD", "FX fee", and "Total in CAD", shown only when the currency is USD for the convert and fee rows. Then "Buying power after".
  - **Warnings** show in the `--dn` colour above the button, and the button stays enabled.
  - **Hint:** `"Risk rules suggest N (max M)"`.
  - **Buttons:** "Review buy" / "Review sell", then a confirm step ("Place buy order") that calls `placeOrder`, then `onDone()`.
  - **Note under the button:** for limit, `"Fills on the next trading day if <T> trades at or below <limit>."` (buy) / `"…at or above…"` (sell). For DAY market: `"Fills at the next open."`
  - **Layout:** a right-column panel on desktop; on phone a bottom sheet (`position: fixed; bottom: 0`) with a close button.

- [ ] **Step 1: Tests** (mock fetch, as the existing tests do):
  - `prefills suggested shares`
  - `limit shows price field and note`
  - `over-limit warning shown but button enabled`
  - `USD buy shows convert and fee rows`
  - `sell with two holdings requires picking one`
  - `confirm places order with typed shares and stop mode`
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** `npm test -- --run && npx tsc --noEmit`: pass.
- [ ] **Step 5: Commit.** `git commit -m "feat(ui): order ticket with market/limit, shares, stop, FX preview"`

---

### Task 9: Home page

**Files:**
- Create: `frontend/src/pages/Home.tsx`, `frontend/src/pages/Home.test.tsx`, `frontend/src/components/ValueChart.tsx`, `frontend/src/components/SignalList.tsx`, `frontend/src/components/HoldingsList.tsx`

**Interfaces:**
- Consumes: `getDashboard`, `getHistory`, `skipSignal`, `cancelOrder`, `setStop`, `OrderTicket`, and the `Shell` aside slot.
- Produces the Home page, laid out as in `desktop-a.html`:
  - **Header:** big total, then the line `"▲ $X (Y%) since start · ▲ $Z today"` using `--up`/`--dn` and ▲/▼, and stock search.
  - **Chart:** `ValueChart` (lightweight-charts area/line in `--up`, transparent background, theme-aware), with a 1W/1M/3M/1Y/All tab row.
  - **Tiles:** CAD cash, USD cash, FX fees paid, and last run (`"<date>"` plus `"OK · <source>"`, or the problem state from `problems`).
  - **Problems banner:** any problems show in a banner above the tiles.
  - **Signals:** rows `"<T>"` / `"Buy · RSI 27.4 · 40 sh suggested"`, with a pill Buy/Sell and a "Skip" link. Unfundable rows show the reason.
  - **Open orders:** with Cancel.
  - **Holdings:** `"<T>"` / `"N sh · avg X · stop Y"`, or `"no stop"` and a `"Imported"` tag for imported holdings, plus value and P&L. A holding's menu has "Sell" and "Edit stop".
  - **Ticket wiring:** clicking a signal opens the ticket pre-filled (side, signalId). Clicking a holding opens Sell with positionId. Search results open a Buy ticket.
  - **Gateway card:** shown only when `ibkr_enabled`.

- [ ] **Step 1: Tests**:
  - `shows total and since-start change`
  - `clicking signal opens ticket prefilled`
  - `imported holding shows no stop tag`
  - `edit stop calls setStop`
  - `problems banner`
  - `skip hides signal`
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** Pass, tsc clean.
- [ ] **Step 5: Commit.** `git commit -m "feat(ui): home page in the new look"`

---

### Task 10: Accounts, Activity, Settings and Watchlists pages

**Files:**
- Create: `frontend/src/pages/Accounts.tsx`, `Accounts.test.tsx`, `pages/Activity.tsx`, `Activity.test.tsx`
- Modify: `frontend/src/pages/Settings.tsx`, `Settings.test.tsx`, `pages/Watchlists.tsx`, `Watchlists.test.tsx`

**Interfaces:**
- **Accounts page:**
  - The All accounts summary: one row per account with name, platform, value and change, then a total row.
  - A "New account" form: name, platform, starting cash (optional).
  - Per account, an expandable settings panel. It has: name, platform, risk %, concentration %, stop %, commission, and **FX fee** as a "Percent | Fixed amount" segmented control with a value field (suffix `%` or `CAD`). It also has strategy checkboxes (from `GET /api/strategies`), Save, and links "Import holdings" (to `/accounts/:id/import`) and "Deposit / convert". Deposit and convert are small inline forms scoped to the account.
- **Activity:** the account's ledger (date, kind, amount, currency, note) and trades (date, side, ticker, shares, price, reason, realized P&L). Filters: All / Trades / Cash.
- **Settings (global):** theme, re-login weekday, default starting cash for new accounts, "Run now", and recent runs.
- **Watchlists:** Plan 1 behaviour restyled with tokens and list rows.

- [ ] **Step 1: Tests**:
  - `fixed fee shows CAD suffix and saves kind FIXED`
  - `percent fee validates 0-100`
  - `new account appears in list`
  - `summary total row`
  - `activity filters trades`
  - `settings saves theme and applies it`
  - Keep the existing watchlist tests working.
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** Pass, tsc clean.
- [ ] **Step 5: Commit.** `git commit -m "feat(ui): accounts with per-account settings and FX fee, activity, settings, watchlists"`

---

### Task 11: Import page

**Files:**
- Create: `frontend/src/pages/Import.tsx`, `frontend/src/pages/Import.test.tsx`

**Interfaces:**
- Consumes: `importPreview`, `importIbkr`, `importCommit`, and symbol search with `POST /api/symbols`.
- Produces: `/accounts/:accountId/import` with three tabs:
  - **From IBKR:** hidden note "IBKR is not enabled" when `ibkr_enabled` is false. When several accounts come back, a picker.
  - **CSV file:** file input, the template described with a "Download template" link (a generated `data:` CSV with the header plus one example row), and a note that the Wealthsimple format will be added once a sample export is available.
  - **Type in:** rows of search, shares, avg cost, currency taken from the chosen symbol, plus "Add row".
- All three lead to one **review table**: status badges OK / Floored (with note) / Unmatched (with an inline search to resolve) / Invalid (excluded), and cash fields CAD and USD.
- **Import button:**
  - If the account is not empty, a confirmation explains: `"This replaces all holdings and cash in <name>. Pending orders are cancelled. Trade history is kept."` It then sends `replace: true`.
  - After success, it navigates to `/a/:accountId`.

- [ ] **Step 1: Tests**:
  - `csv preview shows floored and unmatched`
  - `unmatched resolved via search`
  - `non-empty account asks before replace`
  - `manual rows import`
  - `ibkr multiple accounts shows picker`
- [ ] **Step 2:** Fail. **Step 3:** Implement. **Step 4:** Pass, tsc clean.
- [ ] **Step 5: Commit.** `git commit -m "feat(ui): import holdings from IBKR, CSV or typed rows"`

---

### Task 12: Docs, build and end-to-end check

**Files:**
- Modify: `CLAUDE.md`, `README.md`, `docs/deploy-synology.md`, `docs/superpowers/specs/2026-11-22-invstr-accounts-and-trading-ui-design.md` (append "Known limitations"), `.env.example` if needed

- [ ] **Step 1: CLAUDE.md architecture.** Update it for:
  - accounts (every ledger query takes `account_id`);
  - signals global with per-account `SignalAction`;
  - the `OrderRequest` fill rules;
  - IBKR client ids +0..+3;
  - the `fees.FxFee` model.
- [ ] **Step 2: README.** Add a short "Accounts and importing" section.
- [ ] **Step 3: Deploy guide.** Note in `deploy-synology.md` that the gateway must allow client ids 17–20.
- [ ] **Step 4: Full checks.** Run the backend suite with ruff, then `npm test -- --run && npm run build` in `frontend/`. Expected: all pass, and the build writes `frontend/dist`.
- [ ] **Step 5: End-to-end smoke** (Yahoo only, scratch database).
  1. Start uvicorn with `DATA_SOURCES='["yahoo"]'`.
  2. Create account "Wealthsimple TFSA" with a FIXED fee of 2.00.
  3. Import via typed rows: SHOP (CAD) 10 @ 120.00, and AAPL (USD) 5.5 @ 180.00, which floors to 5. Use cash CAD 1,000, USD 50.
  4. Preview a USD market buy and check the fee row shows 2.00.
  5. Place it, then run `POST /api/runs`, and confirm the order fills or waits for the next session.
  6. Confirm the AAPL position has a NULL stop and that account 1 is unchanged.
- [ ] **Step 6: Image build.** Run `scripts/build-image.sh`. Expected: `dist/invstr-image.tar.gz` is written.
- [ ] **Step 7: Commit.** `git commit -m "docs: accounts, ticket and import; client ids 17-20"`
