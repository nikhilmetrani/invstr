# invstr: investment-strategy replays — design

Status: drafted 2026-11-24 from a conversation with the owner ("go"). Builds on the day-trading
replays (`docs/superpowers/specs/2026-11-23-invstr-day-trading-design.md`, section 3.8, and the
reworked replay flow in commit 69ccfb6).

## 1. Intent

The owner wants to replay an **investment** strategy over recent months, the way day strategies
can already be replayed over recent days. Two uses, both theirs:

1. **Decide whether a strategy is worth switching on.**
2. **Check whether it beats simply buying and holding the same stocks.**

This is the backtesting the original design (2026-11-21) planned and later specs deferred
("keep the metric functions independent of where the trades came from").

## 2. Goals, non-goals, anti-goals

Goals
- Replay any investment strategy (active, paused or archived; locked or not) over the last
  1–36 months (default 6), through the same daily pipeline real auto-trading accounts use.
- Results comparable with live accounts: the measures Compare already shows, plus a
  buy-and-hold line over the same stocks.
- A choice of stocks when starting **any** replay, investment or day trading (section 4).
- The same running experience as day replays: progress with step, count and time left;
  Stop; prices fetched first and reused.

Non-goals (this round)
- Sharpe ratio (Compare doesn't show it today; can be added to both later). *(Claude's call.)*
- Holding plans in replays: a replay account has no plans, so `evaluate_plans` has nothing to
  do. Imported holdings: a replay starts with cash only.
- Optimisation / parameter sweeps, walk-forward analysis, several replays at once.
- Real orders. **The app never places real orders.**

Anti-goals (a failure even if it works)
- **Results that look better than reality through look-ahead or survivorship bias** (from the
  original design). Each replayed day may only see prices up to that day; orders fill as they
  do in paper accounts (a signal on day *d*'s close fills at *d+1*'s open).
- **A replay that leaks into live data.** Replays must never write the global signals, change
  what Home, Signals, Holdings, Compare's live rows, the Claude scorecard, rule locking or the
  daily run see for real accounts, or hold up the daily run.
- A replay that silently uses different rules from live trading (sizing, cash rationing,
  stops, commissions, FX fee, fills). Where the replay must re-implement a step, it calls the
  same functions the daily run calls.

## 3. How an investment replay runs

### 3.1 Starting one
From an investment strategy's card (Strategies page), "Replay", in a drawer like the day
replay panel (`ReplayPanel`). The owner chooses:
- **How far back:** 1–36 months, default 6. The replay covers the run days (as `is_run_day`)
  from that many months before the last completed session through the last completed
  session.
- **Stocks** (section 4).
- **Starting cash:** CAD and USD amounts, default C$25,000 and US$25,000 (as day replays).
- **Settings from:** optionally one INVESTING account, copying risk %, concentration %, stop %,
  commission and FX fee; otherwise the app's defaults for a new account. *(Claude's call,
  mirroring "Test this strategy" and day replays' "settings from".)*

One replay runs at a time across both kinds (the existing one-at-a-time rule).

### 3.2 The replay account
A hidden `REPLAY` account, as for day replays: the starting cash deposited the day before the
first replayed day, auto trading on, only this strategy assigned. Deleting the replay deletes
the account's ledger.

### 3.3 Phase 1 — getting prices
Everything the replay needs is fetched and stored before any day is replayed, with the same
progress model as day replays (step text, `step_done` of `step_total`, overall %, time left):
- **Daily bars** for every stock in the replay's stock list, from a warm-up period before the
  first day (enough sessions for the strategy's longest indicator period, at least 200
  sessions) through the last day. Tracked stocks normally have this already (`bars` keeps about
  10 years). Stocks without enough history are fetched in batches (Yahoo batch download first,
  IBKR on the replay's client id for what Yahoo lacks), several stocks per request, with no
  network call made while a write is pending.
  - These bars are full daily bars (open, high, low, close, adjusted close, volume) because
    investment indicators need them, unlike the open/close/volume rows in `day_daily_bars`.
    Where they are stored is the builder's choice, under one rule: a stock must never end up
    with a short history in `bars` that the daily run or `backfill_bars` would then trust as
    complete. Either fetch a full history into `bars` (as `backfill_bars` would), or keep
    replay-only bars in their own table and have the replay read both.
- **USD/CAD rates** for every replayed day. Rates before the first daily run may be missing;
  fetch the range (`fetch_usd_cad`) and store it as the daily run would.
- A stock with no prices at all is dropped from the replay and listed in the replay's note.

### 3.4 Phase 2 — replaying
Day by day, oldest first, from stored data only, the daily run's per-account order of work
(`run_day`, see CLAUDE.md "Daily run pipeline"):
1. fill the account's pending orders, then stops (`fill_orders_for`, `process_stops`);
2. this strategy's signals for the day, on bars up to that day only;
3. automatic trading for the account (sells of positions it owns first, then fundable buys
   strongest first, as MARKET DAY orders that fill at the next session's open);
4. the day's snapshot.

The signals of step 2 are the replay's own: they must not be written to, or read from, the
global `signals` table that the dashboard and real accounts use (BUY signals there are
upserted per strategy and stock, so a replay would overwrite live ones). How they are held is
the builder's choice (a replay-scoped table, a scope column, or computing them in memory and
feeding the same sizing and order code that `auto_trade` uses). The rule evaluation itself
(`buy_mask`, `strength`, the sell rules, the strategy's stop %) is the live code.

Splits: the replay uses adjusted prices for signals, as live does; fills and stops use the
stored bars as paper accounts do. *(If a stored split adjustment would apply to a replay
position, follow what `apply_split` does for real accounts.)*

The replay stores a copy of the strategy's definition when it starts, so editing the strategy
during or after a replay doesn't change what it replayed. Orders still pending after the last
replayed day are cancelled and noted.

Commits: per replayed day at most, so the daily run, imports and Claude's writes get in
between; a replay never holds the write lock across a network call or a whole replay.

### 3.5 Results
In the replay panel and as data:
- the measures Compare uses (return, largest drop, win rate, average win / loss %, closed
  trades, trades per month), from the replay account's snapshots and trades with the existing
  metric functions;
- **buy-and-hold:** the same starting cash (converted to CAD at the first day's rate) spread
  evenly across the replay's stock list (the same list the strategy could buy from) at the
  first replayed day's close, never traded, valued daily on the stored `close` (split-adjusted,
  not dividend-adjusted) and that day's USD/CAD rate; no commissions or FX fee. Stocks without
  a price on the first day are left out of it. Shown as its own return, largest drop and value
  line. *(Claude's call.)* **Neither side counts dividends:** paper accounts value holdings at
  the raw close and book no dividends, so valuing buy-and-hold on adjusted closes would give it
  a head start of about 1–2% a year. The replay note says dividends are left out of both.
- a value-over-time chart of the replay against buy-and-hold;
- per trade drill-down (as day replays' per-day trades; for investment replays a trade list
  by month or date is fine).

Compare (investment tab) gains replay rows, labelled "Replay (estimate)", kept apart from live
accounts as day compare keeps day replays apart. The note on every replay says it is an
estimate and, for the broader list, that it is today's index members (section 4).

### 3.6 Stop, failure, restart
As day replays: Stop ends it at the next check (between price batches and between days),
status STOPPED, keeping prices and the days replayed; a failure marks it FAILED with the
error, keeping the days done; a restart marks a running replay FAILED ("interrupted by a
restart").

## 4. Choosing the stocks (both kinds of replay)

When starting a replay the owner picks one of two stock lists:

- **The strategy's stocks** — its watchlists, or every stock on any watchlist if it has none
  (the same rule as `scanned_symbol_ids`).
- **A broader list** — the strategy's stocks plus the S&P 500 + TSX 60 starter list
  (`day/starter_list.py`), within the strategy's markets for day strategies.

Behaviour per kind:
- **Investment replay:** the strategy can buy any stock on the chosen list. With the broader
  list, the buy-and-hold line is roughly an equal-weight index, a fair yardstick.
- **Day replay, strategy using the morning scan:** the list is the pool the stocks in play are
  ranked from. "The strategy's stocks" ranks only those; "broader" also ranks the starter list
  and every stock the live scan ever returned (today's behaviour).
- **Day replay, strategy not using the scan:** the list is the stocks it watches. "Broader"
  means watching ~560 stocks minute by minute, which needs many 1-minute prices; allowed, with
  a plain warning in the panel that it takes much longer.

Default: "the strategy's stocks", except a day strategy using the morning scan, whose default is
the broader list (what its live scan draws on). *(Claude's call.)*

Honesty: the starter list is **today's** index members, so even the broader list favours
stocks that survived; the panel says so for replays longer than a few months.

## 5. Claude (MCP)

The MCP replay tools extend to investment replays: list and read them, and start one with the
two-step approval (`two_step`, preview then confirm), including the stock list option. No tool
stops or deletes replays (as today). *(Claude's call; the owner allowed Claude to read, create
and replay strategies with approval.)*

## 6. Constraints

- Everything in CLAUDE.md applies: money as `Decimal`, fractional shares to 4 places, engine
  functions flush and callers commit, migrations via Alembic (next is 0013), IBKR read-only,
  IBKR client ids (the replay uses +5), MCP off by default.
- REPLAY accounts stay hidden everywhere live data is shown or computed, and the daily run
  (`run_day`, `generate_signals`, the scorecard, Compare's live rows, Home, plan attention)
  must ignore their positions and orders. Check every query that today reads all positions or
  orders without an account filter (e.g. `generate_signals` reads every open position;
  `_day_symbols` adds every open position's and pending order's stock to the daily fetch).
  Stocks created for the starter list are not put on any watchlist.
- A replay must not take `RUN_LOCK` for its whole run. If it writes shared market data (bars,
  FX) it must not race the daily run's writes of the same rows.
- UI follows the existing replay panel: fixed-height status area, actions in the drawer's
  action bar, plain sentence-case copy.

## 7. Left to the builder

- Whether investment replays share the `day_replays` table (with a kind and the stock-list
  choice) or get their own; the API shape (extend `/api/day/replays` or add
  `/api/replays`); how replay signals are held (section 3.4); where replay-only daily bars
  live (section 3.3).
- Batch sizes, progress weights between steps, the chart component (reuse Compare's).
- How the trade drill-down groups an investment replay's trades.
