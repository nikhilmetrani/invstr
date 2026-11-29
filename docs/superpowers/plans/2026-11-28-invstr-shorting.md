# Short Selling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Shorting in invstr. Manual Short and Cover orders work in both account kinds, and long or short strategies trade by themselves. Collateral, borrow fees and margin calls are modelled, and the morning scan gains a losers list.

**Architecture:**
- A position gets a `direction` (LONG/SHORT) and keeps positive shares.
- Orders, trades and signals gain the sides SHORT and COVER.
- One small module, `invstr/direction.py`, holds every sign flip: value, P&L, stop hit and fill. Every caller that computes `last × shares` or `(last − avg) × shares` uses it.
- Collateral is stored on the position and subtracted from spendable cash.
- The day engine and the daily run reuse the same position, cash and fee code.

**Tech Stack:** FastAPI, SQLAlchemy, SQLite and Alembic. Pydantic v2 and pandas. React, TypeScript and Vitest.

**Spec:** `docs/superpowers/specs/2026-11-28-invstr-shorting-design.md` (mockups: `2026-11-28-invstr-shorting-mockups.html`). Read both before starting.

## Global Constraints

- Money and shares are `Decimal` and never float. Use `cash()` for 2 dp, `px()` for prices and `qty()` / `whole()` for shares. Shares stay **positive** for shorts.
- **Transactions:** engine functions `flush`; callers `commit`. Every ledger query filters by `account_id`.
- **New account settings and defaults:**
  - `short_enabled` False
  - `short_margin_pct` 50
  - `borrow_fee_pct` 3.0 (per year)
  - `short_stop_pct` 10
  - `max_short_pct` 30 (nullable = no cap)
- **New sides:** `SHORT` opens or adds to a short; `COVER` reduces it. `BUY` and `SELL` are unchanged for longs.
- **New cash entry kinds:** `SHORT` (+proceeds), `COVER` (−cost), `BORROW_FEE` (−fee).
- **One direction per stock per account.** SHORT is refused with an OPEN long or a pending BUY in the stock, and BUY with an OPEN short or a pending SHORT. Refusal texts:
  - "Sell your shares first, then short"
  - "Cover first, then buy"
- **Shorting off:** Short is refused with "shorting is off for this account". Covers still work, and open shorts keep paying fees.
- **The app never places real orders.** Nothing here touches the gateway.
- **UI follows the Ledger rules in CLAUDE.md:** tokens only, Seg for form choices, one primary action per view, and no native selects. Copy comes from the mockups.
- **Commands:**
  - Backend tests: `cd backend && .uv/bin/uv run pytest -q`
  - Lint: `.uv/bin/uv run ruff check .`
  - Frontend: `cd frontend && npm test -- --run && npm run build`

## Review Focus

These are the five likeliest ways this breaks for a real user that no single task's happy-path tests cover:

1. **A USD short in a CAD-heavy account.** The margin must auto-convert from CAD with the FX fee, like a buy. The proceeds stay USD and locked, and spendable USD is never negative after the fill. Test in Task 6.
2. **A partial cover followed by another short merged into the same position.** Collateral, average cost and realized P&L must add up as if both trades were whole. Test in Task 4.
3. **A short gapping up through its stop.** It covers at the open, not at the stop, and the loss can exceed the stop distance. If the loss passes the collateral, the balance may go negative but the run never fails. Test in Task 7.
4. **Withdrawing or converting while shorts are open.** These must not touch locked collateral (`InsufficientCash`). Test in Task 3.
5. **A day short left open overnight with "Flatten at close" off.** It pays the borrow fee at the close and is margin-checked the next morning, and nothing touches `RUN_LOCK`. Test in Task 14.

---

## File Structure

**Backend, new:**
- `invstr/direction.py`: side and direction constants and sign helpers (pure).
- `invstr/paper/borrow.py`: borrow fees (investing and day).
- `invstr/paper/margin.py`: margin call checks.
- `alembic/versions/0018_short_selling.py`
- `tests/test_direction.py`
- `tests/test_migration_0018.py`
- `tests/paper/test_shorts.py`
- `tests/paper/test_borrow.py`
- `tests/paper/test_margin.py`
- `tests/day/test_shorts.py`

**Backend, modified (main ones):**
- `models.py`, `accounts.py`, `sizing.py`, `strategies.py`, `account_stocks.py`
- `paper/`: `cash.py`, `positions.py`, `orders.py`, `stops.py`, `valuation.py`, `autotrade.py`, `imports.py`, `replay.py`, `metrics.py`
- `engine/`: `signals.py`, `daily_run.py`
- `strategy/`: `rules.py`, `library.py`
- `day/`: `rules.py`, `orders.py`, `engine.py`, `limits.py`, `scan.py`, `ibkr_intraday.py`, `yahoo_intraday.py`, `data.py`, `replay.py`, `library.py`, `live.py`
- `services/`: `orders.py`, `notifications.py`, `scan_view.py`, `overview.py`, `scorecard.py`, `research.py`, `stock_page.py`, `day_chart.py`, `activity.py`
- `replays/`: `common.py`, `sides.py`
- `api/`: `schemas.py`, `routes_orders.py`, `routes_day.py`, `routes_import.py`, `routes_dashboard.py`
- `mcp/write_tools.py`

**Frontend, modified:**
- `api.ts`
- `components/`: `OrderTicket.tsx`, `HoldingsList.tsx`, `AccountPanel.tsx`, `DayLimitsFields.tsx`, `BracketTicket.tsx`, `day/DayPositions.tsx`, `SignalList.tsx`, `DayStrategyForm.tsx`, `ConditionRows.tsx` (headings only), `ScanPicks.tsx`, `ScanStrip.tsx`, `replays/trades/*`, `valueBits.tsx`
- `pages/`: `Strategies.tsx`, `activityTimeline.ts`
- the stock page fixed bar (in `components/stock/`)

---

### Task 1: Direction helpers, migration 0018, models

**Files:**
- Create: `backend/invstr/direction.py`, `backend/alembic/versions/0018_short_selling.py`, `backend/tests/test_direction.py`, `backend/tests/test_migration_0018.py`
- Modify: `backend/invstr/models.py`

**Interfaces:**
- Produces, in `invstr/direction.py`:
  - `LONG = "LONG"`, `SHORT = "SHORT"`
  - `OPEN_SIDE = {"LONG": "BUY", "SHORT": "SHORT"}`, `CLOSE_SIDE = {"LONG": "SELL", "SHORT": "COVER"}`
  - `DIRECTION_OF = {"BUY": "LONG", "SELL": "LONG", "SHORT": "SHORT", "COVER": "SHORT"}`
  - `OPENING_SIDES = ("BUY", "SHORT")`, `CLOSING_SIDES = ("SELL", "COVER")`
  - `sign(direction: str) -> int` returns +1 or −1
  - `market_value(direction, shares: Decimal, price: Decimal) -> Decimal`: `cash(sign × shares × price)`
  - `unrealized(direction, shares, avg_cost, price) -> Decimal`: `cash(sign × (price − avg_cost) × shares)`
  - `gain(direction, shares, avg_cost, price) -> Decimal`: unrounded `sign × (price − avg_cost) × shares`
  - `stop_hit(direction, low: Decimal, high: Decimal, stop: Decimal) -> bool`: LONG `low <= stop`, SHORT `high >= stop`
  - `stop_fill(direction, open_: Decimal, stop: Decimal) -> Decimal`: LONG `min(open, stop)`, SHORT `max(open, stop)`
  - `target_hit` / `target_fill`, the mirrors (LONG `high >= target` at `max`, SHORT `low <= target` at `min`)
  - `stop_from_pct(price, pct, direction) -> Decimal`: LONG `px(price × (1 − pct/100))`, SHORT `px(price × (1 + pct/100))`
- Produces model columns:
  - `Position.direction` String default "LONG", server_default "LONG"
  - `Position.collateral` DecimalText nullable: stock currency, SHORT only
  - `CashEntry.position_id` FK positions nullable
  - `Order.trigger` String nullable: NULL or `"MARGIN_CALL"`
  - `Account.short_enabled` Boolean default False
  - `Account.short_margin_pct` DecimalText default 50
  - `Account.borrow_fee_pct` DecimalText default "3.0"
  - `Account.short_stop_pct` DecimalText default 10
  - `Account.max_short_pct` DecimalText nullable, default 30
  - `DayScan.side` String default "UP", server_default "UP": `UP` | `DOWN`
- Signal partial unique indexes are rebuilt with `side IN ('BUY','SHORT')` (keyed by symbol) and `side IN ('SELL','COVER')` (keyed by position), for both the live and the replay pairs.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_direction.py
from decimal import Decimal as D
from invstr import direction as dr

def test_short_value_and_pnl_flip():
    assert dr.market_value("SHORT", D(40), D("141.10")) == D("-5644.00")
    assert dr.unrealized("SHORT", D(40), D("152.30"), D("141.10")) == D("448.00")
    assert dr.unrealized("LONG", D(40), D("152.30"), D("141.10")) == D("-448.00")

def test_short_stop_hits_on_high_and_gaps_fill_at_open():
    assert dr.stop_hit("SHORT", D(150), D(168), D("167.53"))
    assert not dr.stop_hit("SHORT", D(150), D(167), D("167.53"))
    assert dr.stop_fill("SHORT", D(175), D("167.53")) == D(175)
    assert dr.stop_from_pct(D("152.30"), D(10), "SHORT") == D("167.53")
```

`tests/test_migration_0018.py` follows `test_migration_0017.py`. It upgrades a 0017 DB that has one position and one account, then asserts:
- the position's `direction == "LONG"` and `collateral is None`
- the account has `short_enabled == 0`, `short_margin_pct == "50"`, `borrow_fee_pct == "3.0"`, `short_stop_pct == "10"`, `max_short_pct == "30"`
- inserting two SHORT signals with the same (run_date, strategy, symbol) raises `IntegrityError`

- [ ] **Step 2: Run them and see them fail**

Run: `.uv/bin/uv run pytest tests/test_direction.py tests/test_migration_0018.py -q`
Expected: FAIL (module `invstr.direction` and the 0018 revision are missing).

- [ ] **Step 3: Implement `invstr/direction.py`, the model columns and migration 0018**

`down_revision` is 0017's id. Rebuild the four signal indexes with drop + create, and update the `Signal.__table_args__` `sqlite_where` texts to match.

- [ ] **Step 4: Run the tests and see them pass**

Run: `.uv/bin/uv run pytest tests/test_direction.py tests/test_migration_0018.py tests/test_db_seed.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/invstr/direction.py backend/invstr/models.py backend/alembic/versions/0018_short_selling.py backend/tests/test_direction.py backend/tests/test_migration_0018.py
git commit -m "feat(shorts): direction helpers, migration 0018"
```

### Task 2: Short settings on accounts

**Files:**
- Modify: `backend/invstr/accounts.py` (`AccountSettings`, `_DECIMAL_FIELDS`, `_EDITABLE`, `_validate`, `update_account`), `backend/invstr/api/schemas.py` (`AccountSettingsBody`), and the accounts list/summary JSON wherever `risk_pct` is returned
- Test: `backend/tests/test_accounts.py`

**Interfaces:**
- Produces: `AccountSettings` gains `short_enabled: bool`, `short_margin_pct: Decimal`, `borrow_fee_pct: Decimal`, `short_stop_pct: Decimal` and `max_short_pct: Decimal | None`. All five are editable through `update_account` and the existing settings endpoint.
- Validation rules:
  - `short_margin_pct` in [0, 300]
  - `borrow_fee_pct` in [0, 100)
  - `short_stop_pct` in (0, 100)
  - `max_short_pct` None, or in (0, 100]
  - `short_enabled` must be a bool

- [ ] **Step 1: Write failing tests**
  - `test_short_settings_defaults`: `account_settings(s, 1)` has `short_enabled is False`, `short_margin_pct == 50`, `borrow_fee_pct == D("3.0")`, `short_stop_pct == 10` and `max_short_pct == 30`.
  - `test_short_settings_validate`: `update_account(s, 1, short_margin_pct="-1")` raises ValueError naming `short_margin_pct`; `max_short_pct=None` is accepted.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/test_accounts.py -q`. Expected: the 2 new tests FAIL.
- [ ] **Step 3: Implement.** `short_enabled` follows the `auto_trade` bool pattern. `max_short_pct` accepts `None`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): per-account short settings`.

### Task 3: Collateral in cash

**Files:**
- Modify: `backend/invstr/paper/cash.py`
- Test: `backend/tests/paper/test_cash.py`

**Interfaces:**
- Produces:
  - `locked_collateral(s, *, account_id: int) -> dict[str, Decimal]`: the sum of `Position.collateral` over the account's OPEN SHORT positions, per currency of the symbol.
  - `spendable(...)` subtracts `locked_collateral` from each currency. Its docstring says so.
  - `withdraw` and `convert` check `balance − locked` instead of the balance, and raise `InsufficientCash` otherwise.
  - `reserved(...)` also covers PENDING LIMIT SHORT orders: `cash(shares × limit × short_margin_pct/100) + commission`.
  - `book_short_cash(s, *, account_id, trade_id, position_id, currency, proceeds, margin, commission, bal, rate, fee, on) -> None`. When `margin + commission` exceeds `bal[currency]` for a USD stock, it converts the USD shortfall from CAD first, exactly like `book_buy_cash`. It then adds a `SHORT` entry of +proceeds and a `COMMISSION` entry, both with `trade_id` and `position_id`. Flushes.

- [ ] **Step 1: Write failing tests** (helpers from `tests/paper/helpers.py`; the position is built directly):

```python
def test_collateral_is_not_spendable(s):
    deposit(s, D(10000), FRI, account_id=1)
    sym = symbol(s, "SHOP.TO")
    s.add(CashEntry(account_id=1, date=MON, currency="CAD", amount=D("6092.00"), kind="SHORT"))
    s.add(Position(account_id=1, symbol_id=sym.id, shares=D(40), avg_cost=D("152.30"),
                   direction="SHORT", collateral=D("9138.00"), opened_on=MON, status="OPEN"))
    s.flush()
    assert balances(s, account_id=1)["CAD"] == D("16092.00")
    assert spendable(s, MON, account_id=1)["CAD"] == D("6954.00")
    with pytest.raises(InsufficientCash):
        withdraw(s, "CAD", D("7000"), MON, account_id=1)
```

  Also add `test_limit_short_reserves_margin`: a PENDING LIMIT SHORT of 10 shares @ 100 with margin 50% and commission 1 gives `reserved(...)["CAD"] == D("501.00")`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/paper/test_cash.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the functions above.
- [ ] **Step 4: Run** the whole paper suite: `.uv/bin/uv run pytest tests/paper -q`. Expected: PASS, with longs unaffected.
- [ ] **Step 5: Commit** with `feat(shorts): locked collateral, short cash booking`.

### Task 4: Closing either direction (`sell_shares`) and exposure

**Files:**
- Modify: `backend/invstr/paper/positions.py`
- Test: `backend/tests/paper/test_shorts.py` (new)

**Interfaces:**
- Consumes: `direction.gain`, `CLOSE_SIDE`, `OPEN_SIDE`.
- Produces:
  - `sell_shares(...)`: same signature, now direction-aware. On a SHORT position:
    - the trade side is `COVER`
    - the cash entry is `COVER` −`cash(price × shares)`, with `position_id`
    - collateral is released: the whole remainder on a full cover, else `cash(collateral × shares / pos.shares)`
    - the gain uses `direction.gain`
    - buy-commission allocation sums the position's opening-side commissions (`OPEN_SIDE[pos.direction]`)
    - the commission cap is `max(0, min(commission, spendable + released − cost))`
    - a cover is never refused for cash, so the balance may go negative
  - `_cumulative_gain` and `_trade_sum` use the closing and opening sides of the position's direction.
  - `exposure_for_symbol` for a SHORT counts planned loss as `shares × (stop − avg_cost) × fx`, and `shares × price × fx × stop_pct/100` without a stop.

- [ ] **Step 1: Write failing tests**
  - `test_cover_books_pnl_and_releases_collateral`: an open short of 40 @ 152.30 with collateral 9138.00 and +6092.00 SHORT cash on 10,000 CAD. After `sell_shares(..., price=D("141.10"), commission=D(0))`:
    - `trade.side == "COVER"` and `trade.realized_pnl == D("448.00")`
    - the position is CLOSED
    - `balances["CAD"] == D("10448.00")` and `spendable(...)["CAD"] == D("10448.00")`
  - `test_partial_cover_releases_pro_rata`: short 40 @ 100 with collateral 6000.00. Cover 10 @ 90 gives `realized_pnl == D("100.00")`, the position OPEN with 30 shares, and `collateral == D("4500.00")`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/paper/test_shorts.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/paper -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): cover through sell_shares, short exposure`.

### Task 5: Sizing for shorts

**Files:**
- Modify: `backend/invstr/sizing.py`
- Test: `backend/tests/test_sizing.py`

**Interfaces:**
- Produces:
  - `stop_for(price, stop_pct, direction="LONG")`, which delegates to `direction.stop_from_pct`.
  - `SizingInput.direction: str = "LONG"`. For SHORT, `stop_price` must be above the price and `risk_per_share = stop − price`. The error text is "price and stop - price must be positive".
  - `SizingInput.short_room_cad: Decimal | None = None`. When set, it adds a third cut, `by_short = whole(room / (price × fx))`, and `limited_by` can be `"short cap"`.

- [ ] **Step 1: Write failing tests**
  - `test_short_sizing_uses_stop_above`: portfolio 25,000, risk 1%, concentration 25%, price 152.30, stop % 10, SHORT. The result has `stop_price == D("167.53")` and `shares == whole(250 / 15.23) == 16`.
  - `test_short_cap_limits`: the same input with `short_room_cad=D(1000)` gives `shares == 6` and `limited_by == "short cap"`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/test_sizing.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): short sizing and short cap`.

### Task 6: Placing and filling SHORT and COVER orders (investing)

**Files:**
- Modify: `backend/invstr/paper/orders.py`
- Test: `backend/tests/paper/test_shorts.py`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces:
  - `SIDES = ("BUY", "SELL", "SHORT", "COVER")`.
  - `OrderRequest` changes: `position_id` is required for SELL and COVER (`_position_to_close` replaces `_position_to_sell`). It checks the position's direction matches the side, and the duplicate check covers that closing side.
  - `place_order` refusals, checked before anything is added:
    - SHORT when `short_enabled` is off: "shorting is off for this account"
    - SHORT with an OPEN LONG or PENDING BUY in the symbol: "Sell your shares first, then short"
    - BUY with an OPEN SHORT or PENDING SHORT: "Cover first, then buy"
  - A SHORT's default stop is `PCT`: the signal strategy's `stop_pct` for a signal order, else the account's `short_stop_pct`.
  - `_fill_price` for limits: SHORT fills like SELL (`high >= limit` at `max(open, limit)`); COVER fills like BUY (`low <= limit` at `min(open, limit)`).
  - `_stop_at_fill(order, price, direction)`: a SHORT PRICE stop at or below the fill is ignored (`STOP_BELOW_FILL = "stop below fill price ignored"`).
  - `max_short_shares(price, currency, bal, rate, fee, commission, margin_pct, *, whole_shares) -> Decimal` returns `max_affordable_shares(px(price × margin_pct/100), …)`. A margin of 0 means unlimited by cash.
  - `_fill_short(s, order, sym, price, d, fx, commission, fee) -> FillResult`:
    - `n` is the smallest of the ordered shares, `max_short_shares` and the short-cap room. The room is `max_short_pct × account_value(d).total_cad / 100 − |short_cad|`, converted to shares.
    - It merges into `_merge_target(s, order)`, which now also matches `Position.direction == DIRECTION_OF[order.side]`.
    - The position gets `direction="SHORT"` and `collateral += cash(proceeds) + cash(proceeds × margin/100)`.
    - Trade side `SHORT`; then `book_short_cash`.
  - `fill_orders_for` order: SELL and COVER first, then BUY and SHORT in placement order. A COVER fills through `_fill_sell`. The trade reason is `order.trigger` if set, else SIGNAL or MANUAL.

- [ ] **Step 1: Write failing tests** (10,000 CAD, shorting on, commission 0, bars on MON):
  - `test_short_market_fills_at_open_and_locks_collateral`: SHORT 40 SHOP.TO placed FRI, MON open 152.30. The position has direction SHORT, 40 shares, avg 152.30 and collateral 9138.00. Spendable CAD is 6954.00, and the trade side is "SHORT".
  - `test_short_cut_to_margin`: with 2,000 CAD, SHORT 40 @ 152.30 fills `whole(2000 / 76.15) = 26` shares, and the note starts "reduced from 40 shares".
  - `test_limit_short_fills_on_high`: limit 155 with bar open 150 / high 156 fills at 155. With high 154 a DAY order is EXPIRED.
  - `test_usd_short_converts_margin_from_cad` (Review Focus 1): 10,000 CAD and 0 USD, fx 1.40, FX fee PCT 1.5, SHORT 10 NVDA @ 100. Spendable USD is ≥ 0 and USD balance = 1000.00 + the converted margin. An `FX_CHARGE` row exists.
  - `test_one_direction_per_stock`:
    - `hold(...)` a long, then SHORT: ValueError "Sell your shares first, then short".
    - With an open short, BUY: "Cover first, then buy".
  - `test_short_refused_when_off`: "shorting is off for this account".
  - `test_short_cap`: `max_short_pct` 10 on a 10,000 account fills ≤ 1,000 CAD of short value.
  - `test_partial_cover_then_merge_adds_up` (Review Focus 2):
    - Short 40 @ 100 (collateral 6000.00), then cover 10 @ 90 (realized 100.00).
    - A SHORT of 10 more fills at open 110 and merges. The result is avg `px((30×100 + 10×110)/40) == D("102.50")` and collateral `4500.00 + 1100.00 + 550.00 == D("6150.00")`.
    - Covering all 40 @ 100 realizes 100.00.
    - The position's `realized_pnl` sums to `D("200.00")`, and its collateral is released in full (spendable == balance).
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/paper/test_shorts.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/paper -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): short and cover orders`.

### Task 7: Short stops, margin calls, borrow fees, daily run

**Files:**
- Create: `backend/invstr/paper/borrow.py`, `backend/invstr/paper/margin.py`, `backend/tests/paper/test_borrow.py`, `backend/tests/paper/test_margin.py`
- Modify: `backend/invstr/paper/stops.py`, `backend/invstr/engine/daily_run.py`, `backend/invstr/services/notifications.py`
- Test: `backend/tests/paper/test_stops.py`, `backend/tests/test_notifications.py`

**Interfaces:**
- **`process_stops`** uses `direction.stop_hit(pos.direction, low, high, stop)` and `stop_fill`.
- **`borrow.fee_nights(currency, d) -> int`** returns `(calendar.next_session_day(currency, d) − d).days`.
  - The fee is charged **at a close for the nights until the next session**, so Friday's charge covers the weekend. This refines the spec's "Monday charge covers the weekend": a short covered at Tuesday's open then still pays for Monday night.
- **`borrow.charge(s, pos, *, on: date, price: Decimal, fee_pct: Decimal) -> CashEntry | None`**:
  - books `BORROW_FEE` of `−cash(shares × price × fee_pct/100/365 × fee_nights)` with `position_id` and note `"{n} night(s)"`
  - books nothing when the amount is 0
  - is never refused
- **`borrow.charge_borrow_fees(s, d, *, account_id) -> None`**: for every OPEN SHORT with `opened_on <= d` and a bar on `d`, calls `charge` at the bar's close.
- **`margin.margin_calls(s, d, *, account_id) -> list[str]`**: for each OPEN SHORT whose bar on `d` has `close × shares >= collateral` and no PENDING COVER:
  - cancels the position's other PENDING orders
  - places a COVER MARKET DAY order for all its shares through `place_order`, with `now` = `d` at `RUN_TIME`, then sets `trigger="MARGIN_CALL"`
  - returns notes `MARGIN_CALL_NOTE.format(ticker=…, account=…)`, where `MARGIN_CALL_NOTE = "margin call: {ticker} ({account}) covers at the next open"`
- **`run_day` order per account:** fills, stops, `margin_calls` (notes appended), `charge_borrow_fees`. Then signals, auto trade, plans and snapshot as before. Margin notes never make a run PARTIAL.
- **`build_notifications`** adds one `warn` notice per margin call note on day `d`, with key `margin:<iso d>:<ticker>`, title "Margin call on {ticker}" and a link to `/a/<account_id>#holding-<symbol_id>`. Follow how `history:` notices parse `HISTORY_CHANGED`.

- [ ] **Step 1: Write failing tests**
  - `test_short_stop_covers_at_stop` and `test_short_gap_up_covers_at_open` (Review Focus 3):
    - Short 10 @ 100, stop 110, collateral 1500.00.
    - A MON bar with open 105 and high 111 covers at 110.00.
    - A bar with open 200 covers at 200.00. Realized P&L is −1000.00, the CAD balance may go below its pre-short level, and the call does not raise.
  - `test_borrow_fee_one_night_and_weekend`:
    - 10 shares, close 100, fee 3%.
    - On TUE (next session WED): fee −0.08.
    - On FRI 2026-11-20 (next session MON 23): 3 nights, `−cash(1000 × .03/365 × 3) == D("-0.25")`.
    - The entry carries `position_id`.
  - `test_margin_call_at_collateral`:
    - avg 100, 10 shares, collateral 1500.00.
    - A close of 150 places one PENDING COVER with `trigger == "MARGIN_CALL"`; a close of 149.99 places none.
    - Running it twice places one order.
  - `test_run_day_margin_note_and_notification` in `tests/test_notifications.py`: a run message containing the note gives a notice with key `margin:2026-11-23:ABNB`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/paper/test_borrow.py tests/paper/test_margin.py tests/paper/test_stops.py tests/test_notifications.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/paper tests/engine tests/test_notifications.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): short stops, margin calls, borrow fees in the daily run`.

### Task 8: Valuation with shorts

**Files:**
- Modify: `backend/invstr/paper/valuation.py`
- Test: `backend/tests/paper/test_valuation.py`

**Interfaces:**
- `_later_shares(s, d, sides: tuple[str, ...])`. `_held_on` counts later opening trades (`OPENING_SIDES`) and later closing trades (`CLOSING_SIDES`), and returns `(pos, shares, ccy)` as before. The position carries its direction.
- `holdings_value_cad` sums `direction.market_value(...) × fx`, so it is signed.
- `Valuation` gains `short_cad: Decimal` (≤ 0: the shorts' buy-back value in CAD) and `collateral_cad: Decimal` (locked collateral in CAD). `holdings_cad` stays the net of longs and shorts, so `total = cash + holdings_cad` is unchanged in form.

- [ ] **Step 1: Write failing test** `test_value_counts_short_as_owed`:
  - 10,000 CAD; short 40 @ 152.30 filled MON; MON close 141.10.
  - `account_value(s, MON, fx, account_id=1)` gives `total_cad == D("10448.00")`, `short_cad == D("-5644.00")` and `collateral_cad == D("9138.00")`.
  - On FRI (before the short), the total is 10000.00.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/paper/test_valuation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/paper -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): value shorts as owed, short and collateral totals`.

### Task 9: One P&L helper everywhere

**Files:**
- Modify every site computing long-only value or P&L (from the code map):
  - `api/schemas.py:264-292` (`position_view`, `open_position_views`)
  - `api/routes_dashboard.py:87`
  - `day/live.py:699`
  - `services/scorecard.py:52`
  - `day/limits.py:73-107` (`daily_loss`)
  - `services/overview.py:85-96`
  - `paper/plans.py:387,512`
  - `services/research.py:242`
  - `services/stock_page.py:420-455`
  - `services/day_chart.py:96`
  - `replays/sides.py:107`
  - `paper/metrics.py:32-41`
  - `services/activity.py:20-57`
- Test: `backend/tests/paper/test_shorts.py`, `backend/tests/api/test_api.py`, `backend/tests/day/test_chart.py`

**Interfaces:**
- `position_view` adds:
  - `direction`
  - `collateral`
  - `borrow_fees_paid`: the positive sum of the position's `BORROW_FEE` entries
  - signed `market_value` and `unrealized_pnl` via `direction.market_value` / `unrealized`
- **Signed holdings** in `day_chart` and `replays/sides`: opening adds and closing subtracts **per direction**. A SHORT trade adds −shares and a COVER adds +shares, so the value is `cash + Σ signed shares × price`.
- **Trade %** (`metrics.trade_stats`, `activity.pnl_pct`): the base is `avg_cost × shares` of the closing trade for both directions. Closing trades are `CLOSING_SIDES`.
- **Activity summary** counts SHORT with buys and COVER with sells, and adds a `borrow_fees` total.
- **`plans.py`** only reads LONG positions (plans stay long only): filter `direction == "LONG"`. `exit_price` sets `stop_price` on LONG positions only.
- **`daily_loss`** uses `direction.unrealized`.

- [ ] **Step 1: Write failing tests**
  - `test_position_view_short`: a view of the Task 8 short at close 141.10 has `market_value == D("-5644.00")`, `unrealized_pnl == D("448.00")` and `direction == "SHORT"`.
  - `test_day_chart_short_value`: a day account shorts 10 @ 100 at 09:31 and minute closes run 100 → 98. The chart's value at 98 is the opening value + 20.00 − slippage cost.
  - `test_trade_stats_count_covers`: one cover with P&L +448 shows in `trade_stats` as a win of 7.35%.
  - `test_plan_exit_price_skips_shorts`: saving a plan's `exit_price` leaves the short's stop unchanged.
- [ ] **Step 2: Run** these 4 tests. Expected: FAIL.
- [ ] **Step 3: Implement.** Grep for `* pos.shares`, `- pos.avg_cost` and `"BUY"` / `"SELL"` literals in the listed files to make sure no site is left out.
- [ ] **Step 4: Run** `.uv/bin/uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `refactor(shorts): direction-aware value and P&L everywhere`.

### Task 10: Strategy direction, signals, auto trading

**Files:**
- Modify: `backend/invstr/strategy/rules.py`, `backend/invstr/day/rules.py`, `backend/invstr/strategies.py`, `backend/invstr/engine/signals.py`, `backend/invstr/paper/autotrade.py`, `backend/invstr/account_stocks.py`
- Test: `backend/tests/engine/test_signals_strategies.py`, `backend/tests/paper/test_autotrade.py`, `backend/tests/test_strategies.py`

**Interfaces:**
- **Definitions.** `StrategyDef.direction: Literal["LONG","SHORT"] = "LONG"`; `DayStrategyDef.direction` the same. `clean_definition` keeps it. `is_locked` already covers the definition, so a locked strategy can't change direction (add a test).
- **`account_stocks`:**
  - `scan_symbols(s, acc, day, side: str = "UP")` filters `DayScan.side`.
  - `stocks_for(s, acc, day, direction: str = "LONG")` = watchlists + `scan_symbols(side="UP" if LONG else "DOWN")`.
- **`generate_signals`:**
  - The candidate stocks per strategy use `stocks_for(..., direction=sd.direction)`.
  - The entry side is `OPEN_SIDE[sd.direction]` and the exit side is `CLOSE_SIDE[...]` on positions of that direction.
  - `pending_sell_pos` also counts PENDING COVER.
  - Imported holdings get exits only from LONG strategies.
- **`replay_signals`** does the same.
- **`visible_signals`** adds the one-direction rule: hide a SHORT if the account has an OPEN LONG or a PENDING BUY in the stock, and a BUY if it has an OPEN SHORT or a PENDING SHORT. `pending_buys` covers BUY and SHORT.
- **`fundable_flags`:**
  - handles BUY and SHORT entries strongest first
  - the starting cash is `spendable` − `reserved`
  - a SHORT sizes with `direction="SHORT"` and `short_room_cad`, uses `max_short_shares`, and spends margin + commission
  - a SHORT on an account with `short_enabled` off is `fundable=False` with note "shorting is off"
- **`suggest(..., direction="LONG")`** passes it through.
- **`trade_signals`** places closes first (SELL and COVER of positions the signal's strategy owns), then fundable entries (BUY and SHORT) as MARKET DAY orders. `allowed` is per direction: `stocks_for(s, acc, d, direction=...)`.
- **`signal_stop_pct`** is unchanged; it is the strategy's `stop_pct`, used above the entry for shorts.

- [ ] **Step 1: Write failing tests**
  - `test_short_strategy_emits_short_and_cover`: a SHORT strategy "close below SMA 3" on a falling series gives a `SHORT` signal. After a short is held, "close above SMA 3" gives `COVER` with `position_id`.
  - `test_short_signal_hidden_when_long_held`.
  - `test_autotrade_places_short`: an auto-trade account with shorting on and a SHORT signal gets one PENDING SHORT MARKET DAY order whose shares equal `fundable_flags` sizing. With shorting off, it gets none.
  - `test_direction_locks_with_rules`: `update_strategy` on a locked strategy changing `direction` raises `StrategyLocked`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/engine tests/paper/test_autotrade.py tests/test_strategies.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): strategy direction, short signals and auto trading`.

### Task 11: Library short strategies

**Files:**
- Modify: `backend/invstr/strategy/library.py`, `backend/invstr/day/library.py`, `backend/invstr/seed.py`
- Test: `backend/tests/test_db_seed.py`

**Interfaces:**
- **Investing, all `direction: "SHORT"`, `stop_pct` 8:**
  - "Death cross 50/200": buy_all `sma50 crosses_below sma200`; sell_any `sma50 crosses_above sma200`.
  - "Breakdown below 20-day low": buy_all `close below lowest_low 20`, `sma50 below sma200`; sell_any `close above sma20`.
  - "RSI 2 overbought fade": buy_all `rsi2 above 95`, `close below sma200`; sell_any `rsi2 below 30`.
- **Day, mirroring the long opening-range breakout and VWAP entries in `day/library.py`, each `direction: "SHORT"`:**
  - "Opening range breakdown": stop LEVEL `or_high`, target R 2.
  - "VWAP rejection": stop LEVEL `vwap`, target LEVEL `day_low`.
- **Seeding.** Short strategies are added once per install under a new setting `strategy_library_shorts`, so existing installs get them once and deleted ones stay deleted, mirroring `strategy_library`.

- [ ] **Step 1: Write failing test** `test_short_library_added_once`: after seeding twice, each of the five names exists exactly once with `definition["direction"] == "SHORT"`. Deleting one and seeding again doesn't bring it back.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/test_db_seed.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): short strategies in the library`.

### Task 12: Imports refuse accounts with shorts

**Files:**
- Modify: `backend/invstr/paper/imports.py`, `backend/invstr/api/routes_import.py` (template, IBKR, typed and Wealthsimple bulk)
- Test: `backend/tests/paper/test_imports.py`, `backend/tests/api/test_api.py`

**Interfaces:**
- `class ShortsOpen(ValueError)` with message "Cover your shorts first".
- `import_snapshot` raises it when the account has an OPEN SHORT or a PENDING SHORT or COVER order.
- Routes map it to 409. The Wealthsimple bulk import refuses before any change when any linked account to be replaced has shorts.

- [ ] **Step 1: Write failing tests** `test_import_refused_with_shorts` (the paper level raises `ShortsOpen`) and `test_import_api_409_with_shorts`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/paper/test_imports.py tests/api -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): imports refuse accounts with shorts`.

### Task 13: Day short brackets (orders and specs)

**Files:**
- Modify: `backend/invstr/day/rules.py`, `backend/invstr/day/orders.py`, `backend/invstr/day/limits.py`, `backend/invstr/api/schemas.py` (`BracketBody`), `backend/invstr/api/routes_day.py`
- Test: `backend/tests/day/test_shorts.py` (new), `backend/tests/day/test_orders.py`, `backend/tests/day/test_rules.py`

**Interfaces:**
- **Specs.**
  - `StopSpec.level` accepts `"or_low", "or_high", "vwap", "day_low", "day_high"`; `TargetSpec.level` accepts `"vwap", "day_high", "or_high", "day_low", "or_low"`.
  - `DayStrategyDef` validates by direction: a SHORT needs a stop level in {or_high, vwap, day_high} and a target level in {vwap, day_low, or_low}; a LONG keeps the current sets. The error text is "a short's stop must be above the entry (or_high, vwap or day_high)".
- **`BracketRequest.side: Literal["BUY","SHORT"] = "BUY"`.**
- **`stop_from_spec(spec, price, df, direction="LONG")`:**
  - SHORT PCT: `stop_from_pct`.
  - SHORT PRICE: valid if `> price`.
  - SHORT LEVEL: `level × (1 + buffer/100)`, valid if `> price`.
- **`target_from_spec(spec, price, stop, direction="LONG")`:**
  - SHORT PCT: `price × (1 − pct/100)`.
  - SHORT R: `price − r × (stop − price)`.
  - SHORT PRICE: valid if `< price`.
- **`short_fill_price(base, slippage_pct) -> Decimal`:** `px(base × (1 − slip/100))`. Covers use `buy_fill_price`.
- **`place_bracket`:**
  - refuses a SHORT when `short_enabled` is off, or when the one-direction rule fails (same texts as Task 6)
  - risk sizing uses `SizingInput(direction="SHORT", short_room_cad=...)`
  - `check_limits` counts SHORT orders with BUY ones (`buys_on`, `open_count`)
  - `no_buys_after` blocks new shorts too
  - the cash check uses the margin estimate for a SHORT
- **`EXIT_REASONS = ("MANUAL", "RULE", "LIMIT", "MARGIN_CALL")`** replaces `SELL_REASONS`.
- **`sell_now(...)`** places side `CLOSE_SIDE[pos.direction]`; the pending check covers both closing sides.
- **`BracketBody.side`** defaults to "BUY".

- [ ] **Step 1: Write failing tests**
  - `test_short_target_by_r`: `target_from_spec({"kind":"R","r":2}, D("142.18"), D("143.60"), "SHORT") == D("139.34")`.
  - `test_short_stop_level_must_be_above`: the `or_high` level 143.60 vs price 142.18 is accepted; an `or_low` of 141 for a short returns None.
  - `test_day_short_def_rejects_long_levels`.
  - `test_place_short_bracket_refused_when_off` and `test_place_short_bracket_refused_with_long_held`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/day -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): day short brackets`.

### Task 14: Day engine fills, exits, flatten, fees, margin calls

**Files:**
- Modify: `backend/invstr/day/engine.py`, `backend/invstr/day/scan.py` (`day_stocks`), `backend/invstr/day/live.py` (if it filters by side)
- Test: `backend/tests/day/test_shorts.py`

**Interfaces:**
- **Fills and exits:**
  - `_entry_price(c, order)` replaces `_buy_price`. A SHORT limit fills when `high >= limit` at `short_fill_price(max(open, limit))`; a market SHORT fills at `short_fill_price(open)`.
  - `_fill_short(s, c, order, price, day_df)` mirrors `_fill_buy`: it never merges, sets collateral, uses `book_short_cash`, logs `"Shorted {ticker} {n} @ {price}, stop {stop}[, target {t}]"` and uses event kind `SHORT`.
  - `_close_price(c, pos, base)`: LONG `_sell_price`, SHORT `buy_fill_price`.
  - `_check_exits` uses `direction.stop_hit` / `stop_fill` / `target_hit` / `target_fill`, with the stop winning.
  - Log texts: "covered" for shorts where longs say "sold". The event kind is `COVER` for shorts (add it to the `DayEvent.kind` comment).
- **`close_session`:**
  - flattens shorts too, with trade reason CLOSE and "covered at the close"
  - then, for every short still OPEN, calls `borrow.charge(s, pos, on=day, price=last close, fee_pct=account borrow_fee_pct)`
- **`process_bar`** runs, after exits for each OPEN SHORT, a margin check: when `bar.close × shares >= collateral` and no PENDING COVER, it calls `sell_now(..., reason="MARGIN_CALL")` and logs INFO "Margin call: {ticker} covers at the next minute".
- **`_check_loss_limit` "also sell everything"** closes shorts with COVER.
- **`_sell_rules`** puts COVER on SHORT positions of SHORT strategies.
- **`_buy_candidates`** builds candidates per strategy from `day_stocks(s, account_id, day, direction=<strategy's>)`. It places `BracketRequest(side=OPEN_SIDE[direction])` and checks `_bought_today` for both entry sides.
- **`day_stocks(s, account_id, day, direction: str | None = None)`**: `None` is the union over the directions of its active strategies.

- [ ] **Step 1: Write failing tests** (use the existing day test fixtures in `tests/day/test_entries.py` / `test_exits.py` as the pattern):
  - `test_day_short_stop_hits_on_high`: short 10 @ 100 with stop 101. A bar with high 101.2 covers at `buy_fill_price(101)`.
  - `test_day_short_target_on_low`.
  - `test_day_short_flattened_at_close_pays_no_fee`: no `BORROW_FEE` rows.
  - `test_day_short_held_overnight_pays_fee` (Review Focus 5): with `sell_at_close` off, the short stays OPEN after `close_session` and one BORROW_FEE row is booked. The test never takes `RUN_LOCK`; assert `RUN_LOCK` is not held during the call.
  - `test_day_margin_call_places_cover`: collateral 1500 and a bar close of 150 on 10 shares gives one PENDING COVER with reason MARGIN_CALL.
  - `test_day_short_strategy_enters`: a SHORT day strategy whose buy_all holds places a SHORT bracket that fills next minute.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/day -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/day tests/engine -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): day engine shorts, flatten, fees and margin calls`.

### Task 15: Morning scan losers

**Files:**
- Modify: `backend/invstr/day/data.py` (`IntradaySource.scan`), `backend/invstr/day/ibkr_intraday.py`, `backend/invstr/day/yahoo_intraday.py`, `backend/invstr/day/scan.py`, `backend/invstr/services/scan_view.py`, `backend/tests/fakes.py` (fake source)
- Test: `backend/tests/day/test_scan.py`, `backend/tests/day/test_ibkr_intraday.py`, `backend/tests/day/test_yahoo_intraday.py`, `backend/tests/api/test_scans_api.py`

**Interfaces:**
- **`IntradaySource.scan(market, limit, side: Literal["UP","DOWN"] = "UP")`:**
  - IBKR DOWN codes: `(("TOP_PERC_LOSE", "IBKR top % loser"), ("HOT_BY_VOLUME", "IBKR most active"))`.
  - Yahoo DOWN screens: `(("day_losers", "Yahoo day loser"), ("most_actives", "Yahoo most active"))`.
- **`run_scan`** scans both sides per market, deletes and saves rows per `(date, market, side)` with the same ranking, and the SCAN event text counts up and down: "Morning scan: N stocks in play (US 10 up, 10 down, …)". A failed DOWN scan logs DATA "… losers unavailable …" and leaves UP rows intact.
- **`scan_rows(s, day)`** rows add `"side"`.
- **`scan_view`** groups by side and labels DOWN "Falling".
- **Tests** inject fakes that return different hits per side.

- [ ] **Step 1: Write failing tests**
  - `test_scan_stores_losers`: a fake source returns AAA for UP and ZZZ for DOWN. Rows: AAA side UP rank 1, ZZZ side DOWN rank 1.
  - `test_short_strategy_uses_losers`: `stocks_for(s, acc, day, "SHORT")` contains ZZZ but not AAA.
  - `test_ibkr_down_codes` (assert the scan codes requested).
  - `test_scan_view_falling_group`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/day/test_scan.py tests/api/test_scans_api.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest tests/day tests/api -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(scan): losers list for short strategies`.

### Task 16: Replays with shorts

**Files:**
- Modify: `backend/invstr/day/replay.py` (`pass_one`, `market_picks`), `backend/invstr/paper/replay.py` (`_scan_picks`), `backend/invstr/replays/common.py` (`make_replay_account`, `account_positions`), `backend/invstr/api/schemas.py` (`ReplayBody` unchanged)
- Test: `backend/tests/day/test_replay.py`, `backend/tests/paper/test_invest_replay.py`, `backend/tests/paper/test_account_positions.py`

**Interfaces:**
- **`pass_one(daily, day, keep, side="UP")`:** DOWN scores `(−gap %) × relative volume`, both > 0. `market_picks(..., side="UP")` passes it through.
- **Scan picks follow the strategy's direction.** Investing `_scan_picks` and the day replay picks use `"DOWN"` when the replay's strategy is SHORT.
- **`make_replay_account`** copies the five short settings from the "settings from" account. Without one, it sets `short_enabled=True` (other fields default) when the strategy is SHORT.
- **`account_positions`:**
  - positions may open with SHORT; `bought` / `sold` become the opening and closing shares by direction
  - the result is `direction.unrealized` for the open part plus realized
  - borrow fees for the position are subtracted from its result
  - each row adds `direction`
- **Buy-and-hold** stays long.

- [ ] **Step 1: Write failing tests**
  - `test_pass_one_down_ranks_gap_downs`.
  - `test_invest_replay_runs_short_strategy`: a 1-month investing replay of a SHORT strategy on a falling fake series ends with a positive return and at least one COVER trade.
  - `test_account_positions_short_row`: a short covered at a profit gives a row with `direction == "SHORT"` and `result == realized − fees`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/day/test_replay.py tests/paper/test_invest_replay.py tests/paper/test_account_positions.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(shorts): replays run short strategies`.

### Task 17: API: ticket preview, stops, value strip, MCP

**Files:**
- Modify: `backend/invstr/api/schemas.py` (`OrderBody.side` accepts 4 sides), `backend/invstr/services/orders.py` (`preview_order`), `backend/invstr/api/routes_orders.py` (`set_stop`), `backend/invstr/api/routes_dashboard.py` (value fields), `backend/invstr/mcp/write_tools.py` (`place_paper_order`)
- Test: `backend/tests/api/test_api.py`, `backend/tests/mcp/` (the existing write-tool tests)

**Interfaces:**
- **`preview_order`, SHORT.** Adds `"short": {...}`, rendered by mockup 1:
  - `"proceeds"`: sale value held as collateral
  - `"margin"`: the extra
  - `"borrow_fee_day"`: `cash(proceeds × fee/100/365)`
  - `"loss_if_stopped_cad"`
  - `"buying_power_after_cad"`
  - plus `"stop_price"` and `"max_shares"` from `suggest(direction="SHORT")`
  - Warnings: "over the short cap" when it exceeds `max_short_pct`, and "shorting is off for this account".
- **`preview_order`, COVER.** Adds `"cover": {...}` with `"cost"`, `"borrow_fees_paid"`, `"commission"` and `"profit"` (`realized − fees`). `max_shares` is the position's shares, and the warning is "limit above last close" for a limit above it.
- **`set_stop` on a SHORT** refuses a stop at or below the last close: 422 "a short's stop must be above the last close".
- **Dashboard value JSON** adds `long_cad`, `short_cad` and `collateral_cad`. Cash stays the balance minus locked collateral only; pending reservations are not subtracted, so long-only accounts are unchanged.
- **MCP `place_paper_order`** accepts SHORT and COVER. COVER needs `position_id`; SHORT takes `stop_pct`. The summary reads "Short 40 SHOP.TO …" / "Cover 40 SHOP.TO …".

- [ ] **Step 1: Write failing tests**
  - `test_preview_short_numbers`: 25,000 CAD account, SHORT 40 SHOP.TO, last 152.30, shorting on. Expect:
    - `short.proceeds == "6092.00"` and `short.margin == "3046.00"`
    - `short.borrow_fee_day == "0.50"`
    - `short.loss_if_stopped_cad == "609.20"`
  - `test_preview_cover_profit`: matches mockup 1's right card, giving `cover.profit == "566.52"` with fees 4.48 and commission 1.
  - `test_set_stop_short_below_close_422`.
  - `test_dashboard_short_fields`.
  - `test_mcp_place_short_two_step`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/api tests/mcp -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.uv/bin/uv run pytest -q && .uv/bin/uv run ruff check .`. Expected: PASS, clean.
- [ ] **Step 5: Commit** with `feat(shorts): API preview, stops, value fields and Claude's order tool`.

### Task 18: Frontend: types and order ticket

**Files:**
- Modify: `frontend/src/api.ts`, `frontend/src/components/OrderTicket.tsx`
- Test: `frontend/src/components/OrderTicket.test.tsx` (create if absent, following `BracketTicket.test.tsx`)

**Interfaces:**
- **`api.ts` types:**
  - `OrderSide = "BUY" | "SELL" | "SHORT" | "COVER"` and `Direction = "LONG" | "SHORT"`
  - `Position` gains `direction`, `collateral` and `borrow_fees_paid`
  - `AccountSettings` gains the five short fields
  - the preview type gains optional `short` and `cover` blocks
  - dashboard value gains `long_cad`, `short_cad` and `collateral_cad`
  - `ScanRow` gains `side`
- **`OrderTicket`:**
  - The Seg is Buy · Sell · Short · Cover. Short and Cover are hidden when `short_enabled` is off, unless a short is held (then Cover shows).
  - Disabled sides show their reason under the Seg in a `Notice` (copy from the Global Constraints).
  - Short shows the mockup 1 left-card rows; Cover shows the right-card rows.
  - The primary button reads "Short {n} {ticker}" / "Cover {n} {ticker}".
  - The stop label is "Stop (buys back if it rises to)" and the limit label for Cover is "Limit (buy back at or below)".

- [ ] **Step 1: Write failing tests**
  - `renders four sides when shorting is on` and `hides Short when shorting is off`.
  - `holding a short offers Cover and disables Buy with reason` (expects the text "Cover first, then buy").
  - `short preview rows` (expects "Sale value (held as collateral)" and "Buying power after").
- [ ] **Step 2: Run** `cd frontend && npm test -- --run OrderTicket`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test -- --run && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(ui): Short and Cover on the order ticket`.

### Task 19: Frontend: holdings, value strip, activity, signals

**Files:**
- Modify: `frontend/src/components/HoldingsList.tsx`, `frontend/src/components/valueBits.tsx` (or wherever the Home value strip stats render), `frontend/src/pages/activityTimeline.ts` and the Activity row renderer, `frontend/src/components/SignalList.tsx`, `frontend/src/components/home/RecentActivity.tsx`
- Test: the co-located `*.test.tsx`, plus `pages/activityTimeline.test.ts`

**Interfaces (mockups 2 and 4):**
- **Holdings row:**
  - a `Tag` "Short" (or "Long", shown only when the account holds any short)
  - the value line "−C$5,644.00 / to buy back"
  - the stop marked "↑" for shorts and "↓" for longs
  - the ⋯ menu offers Cover (opening the ticket on Cover) and Edit stop
  - the "Covers when" checks reuse the `sell_check` data
- **Value strip:** "Shorts" and "Collateral held" stats appear only when `short_cad != 0`.
- **Activity:**
  - rows read "Shorted", "Covered", "Borrow fee" and "Margin call"
  - `BORROW_FEE` rows are grouped per stock per ISO week into one row: "Borrow fee {ticker} · {n} days" with the summed amount
  - the Show filter counts fees under Cash
- **SignalList:** SHORT rows get a "Short" button; COVER rows get "Cover".

- [ ] **Step 1: Write failing tests**
  - `short holding shows tag, owed value and Cover action`.
  - `value strip shows shorts only when present`.
  - `borrow fees group by week` (7 daily fee entries for one ticker in one week become 1 row with the summed amount).
  - `signal list short button`.
- [ ] **Step 2: Run** `npm test -- --run`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test -- --run && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(ui): shorts on Home, Activity and signals`.

### Task 20: Frontend: strategies and account settings

**Files:**
- Modify: `frontend/src/pages/Strategies.tsx`, `frontend/src/components/DayStrategyForm.tsx`, `frontend/src/components/AccountPanel.tsx`, `frontend/src/components/DayLimitsFields.tsx`
- Test: the co-located tests (`DayStrategyForm.test.tsx`, and add `Strategies` / `AccountPanel` tests if absent)

**Interfaces (mockups 3 and 4):**
- **Strategy editor:**
  - a "Direction" `Seg` with Long | Short, disabled when the rules are locked
  - headings "Short when all of" / "Cover when any of" and "Stop above entry" for SHORT
  - strategy cards show a `Tag` Long/Short
  - the day form swaps its stop/target level choices to the short sets and labels "Stop (above)" / "Target (below)"
- **AccountPanel "Shorting" section**, used by both kinds:
  - the toggle "Allow short selling"
  - Extra margin (% of short value), Borrow fee (% / year), Short stop (% above entry) and Max in shorts (% of value)
  - the notice text from mockup 4
- **DayLimitsFields labels:** "Flatten at close" and "No new entries after". The field names are unchanged.

- [ ] **Step 1: Write failing tests**
  - `short direction renames rule headings`.
  - `direction locked with rules`.
  - `day form offers or_high for a short stop`.
  - `shorting section saves five fields` (asserts the PATCH body).
  - `day limits labels`.
- [ ] **Step 2: Run** `npm test -- --run`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test -- --run && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(ui): short strategies and the Shorting settings`.

### Task 21: Frontend: day shorts, trades, scan, stock page

**Files:**
- Modify: `frontend/src/components/BracketTicket.tsx`, `frontend/src/components/day/DayPositions.tsx`, `frontend/src/components/replays/trades/TradesTable.tsx`, `Timeline.tsx`, `tradeStats.ts`, `frontend/src/components/ScanPicks.tsx`, `ScanStrip.tsx`, the stock page fixed Buy/Sell bar (`components/stock/`)
- Test: the co-located tests

**Interfaces (mockup 5):**
- **BracketTicket** has a Buy | Short `Seg` (Short only when shorting is on). The level choices follow the direction, and the button reads "Place short".
- **DayPositions:**
  - the bar always runs cheaper→dearer, so a short has its target on the left and its stop on the right
  - the position action is "Cover now"
  - a Short tag
- **Trades:**
  - the columns are Entry / Exit instead of Bought / Sold
  - a Short tag on short rows
  - the Timeline reads "Shorted … · covered"
  - `tradeStats` is unchanged apart from reading `direction`
- **Scan:** picks show a "Falling" group for DOWN rows.
- **Stock page bar:** shows Short when the account in view allows it, and Cover when a short is held.

- [ ] **Step 1: Write failing tests**
  - `bracket ticket short levels and button`.
  - `short bar puts target left`: assert the target label's `left` is less than the stop's.
  - `trades table entry exit columns`.
  - `scan picks falling group`.
  - `stock bar offers Short`.
- [ ] **Step 2: Run** `npm test -- --run`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test -- --run && npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** with `feat(ui): day shorts, trades, scan losers, stock page`.

### Task 22: Docs, browser check, whole-suite verification

**Files:**
- Modify: `CLAUDE.md` (Architecture: a "Short selling" bullet; update the Orders, Positions, Day trading, Accounts-choose-their-stocks and Daily-run-order bullets), `docs/day-trading.md`, `docs/replays.md`, `docs/claude-desktop.md` (the `place_paper_order` sides)

- [ ] **Step 1: Update the docs.** One bullet in CLAUDE.md names `invstr/direction.py`, collateral on the position, the `BORROW_FEE` / `SHORT` / `COVER` entries, margin calls (`paper/margin.py`, `margin:` notifications), and scan `side` UP/DOWN. Also update the daily-run order: fills, stops, margin calls, borrow fees, signals.
- [ ] **Step 2: Run the full verification.** Run `cd backend && .uv/bin/uv run pytest -q && .uv/bin/uv run ruff check . && cd ../frontend && npm test -- --run && npm run build`. Expected: all PASS.
- [ ] **Step 3: Browser check at 1440px and 400px** (per the UI consistency memory).
  - Run the dev server with `DB_PATH=./dev.db DATA_SOURCES='["yahoo"]'`.
  - Turn shorting on for a dev account and short a stock through the ticket.
  - Check the holdings row, value strip, strategy editor Direction, Shorting settings and BracketTicket Short against the mockups.
- [ ] **Step 4: Commit** with `docs: short selling`.
