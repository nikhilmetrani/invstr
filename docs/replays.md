# Replays

A replay runs a strategy over past prices to show what it would have done. It never touches your
real paper accounts, holdings, signals or Home; it runs in its own hidden account. Results are
estimates, not what live trading would have done. One replay runs at a time, across day and
investing strategies.

## Investment replays

Open **Replays** and choose **+ New replay**, or choose **Replay** on an investing strategy's card
on **Strategies**, which opens the same form with that strategy picked. The strategy list has both
kinds, archived ones last. **Run again** on a finished replay opens the form filled in from it. The
Replays page also lists every run, opens one, and compares up to six of one kind.

- **Months.** 1 to 36, default 6.
- **Starting cash.** C$25,000 and US$25,000 by default. "Copy settings from" is optional; it copies
  risk %, concentration %, stop %, commission and the FX fee from one of your investing accounts.
- **Stocks to replay.** Three cards you can tick in any combination. **Watchlists**: the stocks on the
  lists you tick (or all), fixed for the whole replay. **Morning scan**: markets and picks a day per market;
  each replayed day adds that day's top movers, rebuilt from past prices (investing: tradable from the
  next open). **Broader list**: the S&P 500 + TSX 60 plus your watchlists. The form starts from the
  "Copy settings from" account's choice, else all watchlists (investing, scan off) or all watchlists with
  the scan on (day). The scan and the broader list fetch many prices, so the replay takes longer; a
  summary line shows how many stocks it can buy. Nothing ticked is refused, and so is a day replay
  whose only stocks would be the scan in markets its strategy doesn't trade (the summary counts scan
  picks only in the markets the strategy trades). Day replays from before watchlists moved to
  accounts show no watchlists: their strategy's lists are gone, and a scanning one ran on the scan.
- **Prices.** The replay first fetches any daily prices it lacks, then replays day by day from the
  stored prices. **Stop** keeps what was fetched and the days already replayed.

The result shows the return and largest drop, the same figures for buy and hold, a chart with a
"Replay" and a "Buy and hold" line, and a table by month whose trades you can open.

## Short strategies

Both kinds of replay run short strategies. Shorts lock margin, pay the borrow fee and are covered by a
margin call when a loss uses up the extra margin, as in a live account. The replay copies the short
settings (margin %, borrow fee, stop %, cap) from its "settings from" account; without one, shorting is
on with the defaults whenever the chosen strategy shorts. Buy and hold stays long. Trades read
Entry and Exit with a Short tag, and a position's result includes its borrow fees. The morning scan of a
replay also ranks the day's biggest decliners for short strategies.

## Watching a replay run

While a replay runs, its page shows the graph over the whole period: it grows as days are
replayed, and the part still to come is shaded "Still to replay". Above it are the return so far,
the largest drop so far and the number of trades. Investment replays mark each buy and sell on
the graph; day replays draw a bar of trades per day. The latest trades are listed under the graph.
Buy and hold and the currency switch appear when the replay finishes. In the list, a running
replay's small line grows too, with its return so far.

## Layout of an open replay

The headline and graph come first, then **Trades** straight under the graph. **Measures**, **Settings**
and **Rules** sit in a panel on the right; fold it with the › button to a thin rail (‹ opens it
again). The choice is remembered in this browser. On a phone the panel is a collapsed section
"Measures and settings" after Trades.

The **Trades** switch next to the graph's "% return / C$ value" switch (off by default, remembered in this
browser) draws a triangle for each buy, sell, short and cover on investment replays (on the CAD or USD side, only that
currency's trades), or a bar of trades per day on day replays (Combined only).

## Returns by currency

The switch **Combined C$ · CAD · USD** at the top right of the run heading picks what the headline
and graph show. Combined is everything in C$ (the replay's return and end value). CAD is the CAD
cash and Canadian stocks in C$; USD is the USD cash and US stocks in US$, with no exchange-rate
effect. A side the replay never used is greyed out.

Money moved between the sides (a currency conversion, both legs) is not a gain. A side's % is its
gain over its start value plus the money moved in, so the headline says so when money came in, for
example "+8.1% of US$42,269 put in · US$25,000 + US$17,269 converted in → US$45,711", and names
money that left, for example "· $17,269 moved to USD". A side's graph uses that simple running
basis, not the time-weighted return of the Combined line. Buy and hold by side is its CAD stocks in
C$ and its USD stocks in US$, each from its own first-day value.

These figures are worked out once when a replay finishes and kept with it. Replays finished before
that are filled in once in the background when the app starts.

## Trades

Under the graph, **Trades** lists every position the replay opened, in three tabs:

- **Summary:** closed trades, winners, losers, average hold, ended by stop and still open, the
  result by stock (click a stock to open it in the table), and the best and worst trades.
- **Table:** one row per position, grouped by month (by day for day replays), with a bar for the
  result. Filter with All, Winners, Losers or Still open, or pick one stock; the filter is shared
  with the other tabs.
- **Timeline:** one lane per stock (best result first; 20 lanes, then "Show all N"), one bar per
  position from bought to sold. Green is a gain, red a loss, and a stronger colour is a bigger
  move; a hatched bar is still open and runs to the last day replayed. Hover, tap or focus a bar for
  the dates, prices and result.

Results are in CAD. A closed position's result is the profit the sells realized, after commission;
a still-open position is marked at the last price and its cost and result leave commission out.

## Buy and hold

Buy and hold is the yardstick: the same starting cash, split equally in CAD across the replay's
stocks at the first day's close, with no fees, valued on the stored close. If the strategy does not
beat it, simply holding those stocks would have done as well or better.

## What is left out

- **Dividends** are left out of both the replay and buy and hold.
- **Survivorship.** The broader list (and the scan, which ranks the same pool) is today's index members, so over more than a few months it
  still favours stocks that survived and did well enough to stay in the index. Treat a broader
  replay of a long period as optimistic.
- No news, and no price a stock did not have (a stock with no bar on a day is skipped that day).
- **Splits in the scan.** The morning scan's ranking (gap at the open and volume, in both kinds of
  replay) uses unadjusted daily open and close prices, so a stock that split overnight can look
  like a big gap and be picked by mistake. A false pick only adds a stock to the day's list; the
  strategy's rules still decide whether to buy it.

For day trading replays (1-minute prices, the morning scan) see [day-trading.md](day-trading.md).
