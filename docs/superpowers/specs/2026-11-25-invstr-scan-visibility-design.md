# invstr: morning scan visibility — design

Status: 2026-11-25; mockup approved ("yes, go ahead with the plan")
(`.superpowers/brainstorm/4360-1795622041/content/morning-scan.html`, local, git-ignored).

## 1. Intent
Owner: "there is no information about daily screened stocks, I don't know if it was run unless
new signals are generated". The morning scan's picks and its SCAN/DATA events are visible only on
the Day trading page; investing accounts with the scan on show nothing.

## 2. Goals
- Home (INVESTING account) — a "Morning scan" strip at the top of the Signals column, states:
  - CLOSED: "No scan today · markets closed" (none of the account's markets open).
  - WAITING: "Runs after the open, about 9:50 · <markets>, <N> picks each".
  - RAN: "Morning scan · <h:mm> · <count> picks (US n, Canada n) from <source> · <k> gave buy
    signals today" + ticker chips (green = buy signal today; outlined = held by this account;
    first 8 then "+N more") + "See all picks".
  - FAILED: "Morning scan didn't run today" + reason + "This account buys from its watchlists
    only today." + "Try again" (until the close).
  - NOT_RUN: same as FAILED with reason "It hadn't run by 10:30 (the app may have been off)".
  - OFF: "Morning scan is off · This account buys only from its watchlists." + "Settings"
    (opens Home's settings drawer).
  - Partial (one market ran, one failed): RAN with a warning line for the failed market.
- "See all picks": a Drawer "Today's picks · <d Mon>" (or the chosen date), "scanned <h:mm> from
  <source> · ranked by relative volume", one table per market: #, stock, gap at open, relative
  volume, Today = "Buy signal · <strategy names>" | "Holding" | "No signal" | "Checked at the
  close" (before that day's daily run).
- Notification (existing notifications flyout): "Morning scan didn't run today" (warn), detail as
  FAILED/NOT_RUN, action "Try again" while the market is open. Key `scan:<date>:<markets>`.
- Activity page: "Morning scans" list for the account, newest first (last 30 market days): date,
  "<n> picks · <source> · <k> buy signals" or "Didn't run · <reason>"; "See picks" opens the
  same drawer for that date.

## 3. Rules (Claude's calls)
- An account's picks for a day = `scan_symbols(acc, day)` (its markets, top N per market).
- RAN time = the day's SCAN event time; source(s) from the DayScan rows.
- FAILED = the day's DATA event written by `run_scan` for an unavailable market (shared text
  constant, writer and reader); NOT_RUN = a needed market with no rows and no event after 10:30
  Toronto on a market day.
- "Buy signal" = a live BUY signal on that day's run date for that stock from a strategy
  assigned to the account.
- "Try again" = POST that runs `run_scan` for the account's needed markets without rows today,
  in a background thread under `DAY_LOCK` with the app's intraday sources (409 if busy, 422
  outside market hours).

## 4. Non-goals
Changing the scan itself (timing, ranking, sources). DAY accounts' Day trading page (unchanged).

## 5. Constraints
CLAUDE.md applies; no migration; copy in sentence case; reuse Drawer, notifications, LineChart
not needed.
