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
- **Stocks.** "The strategy's stocks" (its watchlists, or every watchlist) or "A broader list
  (S&P 500 + TSX 60)".
- **Prices.** The replay first fetches any daily prices it lacks, then replays day by day from the
  stored prices. **Stop** keeps what was fetched and the days already replayed.

The result shows the return and largest drop, the same figures for buy and hold, a chart with a
"Replay" and a "Buy and hold" line, and a table by month whose trades you can open.

## Buy and hold

Buy and hold is the yardstick: the same starting cash, split equally in CAD across the replay's
stocks at the first day's close, with no fees, valued on the stored close. If the strategy does not
beat it, simply holding those stocks would have done as well or better.

## What is left out

- **Dividends** are left out of both the replay and buy and hold.
- **Survivorship.** The broader list is today's index members, so over more than a few months it
  still favours stocks that survived and did well enough to stay in the index. Treat a broader
  replay of a long period as optimistic.
- No news, and no price a stock did not have (a stock with no bar on a day is skipped that day).

For day trading replays (1-minute prices, the morning scan) see [day-trading.md](day-trading.md).
