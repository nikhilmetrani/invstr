# invstr stock page

Approved direction 2026-11-26. Visual reference: `2026-11-26-invstr-stock-page-mockups.html` (same folder; also a private artifact). Built on the Ledger design system (`2026-11-26-invstr-ledger-design.md`); use its parts and tokens only.

## Why

Searching a ticker on Home only offers Buy. The owner wants to look at a stock first, the way Google/Bing finance cards and Yahoo Finance show it (price, chart, related companies, analyst ratings, news links), with the Stocks-app habit of showing the last close plus an after-hours price when the market is closed, and, above all, what invstr alone knows: what the owner's strategies think, what they hold, their plan, Claude's research and their history in the stock.

## Goals

- One page per stock at `/stocks/:symbolId`, reachable from search results and from every ticker shown in the app.
- Above the tabs (always visible): header, price block (with extended-hours line), chart (Line / Candles), key numbers strip.
- Below: four tabs — For you, Market, Research, Company — each about one screen.
- Outside data (company profile, analysts, news, related companies, extended-hours prices) from Yahoo only, through the yfinance library already in use (1.8.0), cached, never blocking the page.

## Non-goals

- No order placement changes: Buy/Sell open the existing order ticket.
- No Claude Desktop/MCP exposure of the new outside data (owner will decide later).
- No IBKR extended-hours data.
- No copying of news articles (headline links only).
- No alerts, comparisons with indexes, options or fundamentals beyond the Company fields listed.

## Anti-goals

- The page waiting on Yahoo before showing anything.
- Outside opinion (analysts, news) looking like invstr's own signals or Claude's research.
- An after-hours price shown as if it were the close.
- A long single scroll (that's why the tabs exist).

## Decisions (owner)

1. Company section included (Yahoo, cached a day, hidden when Yahoo doesn't answer).
2. Chart offers Line and Candles; choice remembered per browser.
3. Every ticker in the app links to the page, in this same piece of work.
4. Add related companies, analyst ratings, news links and extended-hours prices.
5. Yahoo is the only outside source.
6. Tabs below the summary; opens on For you the first time, then on the tab last used (per browser).
7. Claude Desktop access to the outside data: undecided, out of scope.

## The page

Route `/stocks/:symbolId` inside the Shell. It acts for the **current account** (the Shell's resolved account: route → last used → first). An unknown id shows the Ledger error notice with a link back.

### Header
Ticker, `Tag` "EXCHANGE · CCY", tags: "Held" (any open position in the current account), research stance tag (as `ResearchBadge` does), company name and a sub line ("on Main watchlist · in today's US scan picks" when true). Actions: primary **Buy** (opens the existing `OrderTicket` for this symbol and the current account), secondary **Sell** only when the current account holds it (ticket in sell mode, single position → its id; several → as Home does today), secondary **Watchlists** (menu of checkboxes, one per watchlist, adds/removes via existing watchlist item endpoints), ⋯ with Copy research request, Replay a strategy on it (opens `/replays?new=1` with this stock preselected if the form supports a stock list; otherwise just opens New replay), Open on Yahoo Finance (external link `https://finance.yahoo.com/quote/<yahoo symbol>` using the existing `yahoo_symbol()` mapping; `target="_blank" rel="noopener"`). For a DAY account, Buy opens the existing bracket ticket instead.

### Price block
- Session open (regular hours): live price from the existing quote service (refetch every 15 s while open, as the ticket does), today's change vs previous close, "Live · HH:MM".
- After hours (US listings, 16:00–20:00 ET) and pre-market (04:00–09:30 ET): the big number is the **last regular close** with its change and "At close · 16:00" (date when not today); a second line shows the extended-hours price, its change **from that close**, and "After hours · HH:MM" or "Pre-market · HH:MM".
- Otherwise (overnight, weekends, holidays, and all TSX listings): close only, with its date when it isn't today.
- Extended-hours price source: Yahoo (yfinance `Ticker.info` fields `marketState`, `postMarketPrice`, `postMarketTime`, `preMarketPrice`, `preMarketTime`, or 1-minute bars with `prepost=True`, whichever proves reliable; builder's call), cached 60 s like the existing on-demand minute fetch, never stored in `bars`/`intraday_bars`.

### Chart
- Ranges 1D, 1W, 1M, 3M, 1Y, 5Y, All. Daily bars from `bars` (adjusted prices as elsewhere) for 1W+; 1D uses today's minute bars (stored minute bars when the stock is in a day account's set, else the same on-demand Yahoo minute fetch the quote service uses, including pre/post bars shaded grey). 1D is hidden when no minute data exists.
- Line (default) coloured by the period's sign (existing `LineChart`/`ValueChart` rule) or Candles (new: up candles `--up`, down `--down`, wick lines). Volume bars under the plot in `--rule-strong`, today's in `--ink-3`.
- The owner's own buys and sells (trades in any non-REPLAY account) as up/down marks on the line, with labels in the readout.
- Hover/keyboard readout shows date, open, high, low, close, volume.
- Line/Candles and range remembered per browser (localStorage, safe read).

### Key numbers strip (`StatStrip`)
Open (sub: previous close), Day range, 52-week range (low–high with a meter at the current price's position), Volume (sub: "N× the 20-day average"), Trend (words: above/below SMA 50 and SMA 200, RSI 14 value, 20-day volatility %). All computed from stored daily bars with the existing indicator functions; fields with too little history show "—".

### Tabs (Ledger `Tabs`, below the strip)
Labels carry hints: For you ("Buy signal" / "Sell signal" tag when a live signal exists for this account's strategies on the latest OK run, else "Held" when held), Market ("· <consensus>" and "· N news" for headlines in the last 24 h), Research ("· <stance>" or "· none yet"), Company ("· earnings in N days" when within 14 days). Selected tab: first visit For you; afterwards the last tab used, stored per browser (localStorage key `invstr.stockTab`).

**For you**
- Your position (current account): each open position as a `Row` like Home's holdings (shares, avg cost, stop, sell check line, value, P&L, ⋯ Sell / Edit stop / Plan). "All accounts" toggle lists open positions in every non-REPLAY account with the account name. Holding plan summary row (cap, room, hard exit, next step) with "Open plan" (opens the existing `PlanEditor`). Empty: "You don't hold NVDA in <account>." with Buy.
- What your strategies say: for each active strategy assigned to the current account, either its signal on the latest OK run (Buy/Sell tag, indicator value, fundable/"No room") or how far the stock is from triggering ("needs RSI 14 < 30, now 37.4") using the same rule evaluation as the sell checks (`signals.sell_checks`) extended to buy rules. "Show all strategies" includes active strategies not assigned to the account. DAY strategies are evaluated on the account kind they belong to (investing page shows investing strategies; a DAY account shows its day strategies' latest decision if available, else just their rules).
- Your history: the ledger rows for this symbol across non-REPLAY accounts (trades, imports) newest first, plus replays whose trades include this symbol ("RSI 30/70 traded it 3 times in its 6-month replay · +4.2%", link to the replay).

**Market**
- Analysts: consensus label from Yahoo's recommendation mean (1–5 scale) with the count, a stacked bar of strong buy / buy / hold / sell / strong sell (current period), 12-month price target low/mean/high on a range bar with today's price marked and "+N% from now", latest 3 upgrades/downgrades (firm, action, from → to, date). Labelled "<N> analysts · Yahoo · <date fetched>". Empty when Yahoo has none: "No analyst coverage on Yahoo."
- News: up to 8 headlines from the last 7 days (title as an external link, publisher, relative time), newest first. Links open in a new tab. Empty: "No recent headlines."
- Related companies: up to 5 cards (ticker, name, price, today's change, 1-month sparkline), each linking to that stock's page (creating the symbol on open, see below). Source: Yahoo's "people also watch" list (`recommendationsbysymbol`) when it answers; otherwise stocks already stored in invstr with the same Yahoo industry (needs the Company profile), ranked by most recent bar volume; hidden when neither gives anything.

**Research**: the existing research note panel content (latest note: stance, summary, key dates, risks, sources; earlier notes; delete), inline. No note: "Copy research request".

**Company**: sector, industry, market cap, P/E (trailing), dividend yield, next earnings date, employees, website (external link), a description clamped to 4 lines with "More". Hidden fields when missing; whole tab shows "Company details aren't available from Yahoo for this stock." when none.

## Ways in
- `StockSearch` results gain a secondary **View** action next to the primary action wherever stock pages make sense: Home header search, "Buy a stock" drawer, Watchlists add box (View + Add). Enter or clicking the result's name opens the page; the primary button keeps its current behaviour. Import/resolve searches stay "Use" only.
- Every ticker shown as text in the app becomes a link to `/stocks/<symbol_id>`: Home (signals, holdings, open orders, plan items, scan strip chips and picks), Day home (positions, trades, log mentions are out of scope), All accounts (holdings table), Watchlists (stock table), Activity (trade rows), Strategies (none), Replays trades (table, timeline readouts excluded), scan picks drawer, order ticket title. The row's own click behaviour stays as today; the ticker text itself is the link (no nested interactive elements: where a ticker sits inside a row's open button, the link moves out of the button or the row gets a separate "View" action — builder's call per site, keeping valid HTML).
- A search result not yet stored: opening its page upserts the symbol (`POST /api/symbols`, which already starts a background bar backfill) and navigates; the page shows the quote immediately and "Getting price history…" in the chart until bars exist (poll the stock endpoint every 5 s up to 2 minutes).

## Backend

New service module `invstr/services/stock_page.py` and router `api/routes_stocks.py` (prefix `/api`). All responses `jsonable`, money as decimal strings, REPLAY accounts and replay signals excluded.

- `GET /api/stocks/{symbol_id}?account_id=` → symbol (ticker, name, exchange, currency, yahoo symbol), quote (existing quote shape plus `extended`: `{kind: "PRE"|"POST", price, change, change_pct, at}` or null), key numbers, watchlist memberships (id, name, member bool), in today's scan picks (markets), held summary for the account, signals/strategy checks for the account's strategies (and `all_strategies` flag param), plan summary, tab hints (latest research stance, earnings date if cached, headline count if cached). 404 unknown symbol; 404 unknown account.
- `GET /api/stocks/{symbol_id}/bars?range=1D|1W|1M|3M|1Y|5Y|ALL` → daily bars `{date, open, high, low, close, volume}` (adjusted like other charts) or, for 1D, minute bars with a `session` flag (`PRE|REGULAR|POST`); plus the owner's trade marks in range.
- `GET /api/stocks/{symbol_id}/history` → ledger rows for this symbol across non-REPLAY accounts + replay trade summaries.
- `GET /api/stocks/{symbol_id}/outside?part=company|analysts|news|related` → cached Yahoo data for that part with `fetched_at`; on a cache miss it fetches in a background thread and returns `{status: "loading"}` (202) so the page polls (every 2 s, max 30 s) and shows skeletons; on Yahoo failure `{status: "unavailable"}` (200) and the UI hides/empties that part. Cache table `outside_cache` (Alembic migration 0017): `symbol_id`, `part`, `payload` JSON, `fetched_at`, `ok` bool; TTL company/analysts/related 24 h, news 30 min. One in-flight fetch per (symbol, part). Yahoo calls use the existing `yahoo_symbol()` mapping and a 10 s timeout.
- Extended-hours quote: add to `services/quotes.py` alongside the on-demand minute fetch (same 60 s cache, lock and test hook `set_fetcher`-style for tests). US listings only; TSX/CAD returns null.

## Frontend

- Page `pages/StockPage.tsx` (+ components under `components/stock/`), route added in `App.tsx`. Uses Ledger parts only. `OrderTicket`/`BracketTicket`/`PlanEditor`/`ResearchNote` reused as drawers.
- Candles: extend `LineChart` with a `candles` mode or add `components/CandleChart.tsx` sharing the axis code; builder's call, keeping the existing LineChart tests green.
- API client functions and types in `api.ts`.
- Phone (<700px): sections stack, tabs scroll sideways, Buy (and Sell when held) in a bar pinned to the bottom with the safe-area inset.

## Tests

Backend: stock endpoint shape and exclusions (REPLAY, replay signals); key numbers on a fixture series (52-week, avg volume, SMA/RSI); bars ranges incl. 1D sessions; history across accounts; outside cache (miss → 202 loading then data; TTL expiry; Yahoo failure → unavailable; single in-flight); extended quote states (PRE/POST/none, TSX none) with a fake fetcher. Frontend: page sections and tab hints; tab memory; Line/Candles toggle; price block states (session / after hours / pre-market / closed / TSX) with fake times; View from search; ticker links in each listed place; not-yet-stored stock flow; Buy/Sell/Watchlists actions; phone bar. Existing suites stay green.

## Settled after the builder check

Facts from the code:
- **History depth:** `data/store.py` fetches `HISTORY_DAYS = 3650` (about 10 years) for every stored symbol, so 1Y, 5Y and All fill from `bars`. A stock with less history shows what it has; ranges longer than its history are disabled.
- **Rule evaluation:** `engine/signals.sell_checks` already returns `{strategy, conditions: [{text, value, triggered}]}` from `strategy/rules.py` masks. The buy-side check is a sibling, `buy_checks(s, account_id, symbol_id, today)`, built on the same helpers (`condition_mask`, `operand_series`, `buy_mask`). It is not new engine logic.

Calls made by the spec author (marked so the owner can check them):
- **Adjusted prices (call):** chart and readout use split- and dividend-adjusted OHLC, scaling open/high/low by `adj_close / close` per day. This matches the line charts, indicators and the 52-week range. The readout says "adjusted". The strip's Open and Day range are today's raw values, so they match the live quote.
- **Strategy checks (call):** every `buy_all` condition is listed, each marked met or not met with its value now. A strategy whose conditions are all met but that has no signal (for example no room) shows the signal's reason. "Show all strategies" lists unassigned active strategies' rule status only, with no fundable / No room verdict, since they don't trade on this account.
- **Extended-hours authority (call):** Yahoo's `marketState` (PRE, REGULAR, POST, CLOSED) decides which line shows, which covers holidays and half-days. If Yahoo doesn't answer, the page falls back to the existing local `market_open`, and outside the session it shows the close only.
- **Account (call):** the page stays on the Shell's resolved account. If the stock is held only in other accounts, For you starts with a notice: "Held in Wealthsimple RRSP (57.9 shares)". It has a "Switch to that account" button, which sets the last account and reloads the page. "All accounts" is also there.
- **DAY accounts (call):** For you shows the day position (if open), today's day trades in this stock, and each assigned day strategy's rule text. There is no "distance to trigger", because no per-minute decision is stored per stock. The For you tab hint is "Held" or nothing.
- **Related companies (call):**
  - Yahoo tickers map to invstr symbols as follows: no suffix means USD (exchange taken from Yahoo's quote type), `.TO` means CAD/TSE, and anything else is dropped.
  - Each card's price, change and 1-month sparkline come from one batched Yahoo download for the five tickers. That data is stored in the same `related` cache entry (24 h) and labelled with its time.
  - Opening a card upserts the symbol through the existing `POST /api/symbols`, which starts the background backfill. That backfill is skipped while a run holds `RUN_LOCK`, as today.
- **Ticker-link scope (call):** exactly the places listed under "Ways in", plus the stock page's own related cards.
  - Not included: the Signals page (doesn't exist), notifications text, the Compare tables, research badges, the Day home log and the MCP tool output.
  - A test per listed place asserts the link. There is no lint for completeness.

## Left to the builder

Exact Yahoo field choices for extended hours and related companies (verify against the library), Candles implementation, how each ticker link avoids nested interactive elements, query keys, skeleton details, empty-state copy beyond what's given (same voice), and caching internals beyond the TTLs above.
