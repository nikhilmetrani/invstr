# invstr: strategies and paper strategy tests

Date: 2026-11-22
Status: Approved in chat by the owner ("go ahead") on the proposal; this document writes it down.
Builds on: `2026-11-21-invstr-design.md` (sections 4.1, 4.6) and `2026-11-22-invstr-accounts-and-trading-ui-design.md`.

## 1. Intent

The owner wants to **try several strategies side by side on paper accounts** and see which does
best. Today there is one seeded strategy (RSI 30/70), no way to see, create or change a strategy,
and every signal has to be acted on by hand, so running one account per strategy would mean
clicking every signal in every account every day.

The shape the owner approved: **one paper account per strategy, each trading its own signals
automatically, with a page that compares them.** The owner opted out of further questions and
asked Claude to propose; everything below that is not in the approved proposal is marked as
Claude's call.

## 2. Goals, non-goals, anti-goals

Goals
- A Strategies page: list, create (menu builder), duplicate, archive or delete strategies.
- Automatic trading as a per-account setting.
- "Test this strategy": one action that makes a paper account set up to test a strategy.
- A comparison of results: a chart and a table.

Non-goals (this round)
- Backtesting on past data (still planned; the comparison table should be able to hold
  backtest rows later, so keep the metric functions independent of where the trades came from).
- New indicators or condition types beyond what `invstr/strategy/rules.py` supports today.
- Real orders. **The app never places real orders**; automatic trading is paper only.

Anti-goals (would make this a failure even if it works)
- **Results that mix two sets of rules.** Editing a strategy after it has traded would make its
  numbers meaningless. Hence rules lock (4.1).
- **Selling the owner's imported real-portfolio copy automatically.** Imported holdings are never
  sold by automatic trading (same rule as stops today).
- **Automatic trading that behaves differently from a manual order.** Automatic orders go through
  `OrderRequest` / `place_order` and fill exactly like orders placed from the ticket.
- **Comparisons skewed by different starting cash or deposits.** Returns are time-weighted
  (existing TWR), shown in %.

## 3. Constraints

- Everything in `CLAUDE.md` holds: money is `Decimal`, shares are fractional `Decimal`, engine
  functions flush and callers commit, every ledger query filters by `account_id`, migrations are
  Alembic and applied on start.
- The daily run stays one transaction per day under `RUN_LOCK`, in the existing order; automatic
  trading slots into it (4.2).
- Strategy definitions keep the existing `StrategyDef` JSON shape (`buy_all`, `sell_any`,
  `stop_pct`), so the seeded RSI strategy and existing signals keep working.

## 4. Decisions

### 4.1 Strategies (approved)

- **Strategies page** (new nav item "Strategies", route `/strategies`). Each strategy shows:
  its name; its rules in plain words, e.g. "Buy when RSI 14 < 30 · Sell when RSI 14 > 70 ·
  Stop 10%"; its stock lists; which accounts use it; and its trade results (4.4).
- **Builder** (create, and edit while unlocked), in a `Drawer` like the rest of the app:
  - Name (required, unique).
  - **Buy when ALL of** and **Sell when ANY of**: rows of
    `[indicator + period] [is above | is below | crosses above | crosses below] [number | indicator + period]`.
    Indicators: RSI, SMA, EMA (with a period), close, volume, average volume (with a period).
    At least one row in each; add and remove rows. (open/high/low exist in `rules.py`; Claude's
    call: offer them too, they cost nothing.)
  - **Stop %** (0 < x < 100).
  - **Stocks to scan**: "All watchlists" (default) or a pick of specific watchlists.
- **Rules lock once the strategy has traded.** "Traded" = any order or position carries its
  `strategy_id`. A locked strategy can still be renamed, have its stock lists changed (Claude's
  call: which stocks it scans does not change what a rule means), be paused, be archived.
  To change rules the owner **duplicates** it (copies rules and lists, name "<name> (copy)",
  unlocked).
- **Delete** only a strategy that has never traded (also removes its signals, signal actions and
  account assignments). A strategy that has traded can only be **archived**: it stops generating
  buy signals, stays assigned where it was, and is listed under "Archived" with its results.
  Archived strategies can be restored.
- **Pause** (Claude's call): the existing `Strategy.active` flag, shown as a switch. Paused means
  no new buy signals; it is not archiving. Archiving also pauses.
- **Paused and archived strategies still close what they opened** (Claude's call; a change from
  today, where an inactive strategy produces no signals at all and its positions exit only by
  stops): `generate_signals` still evaluates sell rules for positions they own, and
  `visible_signals` shows those sells. They no longer get sells for imported holdings and no
  buys.

### 4.2 Automatic trading (approved)

- New account setting **"Trade signals automatically"** (`Account.auto_trade`, default off),
  shown in the account settings drawer.
- In `run_day`, after `generate_signals(d)` and before the snapshots, for each account with
  `auto_trade` on (account id order):
  - **Sells first:** every visible SELL signal (`visible_signals`) whose position is **owned by
    the signal's strategy** (`pos.strategy_id == sig.strategy_id`, `source == "APP"`) gets a
    MARKET DAY sell of all the position's shares, linked to the signal.
    Imported and manual holdings are never sold automatically.
  - **Then buys:** visible BUY signals, strongest first, using `fundable_flags`, which already
    spends a copy of the account's cash strongest-first. Each fundable signal gets a MARKET DAY
    buy of the suggested shares (`sizing.shares`), linked to the signal, with the strategy's
    stop % (4.3). Signals not fundable (no cash, no room) are left unbought.
  - Orders are placed with `now` = market date `d` at the run time (not the wall clock), so
    `fill_on` is the next session and a multi-day catch-up fills them on the following day in
    the same catch-up.
- A sell order for the same position already pending, or an order that `place_order` refuses,
  is skipped and noted in the run message for that account (Claude's call: never fail the run
  over one order).
- Accounts with it off behave as today. The owner can still use the ticket on an auto account.
- Home for an auto account shows a short line under the signals heading: "Trades its signals
  automatically. Signals left here weren't bought (not enough cash or room)." (Claude's call.)

### 4.3 Strategy stop % (Claude's call)

`StrategyDef.stop_pct` exists but today every buy uses the account's `stop_pct`. From now on a
buy **placed from a strategy's signal** (automatic or from the ticket) defaults to the
strategy's stop %, and sizing for that signal uses the same stop. Manual buys not from a signal
keep the account's stop %. The ticket still lets the owner change the stop.

### 4.4 Results and comparison (approved)

- **Per strategy** (on its card, across all accounts): closed trades, win rate, average gain %,
  average loss %, realized P&L in CAD, value of open holdings in CAD. Computed from trades on
  positions owned by the strategy; USD converted with each trade's stored `fx_rate`.
- **Compare section** on the Strategies page, over the accounts with automatic trading on
  (Claude's call: those are the test accounts; a toggle "Include all accounts" adds the rest):
  - **Chart**: one line per account, cumulative time-weighted return in % from each account's
    first snapshot, with a legend that hides/shows lines. Range tabs like Home's.
  - **Table**, one row per account: its strategies, return (TWR since start), largest drop
    (max drawdown of the TWR curve), closed trades, win rate, average gain %, average loss %,
    and % of the account in open holdings. Trade metrics use only strategy-owned positions.
- Metric functions take a list of trades / a value series, not an account, so backtests can
  reuse them later.

### 4.5 "Test this strategy" (approved)

A button on each (non-archived) strategy opens a small drawer: account name (default = the
strategy's name, made unique like the Wealthsimple import does), starting cash in CAD (default
= the app's starting cash setting). Creating it: `create_account` (settings copied from the
template as today), strategies set to **only this one**, `auto_trade` on, platform "Paper test".
Then the owner lands on the Strategies page with the new account in the comparison.

### 4.6 Navigation (Claude's call)

Desktop sidebar: Home, Activity, Watchlists, **Strategies**, Accounts, Settings. Phone tab bar
keeps five tabs: Home, Activity, Lists, **Strategies**, Accounts; Settings moves to a link in the
Accounts page header on phones (it stays in the sidebar on desktop).

## 5. Data changes

Migration 0006:
- `strategies.watchlist_ids` JSON, default `[]` (empty = all watchlists).
- `strategies.archived` boolean, default false.
- `strategies.created_at` datetime.
- `accounts.auto_trade` boolean, default false.

Signal generation: `universe(s)` becomes per strategy (the strategy's watchlists, or all).
`refresh_latest_signals` and everything else calling `generate_signals` keep working unchanged.

## 6. API (shape left to the builder, needs)

- `GET /api/strategies` → strategies with definition, watchlist_ids, active, archived, locked,
  assigned account ids/names, and per-strategy results. (The existing `{id, name}` consumers —
  account settings checkboxes — must keep working; archived strategies are not offered there.)
- `POST /api/strategies`, `PUT /api/strategies/{id}` (rules refused with 409 when locked),
  `POST /api/strategies/{id}/duplicate`, `POST /api/strategies/{id}/archive` / `restore`,
  `DELETE /api/strategies/{id}` (409 if it has traded), `POST /api/strategies/{id}/test`.
- `GET /api/compare?include_all=` → per account: series and table metrics.
- Account settings gain `auto_trade`.

## 7. Left to the builder

Visual layout within the existing design language (PageHeader with "New strategy" top right,
Drawers, cards), exact copy, endpoint and component names, how plain-words rules are rendered,
validation limits (Claude suggests periods 2–200 to fit the 400-bar frame, at most 5 rows per
side, names up to 60 characters).

## 8. Builder-check rulings (Claude's calls)

1. **Auto buys respect risk and concentration across the day.** `fundable_flags` accumulates,
   per account, the planned loss and exposure of the signals it has already funded in the same
   pass, per symbol (the owner's risk and concentration rules are per stock), so two signals for the same stock from two strategies can't jointly exceed the
   cap. Portfolio value stays fixed for the pass (same as the ticket). It sizes each signal with
   its strategy's stop % (4.3). The dashboard uses the same function, so what Home marks fundable
   is what auto-trading buys.
2. **Strategy stop at sizing and at fill.** A buy linked to a signal gets
   `stop_mode="PCT", stop_value=<strategy stop_pct>` unless the ticket sends a stop explicitly;
   `place_order` already takes `strategy_id` from the signal. `suggest` takes an optional
   `stop_pct` and the ticket passes the signal's strategy stop when it was opened from a signal.
3. **"Traded" = the strategy owns any position (any status) or any FILLED order.** Cancelled or
   expired orders and skipped signals don't lock. A PENDING auto order doesn't lock until it
   fills; editing rules while one is pending is allowed (it fills as an ordinary order).
   Delete is refused under the same test; deleting removes its signals (and their actions),
   nulls `signal_id`/`strategy_id` on its unfilled orders, and removes assignments.
4. **Pause/archive:** `generate_signals` loops over all non-deleted strategies; BUYs and sells
   of imported holdings only for active ones, sells of owned positions for all.
   `visible_signals` admits a SELL of a position the strategy owns regardless of `active`.
   Stops are per position and unaffected.
5. **Narrowing a strategy's lists:** saving `watchlist_ids` marks that strategy's NEW BUY signals
   for symbols no longer scanned as SUPERSEDED. Sells are over positions and unaffected.
6. **Catch-up and retries:** `now` for auto orders = `datetime.combine(d, RUN_TIME, TORONTO)`.
   Orders placed on the last day of a catch-up stay PENDING until the next run, like any order.
   A day is one transaction, so a failed attempt leaves no orders; a PARTIAL retry of the same
   day finds the signals already ACTED and places nothing twice. Late days auto-trade too (their
   orders fill at the next session's open after `d`, which in a catch-up is still in the past
   and is processed by the next day in the loop — the same as a manual order would have been).
7. **Metrics:** a "closed trade" is a SELL `Trade` (partial sells count separately). Win = its
   `realized_pnl > 0`. Gain % = `realized_pnl / (avg_cost × shares)` on that trade (SELL trades
   store `avg_cost`; older ones without it are skipped for % but counted for P&L). Realized P&L
   in CAD = Σ `realized_pnl × fx_rate` (already net of commissions; FX fees are not attributed to
   strategies). Open holdings value = current market value of the strategy's OPEN positions in
   CAD via the existing valuation helpers. Return series = cumulative TWR from daily snapshots
   (`_chain` over consecutive snapshots), starting at 0% at each account's first snapshot;
   range tabs cut by date and rebase to 0% at the range start. Largest drop = max drawdown of
   that cumulative curve. "% in holdings" = open holdings value / account total on the latest
   snapshot day.
8. **Test account name:** reuse the uniquifying idea of `routes_import._default_name` (move a
   generic helper to `accounts.py`: name, then "name 2", "name 3"…). After `create_account`, call
   `set_account_strategies(s, id, [strategy_id])`, which replaces the RSI default. Platform text
   is free-form; "Paper test" is just a value. A starting deposit is made as `create_account`
   already does.
9. **Migration 0006:** `watchlist_ids` JSON NOT NULL server default `'[]'`; `archived` and
   `auto_trade` boolean NOT NULL server default `0`; `created_at` nullable, set to now for
   existing rows. Tests build their DB through `init_db`, so fixtures get it automatically.
10. **Validation in `StrategyDef`/`Operand`:** rsi/sma/ema/avg_volume require `period` 2–200;
    other indicators take no params; ≤5 conditions per side; stop 0<x<100. The seeded definition
    satisfies this. Ranking stays `strength()` on the first buy row; the builder UI says "Signals
    are ranked by how far past the first buy rule the stock is."
11. **Compare empty states:** no auto accounts → "No strategy tests yet. Use Test this strategy on
    a strategy to start one." An account with no snapshots yet shows in the table with "—" and no
    line. The strategies column lists the assigned strategy names.
