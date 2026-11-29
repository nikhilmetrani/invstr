# How day-trading paper results are computed

Day trading in invstr is paper trading on 1-minute prices. The live loop and replays use the same
engine, so a replay of a strategy behaves like the live account would have. The results are
estimates: real fills depend on the order book, which minute bars do not show.

Where to look: a day account's live page is its Home. Pick the account in the switcher (Day trading group)
or open it from All accounts. Old `/day` and `/day/<id>` links redirect to the account's Home.

- **Fills.** An order placed during minute N fills at the open of the next minute's bar, plus
  slippage (the account's slippage %, 0.05% by default) against you: higher for buys, lower for
  sells. A limit order fills only if the bar trades through its price.
- **Stop and target in the same bar.** If one bar reaches both the stop and the target, the stop
  wins: the position is sold at the stop. Bars do not say which came first, so invstr takes the
  worse case.
- **The bar a buy fills.** The target is not credited on the bar the buy fills in, while the stop
  is. A bar that opens and spikes through the target could have done so before your fill; one
  that drops through the stop could have come after it.
- **Flatten at close.** With it on (the `sell_at_close` setting), open positions are sold, and shorts covered, on the last bar before the
  close (Toronto 16:00), and unfilled orders are cancelled.
- **Shorts.** With shorting on for the account (Account settings > Shorting), a bracket can be a Short.
  Its stop sits above the entry and its target below; a bar that reaches both counts as the stop, and
  slippage works against you (a short fills lower, a cover higher). The stop hits when the high reaches
  it, at the open if the bar gaps over it. A short's margin (proceeds plus the account's margin %) is
  locked, and if its loss uses up the extra margin it is covered at the next minute's open (a margin
  call). A short still open at the session close pays the borrow fee for the nights until the next
  session; one flattened at the close pays nothing. "No new buys after" also blocks new shorts, and
  "Sell now" reads "Cover now" on a short.
- **Short cap during the day.** The cap on shorts (% of the account's value) is checked against the
  account valued at daily closes, so during the session it is approximate.
- **Margin call at the close.** A margin call raised on the last bar before the close is cancelled
  with the close's other orders. With flatten at close on the short is covered there anyway; with it
  off the short stays open and is called again on the next session's first bar.
- **Short scan.** The morning scan also stores each market's biggest decliners ("Falling"). Strategies
  that short see the decliners and the volume picks; strategies that buy see the gainers and the volume
  picks, as before.
- **Limits.** The daily loss limit, trades per day, open positions, position size and "no buys
  after" are checked on every order, live and in replays.
- **Replays are estimates.** They use the stored 1-minute prices (Yahoo keeps about 7 days; IBKR
  more, with market data subscriptions), the morning scan as it can be rebuilt from daily prices
  and the starter list, and no news. A replay starts with C$25,000 and US$25,000.
- **Starting a replay.** Open **Replays** and choose **+ New replay**, or choose **Replay recent days**
  on a day strategy on **Strategies**. Pick the strategy and the number of trading days (1 to 60).
- **How a replay runs.** First it gets every price it needs and stores it: daily prices to rank
  the stocks in play (Yahoo in batches, IBKR for any Yahoo lacks), then 1-minute prices, several
  stocks and up to a week per request. Then it replays from the stored prices only. The replay
  page shows the step, a count and the time left; a second replay over the same days skips straight
  to replaying. **Stop** ends a running replay; the prices fetched and the days already replayed
  are kept. Which stocks a replay watches (watchlists, the morning scan, the broader list) is explained in
  [replays.md](replays.md); a day replay starts with all watchlists and the morning scan on in the strategy's markets.
- **Which stocks a day account watches.** The account chooses them, not the strategy: the stocks on its
  ticked watchlists plus, with the morning scan on, each day's top picks (markets and picks a day per market,
  so two markets give twice the picks), and always its open positions and pending orders. Accounts from
  before this change had a top N across markets; it was split between their markets (rounded up), so the
  total stayed about the same. "Run it live" on a day strategy opens an account scanning the markets
  the strategy trades, with no watchlists. Strategies on one account share its picks; each strategy's
  markets still decide which picks it trades. Set it on the account under "Stocks it can buy".
- **Seeing the morning scan.** Home shows a strip for each account with the scan on: waiting for the open, the
  scan ran (picks, source, buy signals), running late, didn't run (with the reason), or off. "See all picks"
  opens a drawer with one table per market (gap at open, relative volume, and whether you hold it or a strategy
  has a buy signal). If the app was off at the open, the scan isn't reported as missed while the market is still
  open: after 10:30 the strip says "Morning scan is running late" and the app scans as soon as it catches up
  (the first minute after a start scans before it catches up on the day's minute bars, and catches up 30
  minutes at a time). **Try again** is there while the market is open; if the app is busy it says so and
  scans by itself when it's free. "Didn't run" (and its notification) appears only when the scan failed, or the
  market closed without one. Notifications show when they happened ("Today 10:30", "Yesterday 17:05").
  **Activity** lists past scans, newest first, with "See picks" for each ("Running late" while it's on).
  Limit: for past dates the Holding and Buy signal tags use today's holdings and strategy assignments, and
  history starts at the first stored scan.
- **Yahoo stand-in.** Without IBKR intraday data, Yahoo prices are delayed and cover fewer days; the
  day account's Home and the replay notes say so.
