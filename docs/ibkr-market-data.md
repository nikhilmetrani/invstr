# IBKR market data for day trading

invstr's day trading reads 1-minute prices and runs the IBKR market scanner through your IB
Gateway (read-only). This page says which IBKR market data subscriptions make that work, and what
happens without them. Prices and names below were checked in November 2026 from IBKR's own FAQ
pages; confirm them in Client Portal before subscribing, as IBKR changes them from time to time.

## What invstr needs from IBKR

- **1-minute history bars through the API** (the live loop and replays). IBKR's API documentation
  says the API "always requires Level 1 streaming real time data to return historical data",
  unlike TWS. Without a streaming Level 1 subscription for an exchange, IBKR returns no intraday
  bars for its stocks, and invstr uses Yahoo as a stand-in (delayed, about 7 days of 1-minute bars).
- **The market scanner** (the morning "stocks in play" list). It also depends on market data
  permissions for the exchanges scanned.

Run `python -m invstr.day.check` in the app container (see `docs/deploy-synology.md`) after
subscribing: it reports whether 1-minute bars and the scanner work for a US stock (AAPL) and a TSX
stock (RY).

## Recommended subscriptions (non-professional)

You qualify as a **non-professional** if you are an individual not registered with a financial
regulator, not acting as an investment adviser, and not trading for a financial institution. Answer
the market data questionnaire in Client Portal accordingly; professional fees are much higher.

### US stocks

| Subscription | Monthly fee | Why |
|---|---|---|
| US Securities Snapshot and Futures Value Bundle | USD 10.00, waived in any month your account generates USD 30 in commissions | The base US bundle (NYSE, Nasdaq, AMEX/ARCA quotes). |
| US Equity and Options Add-On Streaming Bundle | USD 4.50 | Adds streaming Level 1, which is what the API needs for real-time and historical bars. |

Together about USD 14.50 a month, or USD 4.50 in months with USD 30+ of commissions. IBKR's FAQ
describes the add-on streaming bundle as the subscription that enables real-time streaming data
through the API.

### Canadian stocks (TSX and TSX Venture)

Subscribe to the **TSX / TSX Venture Level 1 (non-professional)** streaming service listed under
Canada in Client Portal → Settings → Market Data Subscriptions (IBKR groups it as the "Canadian
Exchange Group (TSX/TSXV)"). I couldn't confirm its current monthly price: IBKR's pricing page
blocks automated reading, and the price differs for IB Canada clients. Check the fee and any
commission waiver on that screen before subscribing.

## Things that stop data arriving even with a subscription

- **One session per username.** A username can have only one brokerage session at a time. If you
  log in to TWS, Client Portal trading or IBKR Mobile with the same username the gateway uses,
  the gateway's market data stops ("competing session", error 10197). invstr then falls back to
  Yahoo and logs it on the live page.
- **A second username has its own fees.** IBKR gives extra usernames free, but market data
  subscriptions are per username: a separate gateway username (so you can keep using the mobile
  app) needs its own subscriptions and pays its own fees.
- **Paper-trading logins** only get data shared from the live username when sharing is turned on
  in Client Portal. invstr logs in to the live account read-only, so this only matters if you
  switch the gateway to a paper login.
- **Trial accounts** can't receive real-time data or historical bars through the API.

## Without any subscription

Day trading still runs: IBKR may serve delayed snapshot quotes but not the bars invstr needs, so
the live loop and replays use Yahoo (delayed about 15 minutes, US + TSX, 1-minute bars for the last
~7 days, 5-minute bars for ~60 days), and the morning scan uses your watchlists plus Yahoo's US
day-gainers and most-active lists. The live page shows "from Yahoo (stand-in)" when that happens.

## Sources

- [What market data subscriptions are needed for trading U.S. products? (IBKR FAQ)](https://www.interactivebrokers.com/support/faq/content/market-data-subscriptions-needed-trading-27277437)
- [Subscription considerations for U.S. market data, non-professional (IBKR FAQ)](https://www.interactivebrokers.com/support/faq/content/1136177958)
- [How do I get real time data for US stocks via API? (IBKR FAQ)](https://www.interactivebrokers.com/support/faq/content/1491290694)
- [Historical data limitations (TWS API docs)](https://www.interactivebrokers.com/docs/tws-api/doc/market-data-historical/historical-data-limitations/introduction)
- [Market data subscriptions (IBKR docs)](https://www.interactivebrokers.com/docs/general/market-data-subscriptions)
- [Logging into multiple applications (TWS API docs)](https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/logging-into-multiple-applications)
- [Can multiple users on the same account share the same market data subscription? (IBKR FAQ)](https://www.interactivebrokers.com/support/faq/content/28227066)
- [Market data considerations for the paper trading account (IBKR FAQ)](https://www.interactivebrokers.com/support/faq/content/market-data-considerations-paper-trading-1136176599)
