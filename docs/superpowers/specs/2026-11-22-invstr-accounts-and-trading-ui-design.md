# invstr: Multiple accounts, order ticket and new look

Date: 2026-11-22
Status: Awaiting owner approval (builder check done)
Builds on: `2026-11-21-invstr-design.md` (Plan 1, built on branch `feat/plan-1-core`). Everything there still holds unless this document changes it.

## 1. Intent

After trying Plan 1 locally, the owner found three problems:

1. **Trading is hard to find and too limited.** Buying lives at the bottom of the Paper account page. Selling only shows once something is held. There is no way to choose the quantity or a price.
2. **The UI looks like an admin tool.** The owner wants it to feel like the trading apps they use (Wealthsimple, Robinhood, Webull).
3. **There is only one paper account.** The owner wants several:
   - to run **different strategies in separate accounts, each with its own cash**;
   - to **mimic their real accounts on different platforms** (Wealthsimple TFSA, RRSP and non-registered; IBKR). Each starts from what they actually hold today, so they can try strategies on their real portfolio without trading it.

Mimicking a platform includes its costs. That is why the FX conversion fee must be configurable **per account, as a percentage or a fixed amount**.

## 2. Goals, non-goals, anti-goals

### Goals
- Several paper accounts, each with its own cash, holdings, orders, history, settings and strategies.
- Import today's real holdings into an account: from IBKR directly, from a CSV file (such as a Wealthsimple export), or by typing them in.
- A per-account FX fee that is either a percentage or a fixed amount per conversion.
- An order ticket for any stock: buy or sell, market or limit, choosing the shares and the limit price.
- A new look (direction "A, clean and calm", approved in the mockup) with light, dark and auto themes. It must work well on both phone and desktop.

### Non-goals
- Placing real orders. Unchanged: **the app never sends orders to a brokerage.**
- Keeping imported accounts in sync with the real ones. An import is a one-time copy. Importing again is an explicit action (see 4.4).
- Tax rules for registered accounts (contribution room, withholding). An account may be labelled TFSA, RRSP and so on, but the label changes nothing.
- The strategy builder and backtester (still Plan 2) and the screener (Plan 3).
- Order types beyond market and limit (no stop-limit, trailing or bracket orders).

### Anti-goals
- **An import that sells the owner's real-portfolio copy on the first run.** This is why imported holdings get no automatic stop (4.4).
- **Accounts leaking into each other.** One account's cash, signals acted on, stops, fees or risk budget must never affect another.
- Losing Plan 1 data. The existing paper account and its history become the first account.

## 3. Constraints

All Plan 1 constraints hold: DS220+ in 2 GB alongside IB Gateway, free software only, SQLite, the read-only IBKR API, and Decimal money stored as TEXT.

Reading positions and cash from IBKR must work with `READ_ONLY_API=yes` (positions and account summary are read requests).

## 4. Decisions made with the owner

### 4.1 Look
- **Direction A, "clean and calm"** (mockups: `.superpowers/brainstorm/93921-1795357891/content/trading-look.html` and `desktop-a.html`): a light background, one big account value, a value-over-time chart with 1W/1M/3M/1Y/All, pill buttons, and quiet green and red.
- **A dark theme as well.** A Light / Dark / Auto switch, where Auto follows the device setting.
- **Phone and desktop both supported.**
  - Desktop has three columns: a left menu (account switcher at the top, theme switch at the bottom); the account in the middle (value, chart, tiles for CAD cash, USD cash, FX fees paid and last-run status, then signals, open orders and holdings); and the order ticket on the right.
  - The phone has one column with a bottom tab bar, and the ticket slides up from the bottom.
- Clicking a signal or a holding fills the ticket in for that stock. A stock search is always available in the header.

### 4.2 Order ticket
- Buy / Sell, Market / Limit, limit price, **shares (editable)**, stop loss and "good for" duration.
- Shares are pre-filled with the risk-rule suggestion and its maximum ("Risk rules suggest 40 (max 52)"). The owner can change them.
- Before confirming it shows: estimated cost, the CAD needed for conversion, the FX fee (using this account's fee rule), and the total in CAD.
- **Limit orders** are supported (the owner's choice). A buy limit means "only buy at this price or lower"; a sell limit means "only sell at this price or higher".
- **Going over the risk limit is allowed but warned.** If the shares typed exceed the risk or concentration maximum, the ticket shows a warning and still places the order with the owner's number. Only insufficient cash cuts an order down.
- **Every trade goes through the ticket.** Buy or Sell on a dashboard signal opens the ticket pre-filled with the suggestion. Plan 1's one-click auto-sized Paper buy is replaced, so there is one kind of order, with fixed shares.
- **Selling picks a holding.** If an account holds the same stock more than once (for example imported shares plus shares a strategy bought), the Sell ticket lists each holding with its owner ("Imported", "RSI 30/70", "Manual") and the owner chooses one. Partial sells are allowed. A sell never spans holdings.

### 4.3 Multiple accounts
- Each account has a name and an optional platform label (for example "Wealthsimple TFSA"). It has its own CAD and USD cash, deposits, holdings, orders, trade history, value chart and time-weighted return.
- **Strategies are assigned to accounts.** One strategy can run in several accounts (Claude's call, so the same rules can be tried on several real portfolios). An account's dashboard shows only signals from its own strategies, sized with its own cash and risk settings. Acting on or skipping a signal in one account doesn't affect another account.
- **Each account has its own FX fee:** either a percentage of the converted amount or a fixed CAD amount per conversion. It is recorded as its own ledger entry, as in Plan 1.
- The existing paper account becomes the first account, keeping all its history, with today's settings (1.5% FX fee and so on).

### 4.4 Importing real holdings
- **All of the owner's accounts** will be imported. There are three ways to fill an account:
  1. **From IBKR:** read positions (ticker, shares, average cost) and cash balances through the gateway, read-only.
  2. **From a CSV file:** the owner will try downloading one from Wealthsimple.
  3. **By typing them in:** ticker (via search), shares, average cost and currency, plus cash balances.
- **Imported holdings get no automatic stop** (the owner's choice). Holdings bought later through the app get the normal 10% stop.
- An import is a snapshot dated the day it's made. It shows as opening holdings and opening cash, not as trades, so it doesn't distort return figures.

## 5. Claude's calls (owner can override)

- **Limit fills** on daily bars. A buy limit fills on the first trading day whose low ≤ limit, at min(open, limit). A sell limit fills when high ≥ limit, at max(open, limit).
- **"Good for": Day or Until cancelled.** Day means the next trading session only. Unfilled day orders expire, and the dashboard shows them as expired.
- **Market orders** fill at the next open, as in Plan 1. At each fill, sells go first, then buys in the order they were placed.
- **The shares typed are the shares ordered.** They aren't re-sized at the fill price. If cash (including the FX fee) can't cover them at fill time, the order is cut down to what cash allows, as Plan 1 does for insufficient cash.
- **Limit buys reserve cash.** A pending limit buy holds back its worst-case cost (limit × shares, plus FX fee and commission), so the ticket's "buying power" stays honest.
- **Settings move to each account:** risk %, concentration %, stop %, commission per trade and the FX fee. Global settings keep the gateway re-login day, theme and data sources.
- **A fixed FX fee is in CAD,** charged once per conversion whichever direction it goes.
- **An "All accounts" view** shows the combined total value and each account's value and change. It is read-only, with no ticket or signals.
- **Imported holdings and strategies.** Imported holdings belong to no strategy, like manual positions. Sell signals from the account's strategies still appear for them, so the owner can try a strategy on their real portfolio, but they are never sold automatically.
- **Re-import** replaces everything the account holds after a confirmation: all its positions (imported and app-opened) and its cash. Pending orders are cancelled. The difference in value is recorded as a deposit or withdrawal, so time-weighted return and the chart carry on without a jump. Trade history is kept, with a marker at the re-import date. Alternatively, the owner can import into a new account.
- **The ticket's stop** defaults to the account's stop % below the fill price. The owner can change it as a % or a price, or clear it for no stop. Any holding's stop, including an imported one's, can be added, edited or removed later from the holding. When shares are added to an existing holding, the new order's stop replaces the holding's stop. The suggested share count recalculates from the stop typed, since risk per share depends on it.
- **Risk budget for holdings without a stop** (imported ones, for example) counts their planned loss as the account's stop % of their current market value, a notional stop. This way, share suggestions on real-portfolio accounts aren't inflated.
- **Signals are generated once per strategy and stock,** using the strategy's watchlists, which stay global. Acting on, skipping and fundability are tracked per account.
- **IBKR import with more than one IBKR account** (for example individual and TFSA) asks which IBKR account to read.
- **CSV import.** It accepts the app's own simple template (`ticker,exchange,currency,shares,avg_cost`) and the Wealthsimple holdings export once the owner provides a sample. Rows it can't match show for review rather than being dropped silently.
- **Fractional shares** (which Wealthsimple allows) are rounded down to whole shares on import, and the import screen lists each one. The engine stays whole-share.

## 6. Left to the builder

- Schema changes: an `account_id` on cash entries, positions, orders, trades, snapshots and per-account signal actions; a strategy-to-account link; per-account settings. Plus the migration that moves Plan 1 data into account 1.
- How the daily run loops over accounts. Bars and FX are fetched once; fills, stops and snapshots run per account.
- Frontend structure and styling approach for the new look, themes and responsive layout.
- API shape, for example scoping endpoints by account.
- Build order. Suggested: accounts and per-account settings → order ticket and limit orders → new look → imports.

## 7. Known limitations

- Wealthsimple CSV import is pending a sample file; only the template CSV and typed rows work.
- The IBKR import has not been tested against a live gateway.
- Limit orders fill on daily bars only, so the intraday price path is unknown.
- An import with USD needs at least one daily run first, to get a USD/CAD rate.
- Imported holdings have no stop unless one is added.
