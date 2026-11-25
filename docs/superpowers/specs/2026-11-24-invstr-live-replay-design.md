# invstr: live replay graph — design

Status: drafted 2026-11-24; mockup approved ("yes, go ahead with the plan")
(`.superpowers/brainstorm/84458-1795564432/content/live-replay.html`, local, git-ignored).

## 1. Intent
The owner asked: "during replay, can the progress be displayed in form of live graph?" Today a
running replay shows only a progress bar and a message; the graph appears when it finishes.
Replays commit one snapshot per replayed day, and the detail endpoint is polled every 2 s while
busy, so the line can grow as the replay runs.

## 2. Goals, non-goals, anti-goals
Goals (both INVESTING and DAY replays)
- Replay page while running: the graph's x axis spans the whole replay period (`start`..`end`)
  from the first moment; the value line grows day by day; a dot marks the last replayed day;
  the area after it is shaded with the label "Still to replay".
- Above the graph: "Replaying · 3 Sep" (pulsing dot) with the value so far, "Return so far"
  ($ and %), "Largest drop so far", "Trades" (fills so far); a thin progress bar; steps
  "✓ Prices fetched" / "Replaying day 74 of 126" / time left (existing `timing`).
- Investing: small up (buy) / down (sell) markers on the line at fill dates. Day: the day's
  trade count as small bars along the bottom.
- "Latest trades": the last 3 fills (date, Buy/Sell, ticker, shares at price; sells add the
  trade's result %).
- Getting prices phase: the empty frame with "The graph starts when the first day is
  replayed" and the step "Getting prices · 340 of 580 stocks" (the existing step count).
- Replays list: a running replay in the replaying phase shows a pulsing dot, "day N of M", its
  spark growing with the rest shaded, and the return so far; the prices phase keeps today's
  progress bar row.
- Finished (DONE/STOPPED with results): the existing result view, unchanged.

Non-goals
- Buy-and-hold during the run (it's computed at the finish). Currency-side switch during the
  run (sides are computed at the finish). Faster polling or streaming (2 s polling stays).

Anti-goals
- Slowing the replay: reads while running must stay light (no per-poll recomputation of
  buy-and-hold or sides, as today).

## 3. Data (Claude's calls)
- `phase`: "PRICES" | "REPLAYING" | null, from the current step (the replay code's step text
  constants), on list rows and details.
- `trade_count`: number of fills so far (both kinds), list rows and details.
- Details only (`full`): `recent_trades` (last 3 fills, newest first: date, side, ticker,
  shares, price, currency, result_pct for sells or null) and, for INVESTING, `trade_marks`
  (every fill: date, side). Day replays use the existing `days[].trades` for the bars.
- Hover on the drawn part works as on the finished graph.

## 4. Constraints
CLAUDE.md applies; `LineChart` draws every graph (add options, don't fork it); copy in sentence
case; reduced motion: no pulse animation.
