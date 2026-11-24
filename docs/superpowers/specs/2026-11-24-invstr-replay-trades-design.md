# invstr: replay trades view — design

Status: drafted 2026-11-24 from a conversation with the owner (mockups
`.superpowers/brainstorm/69237-1795537097/content/trades-options.html` and `trades-combined.html`,
git-ignored, local). Builds on the Replays page (`2026-11-24-invstr-replays-page-design.md`).

## 1. Intent
Under an open replay, trades are shown today as a "By month" (or "By day") table whose rows
expand into plain text lines ("Tue 26 May Bought CM 18.5074 at $160.21 CAD · SIGNAL"). The owner:
"text list look bad, i want a better visual experience". They chose to combine three views
(summary, trades table, timeline) and asked that the summary be a tab too.

## 2. Goals, non-goals, anti-goals
Goals
- Replace the month/day drill-down in the single-replay view with a **Trades** section of three
  tabs: **Summary · Table · Timeline**, for both investment and day replays.
- Trades shown as **positions**: each buy paired with its sell(s), so a row is a whole trade.

Non-goals
- The compare view (several runs) keeps no trades section (unchanged).
- Live accounts' Activity page is unchanged.
- No new measures in the existing Measures table.

Anti-goals
- A dense, different-looking table: use the app's type sizes, tokens and table style (as the
  Replays page).
- Numbers that don't add up: the Summary and month totals must agree with the trades listed.

## 3. Data: positions of a replay
New endpoint `GET /api/replays/{id}/positions` (both kinds), one row per position of the
replay's account, built by grouping the replay's trades by `position_id`:
- stock (ticker, currency, symbol id), bought date/time (first BUY), sold date/time (last SELL,
  null while open), days held (calendar days, sold or last replayed day minus bought; day
  replays also give minutes held), shares bought, average buy price, average sell price
  (null if open), result in CAD and % (closed: sum of `realized_pnl` of its sells; open: valued at
  the last replayed day's close, marked `open: true`), exit reason (`SIGNAL`, `STOP`, `TARGET`,
  `CLOSE`… as stored on the sell; `OPEN` when open), and the month (`YYYY-MM`) or day it was bought.
- A position with several sells (partial exits) is one row; its result is the sum; its exit
  reason is the last sell's. A position with several buys (adds) is one row too: "bought" is the
  first buy's date, shares are the total bought, the buy price is the share-weighted average, and
  it belongs to the first buy's month/day. A stock sold and bought again is a new position (the
  engines open a new `Position`), so a new row. *(Claude's call.)*
- Exit reasons are the stored ones (today: `SIGNAL`, `STOP`, `RULE`, `LIMIT`, `MANUAL`), shown in
  sentence case; `STOP` gets the red pill and counts as "ended by stop". No mapping from position
  fields. *(Claude's call.)*
- CAD: `realized_pnl` is in the trade's currency, so CAD = `realized_pnl × fx_rate` of that sell
  (as `day/limits.py` does). Open positions: shares × the stock's last close on or before the
  replay's last day (investment: `bars`; day: the last 1-minute bar stored for it, else
  `day_daily_bars`), less cost, in CAD at the last USD/CAD rate on or before that day.
  *(Claude's call.)*
- Money as decimal strings, as elsewhere. The existing `/days/{date}` and `/months/{month}`
  endpoints stay (Claude/MCP use them).
- Result % = result CAD ÷ cost CAD of the shares bought (CAD at the buy's `fx_rate`).
  *(Claude's call.)*

## 4. The Trades section (single-replay view)
Heading "Trades", then underline tabs **Summary · Table · Timeline**; Summary opens first.
*(Claude's call.)*

### 4.1 Summary
- Figures in the serif `.big` style: closed trades, winners, losers, average hold (days, or
  minutes for day replays), ended by stop, still open.
- **Result by stock**: a horizontal bar per stock, green right of the zero line for a gain, red
  left for a loss, its C$ total at the bar end; top 5 and bottom 5 by result with "Show all N".
  Clicking a stock opens the Table tab with the stock picker set to it and the segment reset to
  All; the stock filter then applies to Timeline too. *(Claude's call.)*
- **Best trades** and **Worst trades**: three each (stock, bought → sold dates, result, a "Stop"
  pill when stopped).

### 4.2 Table
- Filters (apply to Table and Timeline): a segmented control **All N · Winners N · Losers N ·
  Still open N** and a stock picker ("Stock: any").
- Columns: Stock (with "USD" tag for USD stocks), Bought, Sold ("still open"), Held, Shares,
  Buy, Sell, Result (C$ and %), a small result bar (green/red from a centre line, scaled to the
  largest absolute result in the replay, faint for open positions), Exit (pill: Signal, Stop
  in red, Open, or the stored reason in sentence case).
- Grouped by the month (investment) or day (day replays) a position was bought, with a heading
  row showing the period, its number of positions and the **sum of those rows' results**, so the
  heading always adds up to the rows below it (today's "change in account value per month" is a
  different figure and is not reused here). Chronological. *(Claude's call.)*
- Click a column heading to sort; when sorted by anything but date the group rows are hidden.

### 4.3 Timeline
- One lane per stock, a bar per position from bought to sold (to the last day if open, hatched),
  green for gains and red for losses, stronger colour for a larger %; date axis as `LineChart`'s
  (12px `--mute` labels, text never stretches); hover/touch/keyboard shows a readout card
  (stock, dates, days, buy → sell, result and exit). Lanes sorted by total result, top 20 with
  "Show all N". Same filters as the Table.
- Day replays: x-axis is the replayed days, each bar from entry to exit time.

### 4.4 Empty and loading
No trades: "No trades in this replay." A running replay shows the progress block instead of
trades (as now).

## 5. Constraints
- CLAUDE.md applies (Decimal money; REPLAY data stays out of live views).
- Frontend: existing tokens/classes, no chart library; Vitest tests for each tab, the filters,
  the stock-click filter and the empty state; backend tests for pairing (open, closed, partial
  sells, USD, day replay).
- Update `docs/replays.md` (and CLAUDE.md's Replays line if the endpoint is worth naming).

## 6. Left to the builder
Component split; how the timeline is drawn (SVG like `LineChart`); exact bar scaling; whether the
endpoint is paged (a 36-month replay may have several hundred positions — fine unpaged).
