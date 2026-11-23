# invstr: Day trading

Date: 2026-11-23
Status: Agreed in conversation; written up for review.
Second of three projects the owner raised (Claude Desktop connection is done; options come after this).

## 1. Intent

The owner wants to try day trading with strategies, in paper accounts: strategies that watch prices
during the day, buy the moment their rules trigger, and protect every buy with a stop loss and a
take profit, so a position can open and close the same day. They want to find out, honestly and
side by side, whether any day-trading strategy makes money after costs, before ever risking real
money.

Today invstr sees one price bar per stock per day and trades once, after the close. Day trading
needs intraday prices, a loop that runs while the market is open, and its own kind of strategy,
account and page. Investment strategies and accounts keep working exactly as they do now.

The owner judges Claude and strategies by results ("consistent losses in paper accounts"), and
research says most retail day traders lose money net of costs, so the results must be honest:
costs included, replays clearly marked as estimates, limits enforced.

## 2. Goals / non-goals / anti-goals

Goals
- Separate **day-trading strategies** and **day-trading accounts**, next to the current investment
  ones (owner: "separate strategies for day trading, and separate for investments").
- Strategies trigger **any time during the day** when their rules are met (owner).
- Every buy is a **bracket**: stop loss and take profit; whichever is hit first sells (owner).
- Each morning an **IBKR scanner** picks the "stocks in play" the strategies watch (owner).
- **US and TSX** stocks (owner).
- Per-account **limits** (section 3.5), including the owner's max daily loss and max trades per day.
- A **live page** for today's trades and open positions (owner; layout agreed, section 3.7).
- **Replay** a strategy over recent days first, then run it live (owner: "both").
- **Claude** can read everything about day trading and create, edit and replay day-trading
  strategies, each with the owner's approval (owner).

Non-goals
- Real orders. **The app never places real orders**; IBKR stays read-only.
- Claude placing day trades ("no day trades for now, maybe later").
- Options (the next project).
- Short selling for now (the owner may explore it later, so positions, brackets and limits should
  not assume a buy is the only way in, where that costs little).
- Pre-market and after-hours trading; level 2 / order book data.

Anti-goals
- **A replay passing for real results.** Replays are estimates and are always labelled and kept
  apart from live results.
- **Flattering paper results.** Commission, slippage and FX costs always apply.
- **Limits that silently don't hold**, or trades refused without saying why.
- Day trading slowing down or breaking the daily run, the investment accounts, imports or the
  Claude connection.

## 3. Decisions

### 3.1 Two kinds of strategy and account (owner; mechanism Claude's call)
- A strategy is either `INVESTING` (today's, unchanged) or `DAY`. Existing strategies are INVESTING.
- An account is either `INVESTING` (today's, unchanged) or `DAY`. A DAY account runs only DAY
  strategies; an INVESTING account only INVESTING strategies. Existing accounts are INVESTING.
- DAY accounts take no part in the daily run's signals, fills or automatic trading, but still get a
  daily snapshot so Compare and value history work.
- The Strategies page shows both kinds (tabs or a filter); the builder adapts to the kind.

### 3.2 Intraday prices (owner: IBKR, 15-minute delay is fine)
- 1-minute bars from IBKR. Until the owner adds a market data package, IBKR serves them 15 minutes
  delayed; invstr works the same either way and shows "prices as of HH:MM (15 min delayed)" when
  they are delayed.
- Strategies may evaluate on 1-minute or 5-minute bars (5-minute bars built from 1-minute ones).
- 1-minute bars fetched are stored and kept (replays and the live page reuse them); the builder
  decides retention.
- **Yahoo stand-in (owner).** IBKR usually needs a market data subscription for 1-minute history,
  even delayed. Until IBKR can serve intraday bars (no package yet, or `ibkr` not in `DATA_SOURCES`
  as in local dev), invstr uses Yahoo's free intraday prices instead, for the live loop and replays.
  Yahoo is delayed and less dependable and keeps only about 7 days of 1-minute and 60 days of
  5-minute bars, so on Yahoo a 1-minute strategy replays at most the last ~7 trading days (Claude's
  call). Every stored bar records its source, and the live page and replay results say when prices
  came from Yahoo. Once IBKR works it is used first, as for daily bars.
- The first build step is a check against the owner's gateway: can it serve 1-minute bars and run the
  scanner without a package, and how many stocks can be watched at once.
- Both markets open 9:30–16:00 Toronto time, but holidays differ (e.g. Canada Day vs Independence
  Day) and US half days close at 13:00; each stock follows its own market's calendar.
- If the gateway drops during the day, new buys pause and the log says so; when data returns, missed
  bars are fetched and stops/targets are settled on them in order.

### 3.3 The morning scan (owner: IBKR scanner)
- Shortly after the open (as soon as the opening range the strategies need is available, given the
  delay), invstr runs IBKR market scanners on US and Canadian stocks for gappers and unusually high
  volume, with floors on price and average volume to skip penny and thinly traded stocks.
- Each DAY strategy takes the top N (default 20) from the scan for its markets, ranked by relative
  volume in the opening range (the Zarattini/Barbon/Aziz "stocks in play" idea), and/or uses the
  owner's watchlists instead of or as well as the scan.
- Every day's scan result is saved (stock, rank, gap %, relative volume, why picked), visible on the
  live page ("see all and why"), to Compare and to Claude.
- To check early in the build, against the owner's gateway: does the scanner work on a read-only
  connection without a data package, and how many stocks can be streamed at once (usually ~100)?
  If the scanner fails, the fallback until the data package arrives is the strategy's watchlists plus,
  for US stocks, Yahoo's day-gainers and most-active lists where available (Claude's call).

### 3.4 Day-trading strategies (owner chose ORB + VWAP and asked for proposals; Claude proposed the rest)
A DAY strategy has:
- **Stocks:** scan (markets US / TSX / both, top N, filters) and/or watchlists.
- **Bars:** 1-minute or 5-minute.
- **Entry window:** times buys are allowed (e.g. 9:35–15:30).
- **Buy when all** conditions hold (same condition builder as today, new building blocks below).
- **Stop:** % below entry, or a level (opening range low, VWAP, day's low) with an optional buffer.
- **Target:** % above entry, a multiple of the risk (e.g. 2× the distance to the stop), a level, or
  none.
- **Sell when any** (optional extra exits, e.g. close below VWAP).
- At most one buy per stock per strategy per day (Claude's call; avoids churning one stock).

New building blocks (intraday indicators): opening range high/low over N minutes, VWAP, relative
volume (vs the same time of day on the last N days), gap % from the previous close, time of day,
day's high/low so far, and RSI / SMA / EMA on intraday bars. The condition language grows just
enough that every library strategy below can be built in the normal builder, so the owner and
Claude can duplicate and edit them (Claude's call): a value can be scaled or offset ("VWAP − 1%",
"2 × average volume"), read N bars ago, and tested for "lower low" / "rising" over N bars.

Library (added once, like the investment library):
1. **ORB + VWAP** (owner's pick): break above the 5-minute opening range high while above VWAP; stop
   at the range low; target 2× risk.
2. **VWAP pullback:** above VWAP and trending up, dips back to VWAP without a lower low, bounces on
   rising volume; stop just under VWAP.
3. **Gap and go:** opens several % above the previous close on high relative volume; buy the break
   of the first 5-minute high, only in the first 30 minutes.
4. **VWAP reclaim:** below VWAP in the morning, crosses back above on a volume surge; stop under the
   morning low.
5. **Stretched below VWAP (snap-back):** far below VWAP and very oversold on a short RSI; target VWAP;
   tight stop. The one mean-reversion strategy, for contrast.
Exact numbers (thresholds, periods) are the builder's, kept close to the descriptions above.

### 3.5 Day-trading accounts and limits (owner chose the first two and "sell at close" as a setting; Claude proposed the rest)
Per DAY account:
1. **Max daily loss** (CAD amount or % of the account). Reached (realized + open loss): no new buys
   that day; option "also sell everything".
2. **Max trades per day** (counts buys). Reached: no new buys that day.
3. **Risk per trade %**: shares sized so a stop hit costs that % of the account.
4. **Max open positions** at once.
5. **Max size per position** as % of the account.
6. **No new buys after** a time (default 15:30).
7. **Cash only, no margin.**
8. **Slippage %** added to every fill (default 0.05%), on top of the account's commission.
9. **Sell everything at the close** (default on). On: positions still open are sold at the closing
   price (each market's own close). Off: they are held overnight, keep their stop and target, and
   stay watched the next day even if not in that day's scan. A change applies from the next close.

Every buy a limit prevents is noted in the day's log ("Skipped COIN: 5 open would be exceeded").
Cash is per currency as today (USD sales stay USD), so a day account holding USD cash pays no FX
fee per USD trade; starting a day account asks for cash in each currency it will trade.

### 3.5a Manual bracket buys (owner: "yes manual brackets")
- On a DAY account the owner can place a bracket buy from the live page: stock, shares (or sized from
  the account's risk per trade), market or limit, stop and target (price, %, multiple of risk, or a
  level such as the opening range low). It fills on the next 1-minute bar and then behaves like a
  strategy's position (stop, target, sell at close).
- Manual buys obey the same account limits (a refused one says which limit), and are marked manual so
  Compare and the scorecard can tell them from strategy trades.
- Each open position has "Sell now" (fills on the next bar). A pending manual buy can be cancelled.
- DAY accounts take no imports and no holding plans (Claude's call); Claude has no tool for day
  trades.

### 3.6 How the live loop trades (Claude's calls)
- As each 1-minute bar arrives, for each DAY account with auto trading on: settle exits first
  (stop, target, extra sell rules, close), then evaluate buys strongest first, applying limits.
- A buy signal on a bar's close fills at the next bar's open plus slippage. A stop or target touched
  within a bar fills at that level (or the open, if the bar opened beyond it). If one bar touches
  both stop and target, assume the stop (conservative).
- Trades and orders on DAY accounts carry the time (to the minute), not just the date.
- The loop runs only while a market is open, starts and stops by itself on the right days, and must
  not hold the daily run's lock all day (imports, watchlist backfills and Claude's changes must keep
  working during market hours). The builder decides how the two coexist.

### 3.7 The live page (owner chose the layout)
Layout A with a collapsible log on the right (mockup in `.superpowers/brainstorm/`, `live-page-v2.html`):
- Account picker and "prices as of HH:MM (15 min delayed) · updates every minute".
- A strip: today's P&L, each limit's use (daily loss, trades, open positions) with small meters, cash,
  and the sell-at-close setting.
- Open positions: stock, strategy, shares, entry, now, a bar showing where the price sits between
  stop and target, P&L.
- Today's trades: time, stock, buy, sell, why it closed (target / stop / rule / close), P&L.
- Watching today: the scan list, with "see all and why".
- Log panel on the right, collapsible (remembered per browser): plain-words lines for every buy,
  sell, skip, limit, scan and data problem. On a phone the log becomes a section below.
- Updates itself every minute while the market is open.

### 3.8 Replay, then live (owner: "both")
- "Replay recent days" on a DAY strategy runs it over the last 20 trading days (choose up to ~60)
  with the live rules: entries, exits, account limits (from a chosen DAY account's settings or
  defaults), slippage, commission, sell at close.
- Stocks in play for past days are rebuilt in two passes: daily bars find each day's gappers and
  heavy-volume stocks, then 1-minute bars are fetched only for those (about 20 a day) and ranked by
  opening-range relative volume. This keeps IBKR history requests within its pacing limits.
- Where a replay looks for stocks: the strategy's watchlists, every stock the live scanner has ever
  returned, and a starter list (Claude's call: S&P 500 + TSX 60, shipped with the app). A replay is
  an estimate and says so.
- Results: return, largest drop, win rate, trades per day, average win/loss, plus a day-by-day list
  that opens to each trade. Marked **replay**, kept apart from live results in Compare.
- One replay runs at a time, in the background, with progress and an estimated time left. The owner
  accepts that a first replay can take an hour or more on IBKR (pacing); later ones over the same
  days are quick from stored bars. Replays may run during market hours but give way to the live loop
  for IBKR requests (Claude's call).
- "Run it live" starts a DAY test account for the strategy, like "Test this strategy" today.
- Compare gets a day-trading section for live DAY accounts (the existing metrics plus trades per day).

### 3.9 Claude (owner: read, create and replay with approval; no day trades)
- Read tools: DAY accounts, today's live state (positions, trades, limits, log), saved scans, replay
  results, intraday bars and indicators.
- Write tools (two-step preview/confirm, attributed like today): create, edit, duplicate, pause and
  archive DAY strategies; start a replay; start a DAY test account ("run it live", Claude's call,
  matching the existing `start_strategy_test`).
- No tool places or cancels day trades.

## 4. Constraints

Everything in `CLAUDE.md` holds: Decimal money and shares, engine functions flush and callers commit,
every ledger query filters by `account_id`, migrations through Alembic, IBKR read-only, never place
real orders. The NAS container has a 512 MB memory limit; IBKR client ids are allocated consecutively
from `IB_CLIENT_ID` (new uses take the next ids and the docs are updated). The NAS image must still
build.

## 5. Left to the builder

Table and column names; how the stand-in Yahoo source is chosen per request; how intraday bars are stored and for how long; scanner codes and exact
filter values; exact library thresholds; how the live loop is scheduled and how it shares IBKR
connections and locks with the daily run; the live page's refresh mechanism; replay storage; test
account defaults (cash, limits); how 5-minute bars are built; Claude tool names and shapes.
