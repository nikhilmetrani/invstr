# invstr Stock Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A page per stock at `/stocks/:symbolId` with a fixed summary (header, price with extended-hours line, Line/Candles chart, key numbers) and four tabs (For you, Market, Research, Company), reachable from search results and from tickers across the app.

**Architecture:** Backend adds `services/stock_page.py` (stock summary, bars, history), `services/outside.py` (Yahoo company/analysts/news/related behind a DB cache, fetched in a background thread), an extended-hours field in `services/quotes.py`, and `buy_checks` beside `sell_checks`. One router `api/routes_stocks.py`. Frontend adds `pages/StockPage.tsx` with pieces in `components/stock/`, built only from the Ledger parts.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, yfinance 1.8.0, pytest; React 19, TanStack Query, React Router 7, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-26-invstr-stock-page-design.md` (with its "Settled after the builder check" section). Mockups: `docs/superpowers/specs/2026-11-26-invstr-stock-page-mockups.html`.

## Global Constraints

- Ledger parts and tokens only (`frontend/src/components/ui`, `ledger.css`, `theme.css`); no literal colours except `#fff` on `--down`/`--warn` fills.
- Money is `Decimal`, serialized as decimal strings (`jsonable`); prices from `bars` are floats → convert with `px()` before returning.
- REPLAY accounts, replay signals (`replay_id IS NOT NULL`) and replay positions never appear in any response.
- Outside data: Yahoo only, via yfinance and the existing `invstr.data.yahoo.yahoo_symbol()`; 10 s timeout; TTLs: company/analysts/related 24 h, news 30 min, extended quote 60 s. Never stored in `bars`/`intraday_bars`.
- The page never waits on Yahoo: outside parts return 202 `{status:"loading"}` and are polled every 2 s for at most 30 s; failures return `{status:"unavailable"}` and the part is hidden or shows its empty copy.
- localStorage keys (safe read/write, try/catch): `invstr.stockTab`, `invstr.stockChart` (`{style:"line"|"candles", range}`).
- External links: `target="_blank" rel="noopener noreferrer"`.
- Commands: backend `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`; frontend `cd frontend && npm test -- --run` and `npm run build`.
- Commit messages end with a blank line then `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A symbol with fewer bars than a range (new listing, freshly backfilled): ranges beyond its history are disabled, key numbers needing history show "—", no crash (Task 3 test `test_key_numbers_short_history`).
2. Yahoo returns partial or odd data (no `postMarketPrice`, empty news, analyst summary missing a bucket, related ticker with an unknown suffix): the part degrades, never 500s (Task 1 tests `test_outside_partial_payloads`, Task 2 `test_extended_missing_fields`).
3. Two browser tabs open the same uncached stock at once: only one Yahoo fetch per (symbol, part) runs (Task 1 `test_single_inflight`).
4. A stock held only in another account: the notice with "Switch to that account" appears and switching updates the last account (Task 8 test "held elsewhere notice").
5. Opening a search result that isn't stored, while a daily run holds `RUN_LOCK`: the page loads with the quote and "Getting price history…", and polling stops after 2 minutes with a "Price history isn't available yet" note (Task 10 test "unstored stock waits for history").

---

### Task 1: Outside data cache and Yahoo fetchers

**Files:**
- Create: `backend/alembic/versions/0017_outside_cache.py`, `backend/invstr/services/outside.py`, `backend/invstr/data/yahoo_outside.py`, `backend/invstr/api/routes_stocks.py`
- Modify: `backend/invstr/models.py` (model `OutsideCache`), `backend/invstr/api/app.py` (include router)
- Test: `backend/tests/api/test_stocks_api.py`, `backend/tests/test_outside.py`

**Interfaces:**
- Produces: model `OutsideCache(symbol_id: int PK, part: str PK, payload: JSON, fetched_at: datetime naive UTC, ok: bool)`.
- Produces: `PARTS = ("company","analysts","news","related")`; `TTL = {"company": 86400, "analysts": 86400, "related": 86400, "news": 1800}`.
- Produces: in `data/yahoo_outside.py`: `fetch_company(sym) -> dict`, `fetch_analysts(sym) -> dict`, `fetch_news(sym) -> list[dict]`, `fetch_related(sym) -> list[dict]` (each raises on failure). Shapes:
  - company `{sector, industry, market_cap, pe, dividend_yield, next_earnings (ISO date|None), employees, website, description}` (missing → None)
  - analysts `{count, mean (1–5|None), consensus ("Strong buy"|"Buy"|"Hold"|"Sell"|"Strong sell"|None), buckets: {strong_buy, buy, hold, sell, strong_sell}, target: {low, mean, high}|None, changes: [{firm, action ("up"|"down"|"main"|"init"|"reit"), from_grade, to_grade, date}] (latest 3)}`
  - news `[{title, publisher, url, published_at ISO}]` (last 7 days, newest first, max 8)
  - related `[{ticker, currency, exchange, name, price, change_pct, spark: [float]}]` (max 5; Yahoo `recommendationsbysymbol`, map no suffix→USD, `.TO`→CAD/TSE, drop others; prices/spark from one batched `yf.download` of 1 month).
- Produces: in `services/outside.py`: `set_fetchers(fns: dict[str, Callable] | None)` (tests; None restores Yahoo), `get_part(session_factory, s, symbol_id, part, now) -> tuple[int, dict]` returning `(200, {status:"ok", fetched_at, data})`, `(202, {status:"loading"})` or `(200, {status:"unavailable"})`; starts at most one background thread per (symbol_id, part) on miss/expiry; the thread writes the row with its own session and commits.
- Produces: route `GET /api/stocks/{symbol_id}/outside?part=` (404 unknown symbol, 422 unknown part).
- Consensus mapping from mean: ≤1.5 Strong buy, ≤2.5 Buy, ≤3.5 Hold, ≤4.5 Sell, else Strong sell.

- [ ] **Step 1: Write failing tests** — `test_outside_miss_returns_loading_then_data` (fake fetcher; first call 202; after the thread finishes, 200 with data and `fetched_at`); `test_outside_ttl_expiry_refetches` (freeze clock past TTL → 202 again, old row kept until replaced); `test_outside_failure_unavailable` (fetcher raises → 200 `{status:"unavailable"}` and row `ok=False`; retried after TTL); `test_single_inflight` (two calls during a slow fetch start one thread); `test_outside_partial_payloads` (analysts with missing buckets → zeros; related ticker `ABC.L` dropped; news empty → `[]`); `test_consensus_mapping` (1.4→"Strong buy", 2.0→"Buy", 3.6→"Sell"); route 404/422.
- [ ] **Step 2: Run** `cd backend && .uv/bin/uv run pytest tests/test_outside.py tests/api/test_stocks_api.py -q` — expect FAIL (module missing).
- [ ] **Step 3: Implement** migration 0017 (table `outside_cache`), model, fetchers (yfinance `Ticker.info`, `recommendations_summary`, `upgrades_downgrades`, `analyst_price_targets`, `get_news`; related via `requests` to `https://query2.finance.yahoo.com/v6/finance/recommendationsbysymbol/<sym>` using yfinance's session if available, else plain HTTPS with a 10 s timeout), service and route.
- [ ] **Step 4: Run** the tests and the full backend suite + ruff — expect PASS.
- [ ] **Step 5: Commit** `feat(stocks): outside data cache with Yahoo company, analysts, news, related`.

### Task 2: Extended-hours quote

**Files:**
- Modify: `backend/invstr/services/quotes.py`
- Test: `backend/tests/test_quotes.py`

**Interfaces:**
- Produces: `quote(...)` result gains `extended: {kind: "PRE"|"POST", price: str, change: str, change_pct: float, at: ISO} | None`, `market_state: "PRE"|"REGULAR"|"POST"|"CLOSED"|None`, and `close_at` (ISO of the last regular close's day). `change` is measured from the last regular close.
- Produces: `set_extended_fetcher(fn: Callable[[Symbol], dict | None] | None)` (tests); default reads yfinance `Ticker.info` (`marketState`, `preMarketPrice`, `preMarketTime`, `postMarketPrice`, `postMarketTime`). Cached 60 s per symbol with the existing lock.
- Rules: `currency == "CAD"` → `extended = None`, `market_state` from local `market_open`. Yahoo `marketState` (PRE/PREPRE→PRE, POST/POSTPOST→POST, REGULAR, CLOSED) wins when available; on failure fall back to local `market_open` and `extended=None`.

- [ ] **Step 1: Failing tests** — `test_extended_post` (state POST, post price 150.12, close 149.30 → kind POST, change "0.82", change_pct 0.55); `test_extended_pre`; `test_extended_none_when_closed`; `test_extended_none_for_cad`; `test_extended_missing_fields` (POST state but no price → None, no error); `test_extended_fetch_failure_falls_back`.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/test_quotes.py -q` — FAIL.
- [ ] **Step 3: Implement** in `quotes.py`.
- [ ] **Step 4: Run** quotes tests + full suite — PASS.
- [ ] **Step 5: Commit** `feat(quotes): pre-market and after-hours price from Yahoo`.

### Task 3: Bars and key numbers

**Files:**
- Create: `backend/invstr/services/stock_page.py`
- Modify: `backend/invstr/api/routes_stocks.py`
- Test: `backend/tests/test_stock_page.py`, `backend/tests/api/test_stocks_api.py`

**Interfaces:**
- Produces: `RANGES = {"1W": 7, "1M": 31, "3M": 92, "1Y": 366, "5Y": 1827, "ALL": None}` (calendar days back from the latest bar).
- Produces: `bars_for(s, symbol_id: int, range_: str, now: datetime) -> dict` → `{range, bars: [{t, open, high, low, close, volume, session?}], marks: [{t, kind: "up"|"down", label}], available: [range...]}`. Daily bars adjusted: factor `adj_close/close` applied to open/high/low, close = adj_close. `1D`: today's minute bars (stored `IntradayBar` if any, else the quotes on-demand Yahoo minute fetch with pre/post included) with `session` "PRE"|"REGULAR"|"POST"; `1D` absent from `available` when no minute data. `available` lists ranges the stored history covers (a range is covered when the first bar is on or before the range start, `ALL` always if ≥2 bars). Marks: owner trades (non-REPLAY accounts) in the window, label "Buy 12 sh at US$118.40 · <account>".
- Produces: `key_numbers(s, symbol_id, today: date) -> dict` → `{open, prev_close, day_low, day_high, low_52w, high_52w, pos_52w (0–1), volume, avg_volume_20, volume_ratio, sma50, sma200, rsi14, volatility20, above_sma50, above_sma200}`; raw values for open/day range/volume (latest bar), adjusted for 52-week, SMA, RSI, volatility (existing `indicators.py`); any value needing more history than stored → None.
- Route: `GET /api/stocks/{symbol_id}/bars?range=` (422 unknown range).

- [ ] **Step 1: Failing tests** — `test_adjusted_ohlc` (close 100, adj 50 → open/high/low halved); `test_ranges_available` (300 bars → 1W,1M,3M,ALL but not 1Y/5Y); `test_key_numbers` on a fixture series (52-week low/high, avg volume 20, ratio, RSI/SMA match `indicators.py`); `test_key_numbers_short_history` (10 bars → sma200/low_52w None, no error); `test_marks_exclude_replay`; `test_1d_sessions` (fake minute fetcher with pre/regular/post bars).
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** + full suite — PASS.
- [ ] **Step 5: Commit** `feat(stocks): bars with adjusted OHLC, ranges, trade marks and key numbers`.

### Task 4: Buy-side rule checks

**Files:**
- Modify: `backend/invstr/engine/signals.py`
- Test: `backend/tests/test_signals_checks.py` (create if absent; else extend the existing sell_checks tests)

**Interfaces:**
- Consumes: `strategy/rules.py` (`condition_mask`, `operand_series`, `buy_mask`), the same frame builder `sell_checks` uses.
- Produces: `buy_checks(s, symbol_id: int, strategy_ids: list[int], today: date) -> list[dict]` → per strategy `{strategy_id, strategy, kind: "rule", conditions: [{text, value, met}], all_met: bool}` or `{strategy_id, strategy, kind: "no_data"}`; evaluated on the latest stored bar on or before `today`, all `buy_all` conditions listed. DAY-kind strategies → `{kind: "rules_only", text}` (rule text from `dayStrategyText`'s backend equivalent `day/text.py` if present, else the definition summary).

- [ ] **Step 1: Failing tests** — `test_buy_checks_values` (RSI 14 < 30 with RSI 37.4 → met False, value "37.4"); `test_buy_checks_all_met`; `test_buy_checks_no_data`; `test_buy_checks_day_strategy_rules_only`.
- [ ] **Step 2–4:** run (FAIL) → implement → run + full suite (PASS).
- [ ] **Step 5: Commit** `feat(signals): buy-side rule checks for one stock`.

### Task 5: Stock summary and history endpoints

**Files:**
- Modify: `backend/invstr/services/stock_page.py`, `backend/invstr/api/routes_stocks.py`
- Test: `backend/tests/api/test_stocks_api.py`

**Interfaces:**
- Consumes: Task 2 `quote`, Task 3 `key_numbers`, Task 4 `buy_checks`, existing `engine.signals.sell_checks`, `services.scan_view` (today's picks), plans service, research latest.
- Produces: `GET /api/stocks/{symbol_id}?account_id=&all_strategies=0|1` →
  `{symbol: {id, ticker, name, exchange, currency, yahoo}, quote, key_numbers, watchlists: [{id, name, member}], scan_markets: [..], account: {id, kind}, positions: [position views like the dashboard's for this symbol in the account], held_elsewhere: [{account_id, account_name, shares}], plan: {id, max_value_cad, room_cad, exit_price, next_step} | null, strategies: [{strategy_id, strategy, assigned, signal: {side, indicator_value, fundable, unfundable_reason} | null, check: <buy_checks item>}], hints: {signal: "BUY"|"SELL"|null, held: bool, stance: str|null, earnings_in_days: int|null, news_24h: int|null}}`. `hints.stance/earnings/news` read only from existing rows/cache (never trigger fetches). Latest OK run defines "signal". 404 unknown symbol/account; REPLAY account id → 404.
- Produces: `GET /api/stocks/{symbol_id}/history` → `{rows: [{at, account_id, account_name, kind: "BUY"|"SELL"|"IMPORT", shares, price, amount, currency}], replays: [{replay_id, name, months, trades, return_pct}]}`, non-REPLAY ledger only, newest first, max 100 rows.

- [ ] **Step 1: Failing tests** — `test_stock_summary_shape`; `test_held_elsewhere`; `test_signal_hint_from_latest_ok_run` (replay signal ignored); `test_assigned_vs_all_strategies`; `test_unknown_symbol_404`, `test_replay_account_404`; `test_history_across_accounts_excludes_replay`; `test_history_replay_summaries`.
- [ ] **Step 2–4:** FAIL → implement → PASS (+ full suite, ruff).
- [ ] **Step 5: Commit** `feat(stocks): stock summary and history endpoints`.

### Task 6: Page shell, header, price block, key numbers

**Files:**
- Create: `frontend/src/pages/StockPage.tsx`, `frontend/src/components/stock/StockHeader.tsx`, `PriceBlock.tsx`, `KeyNumbers.tsx`
- Modify: `frontend/src/App.tsx` (route `/stocks/:symbolId`), `frontend/src/api.ts` (types `StockSummary`, `StockBars`, `StockHistory`, `OutsidePart<T>`; `getStock(id, accountId, all)`, `getStockBars(id, range)`, `getStockHistory(id)`, `getStockOutside(id, part)`), `frontend/src/ledger.css`
- Test: `frontend/src/pages/StockPage.test.tsx`

**Interfaces:**
- Consumes: Task 5 endpoint; Shell's resolved account via `getLastAccount()`/accounts query (same resolution as Shell).
- Produces: `PriceBlock({quote, currency})` rendering the four states: live ("Live · HH:MM"), POST/PRE second line ("After hours · HH:MM" / "Pre-market · HH:MM" with change from close), closed ("At close · 16:00" + date when not today), CAD close only. Quote refetched every 15 s while `market_state` is REGULAR, PRE or POST.
- Header actions: Buy (OrderTicket; BracketTicket on DAY accounts), Sell when `positions.length`, Watchlists checkbox menu (existing add/remove item endpoints), ⋯ (Copy research request via existing `copyRequest`, Replay a strategy on it → `/replays?new=1`, Open on Yahoo Finance → `https://finance.yahoo.com/quote/<symbol.yahoo>`).

- [ ] **Step 1: Failing tests** — renders ticker, tags and name; price states with fake timers/quote fixtures (live, POST "+US$0.82 (+0.55%) After hours", PRE, closed with date, CAD no extended line); Sell hidden when not held; Watchlists menu toggles membership; ⋯ Yahoo link href and target; unknown id shows the error notice with "Back to Home"; key numbers show "—" for nulls.
- [ ] **Step 2–4:** FAIL → implement → PASS (+ full suite, build).
- [ ] **Step 5: Commit** `feat(stock-page): header, price with extended hours, key numbers`.

### Task 7: Chart (Line / Candles, volume, marks, ranges)

**Files:**
- Create: `frontend/src/components/stock/StockChart.tsx`, `frontend/src/components/CandleChart.tsx` (shares tick/axis helpers exported from `LineChart.tsx`: export `niceTicks` and the x-tick helper)
- Modify: `frontend/src/components/LineChart.tsx` (exports only), `frontend/src/ledger.css`
- Test: `frontend/src/components/stock/StockChart.test.tsx`, `frontend/src/components/CandleChart.test.tsx`

**Interfaces:**
- Consumes: Task 3 bars endpoint.
- Produces: `StockChart({symbolId, currency})` with `Seg` "Chart style" (Line/Candles) and `Range` limited to `available` (others disabled), volume bars, trade marks; readout shows date, O/H/L/C ("adjusted"), volume; 1D shades PRE/POST sessions. Remembers `invstr.stockChart`. Line coloured by period sign (existing rule).
- Produces: `CandleChart({bars, yFormat, label, height})` — up candles `--up`, down `--down`, wicks; keyboard readout like LineChart.

- [ ] **Step 1: Failing tests** — candle colours by open/close; disabled ranges from `available`; style/range persisted and restored; readout text includes "O", "H", "L", "C"; 1D session shading rendered when PRE/POST bars present; empty bars → "Getting price history…".
- [ ] **Step 2–4:** FAIL → implement → PASS (+ full suite, build).
- [ ] **Step 5: Commit** `feat(stock-page): line and candle chart with volume and trade marks`.

### Task 8: Tabs and the For you tab

**Files:**
- Create: `frontend/src/components/stock/StockTabs.tsx`, `ForYouTab.tsx`
- Modify: `frontend/src/pages/StockPage.tsx`
- Test: `frontend/src/components/stock/ForYouTab.test.tsx`, `StockPage.test.tsx`

**Interfaces:**
- Consumes: Task 5 summary (`positions`, `held_elsewhere`, `plan`, `strategies`, `hints`), Task 5 history; existing `HoldingsList` row pattern (reuse `Row` + `OverflowMenu`: Sell, Edit stop, Plan), `PlanEditor`, `OrderTicket`.
- Produces: `StockTabs({hints, value, onChange})` with labels/hints per spec ("For you" + Buy signal/Sell signal/Held tag; "Market · <consensus> · N news"; "Research · <stance>|none yet"; "Company · earnings in N days" when ≤14). Selected: `invstr.stockTab` if present else "for-you".
- For you: position rows (current account) + "All accounts" toggle (adds compact rows from `held_elsewhere`: account name and shares, each linking to that account's Home holding); held-elsewhere notice with "Switch to that account" (calls `setLastAccount(id)` and navigates to the same URL); plan summary row with "Open plan"; strategies list (assigned first; "Show all strategies" sets `all_strategies=1`); each strategy row: signal tag(s) or conditions "needs RSI 14 < 30, now 37.4" (met ones marked ✓); history list (Task 5 history rows + replay rows linking `/replays/<id>`). DAY account: position, today's trades in this stock, rules text only.

- [ ] **Step 1: Failing tests** — tab memory (choose Market, remount → Market); hint labels from fixture; held-elsewhere notice + switch writes last account; strategy condition text exact ("needs RSI 14 < 30, now 37.4"); Show all strategies refetches with all=1; plan row opens PlanEditor; DAY account shows rules only.
- [ ] **Step 2–4:** FAIL → implement → PASS (+ full suite, build).
- [ ] **Step 5: Commit** `feat(stock-page): tabs with hints and the For you tab`.

### Task 9: Market, Research and Company tabs

**Files:**
- Create: `frontend/src/components/stock/MarketTab.tsx`, `ResearchTab.tsx`, `CompanyTab.tsx`, `useOutside.ts`
- Test: `frontend/src/components/stock/MarketTab.test.tsx`, `CompanyTab.test.tsx`

**Interfaces:**
- Consumes: Task 1 outside endpoint; existing `ResearchNote` content and `copyRequest`.
- Produces: `useOutside<T>(symbolId, part)` → `{status: "loading"|"ok"|"unavailable", data?: T, fetchedAt?}` polling every 2 s while loading, giving up after 30 s (→ "unavailable"). Market: Analysts (consensus, stacked bar with `role="img"` and an aria-label listing counts, target range bar with "now" marker and "+N% from now", latest 3 changes with Upgrade/Downgrade tags, label "<N> analysts · Yahoo · <date>"; empty "No analyst coverage on Yahoo."), News (≤8 external links, publisher, relative time; empty "No recent headlines."), Related (≤5 cards linking `/stocks/<id>` via upsert on click — `upsertSymbol({ticker, currency, exchange})` then navigate; spark with existing `Spark`; hidden when empty). Research tab: existing note panel inline. Company tab: fields, description clamped 4 lines with "More", website link; empty copy from spec.

- [ ] **Step 1: Failing tests** — loading skeleton then data; unavailable after 30 s hides Related; analyst bar aria-label "Ratings: 22 strong buy, 26 buy, 5 hold, 1 sell, 0 strong sell"; target "+44% from now" from mean 215 and price 149.30; news link attributes; related card click upserts and navigates; company empty copy.
- [ ] **Step 2–4:** FAIL → implement → PASS (+ full suite, build).
- [ ] **Step 5: Commit** `feat(stock-page): market, research and company tabs`.

### Task 10: Ways in — View in search, unstored stocks, ticker links

**Files:**
- Modify: `frontend/src/components/StockSearch.tsx` (optional `secondary?: {label: string; onPick(ref): void}` rendered before the primary action), `frontend/src/pages/InvestingHome.tsx`, `components/BuySearch.tsx`, `pages/Watchlists.tsx`, `components/SignalList.tsx`, `components/HoldingsList.tsx`, `components/PlanCard.tsx`, `components/ScanStrip.tsx`, `components/ScanPicks.tsx`, `components/day/DayPositions.tsx`, `components/day/DayTrades.tsx`, `pages/AllAccounts.tsx`, `pages/Activity.tsx`, `components/replays/trades/TradesTable.tsx`, `components/OrderTicket.tsx` (title)
- Create: `frontend/src/components/TickerLink.tsx` (`TickerLink({symbolId, ticker})` → `Link` to `/stocks/<id>`, stops propagation)
- Test: each touched component's test file gains one link assertion; `frontend/src/components/StockSearch.test.tsx`; `frontend/src/pages/StockPage.test.tsx`

**Interfaces:**
- Search: Home header, Buy drawer and Watchlists get `secondary={{label:"View", onPick: ref => upsert then navigate(`/stocks/${id}`)}}`; Enter/name click opens the page (primary button unchanged). Import/resolve searches unchanged.
- Unstored flow: the page shows the quote and "Getting price history…" in the chart while `bars` is empty, refetching the bars every 5 s for at most 2 min, then "Price history isn't available yet."
- Ticker links never nest inside a button: where the ticker sits in a `Row` `onOpen` button, render `TickerLink` in the row's title area outside the button (Row gets an optional `titleAction?: ReactNode` slot) or add a "View" item to the row's ⋯ menu — pick per site, valid HTML required (test: no `a` inside `button`).

- [ ] **Step 1: Failing tests** — StockSearch secondary action renders "View" and Enter on name triggers it; Home search "View" navigates to `/stocks/<id>`; one link test per listed site (`getByRole("link", {name: "NVDA"})` href `/stocks/7`); `document.querySelector("button a")` is null on Home/AllAccounts/Watchlists renders; unstored stock waits for history then shows the note after 2 min (fake timers).
- [ ] **Step 2–4:** FAIL → implement → PASS (+ full suite, build).
- [ ] **Step 5: Commit** `feat(stock-page): View from search and ticker links across the app`.

### Task 11: Phone layout, docs, browser check

**Files:**
- Modify: `frontend/src/pages/StockPage.tsx`, `frontend/src/ledger.css`, `CLAUDE.md`
- Test: `frontend/src/pages/StockPage.test.tsx`

- [ ] **Step 1: Failing test** — under 700px (matchMedia stub) a bottom bar holds Buy (and Sell when held); tabs container has horizontal overflow class.
- [ ] **Step 2–4:** FAIL → implement (bar fixed to the bottom with `env(safe-area-inset-bottom)`, sections stack, tabs scroll sideways) → PASS (+ full suite, build).
- [ ] **Step 5:** Add a CLAUDE.md Architecture bullet "Stock page (`/stocks/:id`, `pages/StockPage.tsx`, `components/stock/`, `services/stock_page.py`, `services/outside.py` + `outside_cache` migration 0017, `api/routes_stocks.py`): summary + tabs; Yahoo-only outside data cached (company/analysts/related 24 h, news 30 min), extended-hours quote in `services/quotes.py`; spec `docs/superpowers/specs/2026-11-26-invstr-stock-page-design.md`."
- [ ] **Step 6:** Browser check (dev servers per CLAUDE.md) at 1440px and 400px, light and dark: NVDA page all tabs, a TSX stock, an unstored search result, a DAY account; fix what's off.
- [ ] **Step 7: Commit** `feat(stock-page): phone layout and docs`.
