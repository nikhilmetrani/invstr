# invstr: Design

Date: 2026-11-21
Status: Awaiting owner approval (builder check done)

## 1. Intent

A personal web app, self-hosted on a Synology DS220+ in Docker, for:

1. **Developing investment strategies**: building rule-based buy/sell strategies from menus, backtesting them on historical data, and comparing results.
2. **Finding stocks**: running IBKR market scans to surface candidates.
3. **Paper trading**: acting on each day's buy/sell signals in a simulated account inside the app, sized by the owner's risk rules.

**Why:** the owner researches with an Interactive Brokers account and previously used a standalone Python script (`portfolio_risk.py`) for position sizing. Running scripts and managing input files by hand was inconvenient. The app replaces that workflow with an always-on dashboard. The script is reference material only. The app is built from scratch.

**The moment it serves:** on a weekend or weekday morning the owner opens the dashboard and sees the latest buy and sell signals, each with a suggested position size, and acts on them with one click in the paper account.

## 2. Goals, non-goals, anti-goals

### Goals
- Dashboard of the latest daily buy/sell signals, with one-click paper trades.
- Menu-driven strategy builder (no code).
- Backtesting with side-by-side comparison: total return, max drawdown, win rate, Sharpe ratio, plus a buy-and-hold benchmark.
- Stock discovery through IBKR's market scanner.
- Paper account in CAD with separate CAD and USD cash, automatic FX conversion and a conversion charge.
- Risk-based position sizing on every buy.
- Covers US and Canadian (TSX) stocks.
- Runs unattended on the NAS. Reachable on the home network in v1 and from the owner's phone later.
- Costs nothing beyond any IBKR market data subscriptions the owner already has.

### Non-goals (v1)
- Placing real orders with IBKR. **The app never sends orders to a real brokerage account.**
- Intraday or real-time trading. Everything runs on daily bars.
- Notifications by email or push. The dashboard is the only alert surface for now.
- Options, futures, crypto, fundamentals data, tax reporting.
- Mirroring the owner's real accounts or holdings (the old script's multi-account, TFSA/RRSP and fund look-through logic is **not** carried over).
- Multiple users.

### Anti-goals (failure even if it "works")
- **Signals silently missed because the IBKR connection dropped.** This is the owner's stated reason they'd stop using the app. Reliability of the daily run, and honesty about its status, take priority over features.
- Backtests that look better than reality through look-ahead or survivorship bias.
- Being exposed on the public internet.

## 3. Constraints

- **Hardware:** Synology DS220+ (Intel x86-64, Container Manager/Docker). It ships with 2 GB RAM. The owner can upgrade later, but v1 must run acceptably in 2 GB alongside IB Gateway (Java, roughly 500 MB to 1 GB).
- **IBKR access** is only possible through IB Gateway running as a container. IBKR forces a re-login about weekly, approved by 2FA on the owner's phone. That manual step can't be removed, only surfaced early.
- **Market data:** the IBKR API needs live market data subscriptions for US and Canadian equities on the owner's account. The owner will verify these.
- **Cost:** free and open-source software only. Yahoo Finance (unofficial) is acceptable as a free backup data source for personal use.

## 4. Decisions made with the owner

### 4.1 Signals
- First strategy: **RSI**. Buy when RSI < 30, sell when RSI > 70.
- Strategies are built from menus: indicator, comparison and value (a number or another indicator). **Buy rules: ALL must be true. Sell rules: ANY one is enough.** The owner confirmed this in the mockup.
- Any backtested strategy can be switched on ("Use for daily signals") to feed the dashboard. Several strategies can be active at once.

### 4.2 Risk and sizing (owner's formulas)
- Max dollar loss = portfolio value × risk %
- Risk per share = purchase price − exit price
- Max shares = max dollar loss ÷ risk per share
- Concentration cap = portfolio value × concentration %. Position value (shares × price) must stay under it, and shares are reduced to fit.
- **Exit price = stop loss at 10% below purchase price.**
- "Portfolio value" = the paper account's total value in CAD (both cash balances plus holdings, with USD converted at that day's rate).
- Carried over from the old script, as confirmed by the owner: if the stock is already held, the existing position's planned loss and value count against the risk budget and the cap before more shares are suggested.
- Risk % and concentration % are settings. A per-trade override is allowed.

### 4.3 Paper account
- Separate simulated account, starting with **$100,000 CAD**. The owner can **deposit more** at any time. Deposits are recorded so performance figures aren't inflated by added cash (use time-weighted return for account performance).
- **Separate CAD and USD cash balances.** Holdings are shown grouped by currency. The overall total and all risk maths are in CAD.
- US stocks trade in USD and TSX stocks in CAD.
- **Automatic FX:** if a USD buy needs more USD than is held, the shortfall is converted from CAD at that day's USD/CAD rate. Sale proceeds stay in their own currency. Manual conversion is also available.
- **A 1.5% charge on every currency conversion** (automatic or manual), recorded as its own ledger entry, with a running total of FX charges.
- Stops: every buy gets a 10% stop, and the app sells automatically when it's hit, recording the reason.
- Trade history records every fill with its reason: signal, stop, manual or FX.

### 4.3a Cash rationing and strategy ownership
These were proposed by Claude after the builder check. The owner replied "continue", which is taken as accepting them.
- **More buy signals than cash:** fill in order of **strongest signal first**. For RSI-based buys that means lowest RSI first. For strategies with several conditions, rank by the first buy condition's distance past its threshold. Each signal is sized by the risk rules, and filling stops when cash (including any FX charge) runs out. The same rule applies in backtests and in the paper account. The dashboard still lists every signal, and marks those the remaining cash can't fund.
- **Positions belong to the strategy that opened them.** Only that strategy's sell rules (and the position's stop) close it, and manual sells are always allowed. If two strategies hold the same stock, they are separate positions. Risk and concentration checks still use the account-wide total exposure to that stock. The paper account can show results per strategy.

### 4.4 Stock universe and markets
- US and Canadian (TSX) stocks.
- Daily signals run on the owner's **watchlist(s)** plus that day's **IBKR scanner results**.
- Backtests run on a stock list the owner picks (watchlist or index members), **not** on screener output, to avoid survivorship bias.

### 4.5 Dashboard (confirmed via mockup)
Top row: account value (with change since start), cash (CAD and USD), open position count, IB Gateway status with re-login countdown.
Then: buy signals (stock, strategy, close, indicator value, stop, suggested shares, cost in CAD, **Paper buy** / **Skip**); sell signals on held stocks (**Paper sell** / **Hold**); positions closed automatically since the last visit; open positions.

### 4.6 Backtest screen (confirmed via mockup)
Strategy builder on the left (buy ALL rules, sell ANY rules, sizing, stock list, date range, Run / Save). Comparison on the right: one row per backtest with total return, max drawdown, win rate and Sharpe, a **buy-and-hold benchmark row**, an account-value-over-time chart with one line per strategy, and the trade list for the selected strategy.

### 4.7 Reliability (the anti-goal)
- If the daily run can't reach IBKR it **retries**, and when the connection returns it **catches up on missed days**. Signals may be delayed but never skipped.
- **Yahoo Finance as backup** for daily price bars. Watchlist signals and stop checks still compute when IBKR is down. Scanning waits for IBKR.
- The dashboard shows the time of the last successful run, which data source was used, any missed or caught-up days, and a warning before the weekly IBKR re-login is due.
- **Alerts: dashboard only** for now.

### 4.8 Access
- v1: home network only.
- Later: phone access through Tailscale (free private VPN, which has a Synology package), plus an app login. The app is never port-forwarded to the internet.

### 4.9 Tech stack (proposed by Claude, accepted by the owner)
- **Python** backend with **FastAPI**. The IBKR client is **`ib_async`** (the maintained successor to `ib_insync`). Indicator maths uses **pandas**.
- **SQLite** in a mounted volume for all state (accounts, ledger, positions, strategies, backtests, cached price bars, run log). It can be backed up with Synology tools.
- **React + TypeScript** frontend, built to static files and served by FastAPI. Charts use TradingView's open-source **lightweight-charts**.
- **Docker Compose** with two services: `app` and `ib-gateway` (community image `gnzsnz/ib-gateway`, which handles the gateway login and its IBC automation). Deployed through Synology Container Manager.

## 5. Claude's calls (owner can override)

These were not discussed explicitly. They're reasonable defaults chosen so the design is complete.

- **RSI:** 14-period Wilder RSI on daily closes.
- **Daily run:** weekdays at 17:00 America/Toronto (after both NYSE and TSX close at 16:00 ET), skipping exchange holidays.
- **Fills:** paper orders placed from the dashboard fill at the **next trading day's open**. The share count is recalculated at the fill price with the same risk rules. If an order is placed on a weekend, it fills Monday. Fills are processed from the day's bar in that evening's run, or earlier from an IBKR snapshot if the app is checking prices that day.
- **Stops:** checked against each day's low. If low ≤ stop, the position sells at the stop price, or at the open if the stock gapped below the stop.
- **Insufficient cash:** if a buy can't be fully funded (including the FX charge), the shares are reduced to what cash allows. Nothing is bought on margin.
- **Commissions:** a setting, defaulting to 0, applied to both paper trades and backtests.
- **Backtests use the same engine** as the paper account (next-open fills, stops, sizing, FX conversion and charge), so results match how the strategy would trade live.
- **Sharpe ratio:** annualized from daily returns, risk-free rate 0 (a setting). **Win rate:** share of closed trades with positive P&L. **Max drawdown:** largest peak-to-trough fall in account value.
- **Benchmark:** buy-and-hold SPY by default. XIU (TSX 60) is selectable.
- **Initial indicator set:** RSI, SMA, EMA, MACD (line, signal, histogram), Bollinger Bands (upper, middle, lower), price (open, high, low, close), volume and average volume. Every period is adjustable. Comparisons: above, below, crosses above, crosses below.
- **Price data:** split- and dividend-adjusted daily bars for backtests, raw closes for paper fills. Bars are cached in SQLite and only new days are fetched. History depth goes as far as IBKR provides, with a practical target of 10+ years.
- **Scanner:** saved scans configured in the app's Screener page through menus mapped to IBKR scanner parameters (scan type such as top % losers or most active; location US major or Canada; price, volume and market cap filters). IBKR returns at most 50 results per scan.
- **IBKR login:** IB Gateway logs in with the owner's **live** credentials (where the market data subscriptions live) in **read-only API mode**, as an extra guarantee that no real orders can be sent.
- **USD/CAD rate:** from IBKR (`USD.CAD` forex), with Yahoo as backup, one rate per day.
- **Watchlists live in the app.** The TWS API can't read IBKR watchlists, so the app has its own watchlist page with symbol search (resolving US vs TSX listings via IBKR contract lookup) and CSV import.
- **Signal lifetime:** a signal stays on the dashboard, labelled with its date, until a newer run replaces it for that stock and strategy. Acting on any visible signal queues a fill at the next open, re-sized at the fill price. Signals produced by a catch-up run are labelled "late".
- **One stop per position.** Adding shares resets the stop to 10% below the new average cost. Planned loss for the risk budget is measured from cost basis, as in `portfolio_risk.py`.
- **Survivorship limitation:** delisted stocks aren't available from free sources, so backtests carry some survivorship bias even on chosen lists. The backtest screen states this.

## 6. Left to the builder

- Database schema, API shape, frontend component structure and styling.
- Job scheduling mechanism inside the app container.
- How the backend detects gateway login state and the re-login countdown.
- Test strategy (the sizing, FX and backtest engines need thorough unit tests; correctness of the money maths matters most).
- Build order. Suggested: data layer and IBKR/Yahoo fetch → indicators and signal engine → sizing and paper ledger → dashboard → strategy builder and backtester → screener → Docker packaging for the NAS.

## Known limitations (v1)

- Dividends are not credited to paper positions.
- Split handling adjusts open positions (shares floored, average cost and stop divided by the ratio) only for clean ratios (p/q with q up to 10). Other history changes are flagged for a manual check and that day's stop is skipped for the symbol.
