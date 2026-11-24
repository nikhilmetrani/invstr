# Accounts choose their stocks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- Strategies become rules only.
- Each account chooses the stocks it can buy: ticked watchlists or "Select all", plus an optional morning scan. This drives live trading for both investing and day accounts.
- Replays offer Watchlists, Morning scan and Broader list as cards you can tick together.

**Architecture:**
- **Data:** migration 0014 moves the stock choice from `strategies` to `accounts` and drops the day definitions' `use_scan` and `top_n`.
- **One shared helper:** `invstr/account_stocks.py` gives an account's stocks for a day (its watchlists plus that day's stored scan picks). Signals, automatic trading, the day live loop, the scan trigger and the daily fetch all use it.
- **Replays:** they store their own choice (watchlist ids or all, scan settings, broader). Morning scan in a replay ranks each day from daily prices, the way day replays rank today.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, pytest; React 19, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-24-invstr-account-stocks-design.md`. Mockups (local): `.superpowers/brainstorm/4616-1795548499/content/account-stocks.html`, `stocks-choice.html`.

## Global Constraints

- Everything in CLAUDE.md applies:
  - Decimal money; engine functions flush and callers commit;
  - REPLAY accounts stay hidden; one replay at a time;
  - IBKR stays read-only, and the app never places real orders;
  - IBKR client ids are unchanged.
- The next migration is `0014`. Its upgrade maps existing data per spec §5; its downgrade is best effort.
- Exact copy:
  - section "Stocks it can buy", with the sub-line "Its strategies look for buys only in these stocks. Holdings are always sold by the rules, whatever is ticked here.";
  - cards "Watchlists", "Morning scan", "Broader list";
  - "Select all";
  - account summary "This account can buy from N watchlist stocks + up to M scan picks a day";
  - replay summary "The replay can buy from N watchlist stocks + up to M scan picks a day";
  - replay heading "Stocks to replay".
- Use the app's look: cards with a checkbox mark, a checkbox dropdown in the app's style (no native `<select multiple>`), and sentence case.
- Never commit `docker-compose.yml`; use `git add <paths>`. Commit trailer per your attribution instructions.
- Commands:
  - backend `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`;
  - frontend `cd frontend && npm test -- --run`, `npx tsc --noEmit` and `npm run build`.

## Review Focus

1. **Migration keeps what each account trades.**
   - An investing account whose strategy had no watchlists gets `watchlists_all = true`.
   - A day account whose scan-only strategy had no watchlists gets an empty list and `scan_on` true.
   - Tests in Task 1.
2. **No scan picks stored for a day** (app down, source unavailable). An investing account with scan on buys from its watchlists only, and the run message says so. Test in Task 2.
3. **A new watchlist created after "Select all".** The account includes it with no change. Test in Task 1.
4. **A scan pick with no stored bars.** It gets bars before signals run that day, so it can be bought that day. Test in Task 2.
5. **Old replays** (`stocks` STRATEGY or BROADER) still open and run again. They map to the new fields. Test in Task 4.

---

### Task 1: Account stock setting, migration, shared helper, API

**Files:**
- Create: `backend/alembic/versions/0014_account_stocks.py`, `backend/invstr/account_stocks.py`
- Modify: `backend/invstr/models.py`:
  - `Account` gains `watchlists_all` (Boolean, default false), `watchlist_ids` (JSON, default `[]`), `scan_on` (Boolean, default false), `scan_markets` (JSON, default `["US","CA"]`) and `scan_top_n` (Integer, default 10);
  - remove `Strategy.watchlist_ids`.
- Modify: `backend/invstr/accounts.py` (create and update accept the fields, with the spec §3 defaults for new accounts by kind), the account routes and schemas, `services` account views, and MCP `get_account`/`list_accounts` (show the setting)
- Test: `backend/tests/test_migration_0014.py`, `backend/tests/test_account_stocks.py`, account API tests

**Interfaces:**
- `account_stocks.watchlist_symbols(s, acc: Account) -> set[int]` returns every watchlist's items when `watchlists_all`, else the items of `watchlist_ids`.
- `account_stocks.scan_symbols(s, acc, day: date) -> set[int]` returns, when `scan_on`, the top `scan_top_n` by rank per market in `scan_markets` from `DayScan` rows of `day`; otherwise the empty set.
- `account_stocks.stocks_for(s, acc, day) -> set[int]` is the union of the two.
- `account_stocks.scan_stored(s, day, markets) -> bool` says whether picks exist for that day.
- `PATCH /api/accounts/{id}` accepts `watchlists_all`, `watchlist_ids` (validated as existing ids), `scan_on`, `scan_markets` (non-empty subset of US/CA when `scan_on`) and `scan_top_n` (1–50). Account JSON returns them.

- [ ] **Step 1: Write failing tests:**
  - migration upgrade, on a DB at 0013 seeded with strategies and accounts:
    - an investing account with a strategy on [1,2] gets `watchlist_ids [1,2]`;
    - an investing account with a strategy on [] gets `watchlists_all True`;
    - a day account with a scan strategy (markets US, top_n 15) and lists [] gets `scan_on True`, `["US"]`, 15, `watchlist_ids []` and `watchlists_all False`;
    - day definitions lose `use_scan` and `top_n`;
    - the `strategies.watchlist_ids` column is gone;
  - migration downgrade runs;
  - `stocks_for`:
    - unions the watchlists and the top-N scan picks per market;
    - with "all", it includes a watchlist created later;
    - with scan off, it gives no picks;
  - API: PATCH validation (unknown watchlist gives 422; scan on with no markets gives 422); new accounts get the defaults by kind.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. Don't touch strategy code yet beyond removing the model column. If removing it breaks imports in the same commit, use a minimal shim that Task 2 removes, and note it in your report.
- [ ] **Step 4:** Run the full backend suite and ruff. Commit with `feat(accounts): accounts choose their stocks (model, migration, API)`.

---

### Task 2: Live trading uses the account's stocks; strategies lose watchlists

**Files:**
- Modify: `backend/invstr/strategies.py` (remove `watchlist_ids`, `_clean_watchlists`, `scanned_symbol_ids`), `backend/invstr/api/routes_strategies.py`, `backend/invstr/api/schemas.py`, `backend/invstr/services/strategies.py` (cards: per account "N stocks" plus "+ scan"), `backend/invstr/api/routes_watchlists.py`, and the MCP strategy tools in `mcp/write_tools.py` and `read_tools.py` (drop `watchlist_ids`)
- Modify: `backend/invstr/engine/signals.py`: the buy candidates for a strategy on day d = the union of `stocks_for(acc, d)` over the non-REPLAY accounts it's assigned to.
- Modify: `backend/invstr/paper/autotrade.py`: `auto_trade` and `trade_signals` skip buy signals for stocks not in `stocks_for(acc, d)`. Replay accounts pass their own set (Task 4).
- Modify: `backend/invstr/engine/daily_run.py`:
  - `_day_symbols` adds the day's picks for scan-on investing accounts;
  - before signals, picks with no stored bars are fetched through the existing backfill path;
  - the run message notes "No morning scan stored for <day>; watchlists only" when an investing account has scan on and no picks are stored.
- Modify: `backend/invstr/day/scan.py` and `day/live.py`:
  - `needed_markets` counts any active non-REPLAY account with `scan_on` (INVESTING or DAY);
  - what a day account watches = `stocks_for(acc, day)` ∩ its strategies' markets, plus open positions and pending day orders;
  - remove `watchlist_symbols(st)` and the strategy `top_n` use.
- Modify: `backend/invstr/day/rules.py` (`DayStrategyDef` drops `use_scan` and `top_n`; ignore those keys on load for safety), `day/engine.py` (the context lists per account), `day/library.py`
- Test: update the tests that use strategy watchlists or `use_scan`/`top_n`, and add new ones.

**Interfaces:** consumes `account_stocks.*` from Task 1.

- [ ] **Step 1: Write failing tests:**
  - signals: a strategy on two accounts with different watchlists gets candidates from both;
  - auto trade: an account doesn't buy a signal outside its set, but still sells its holdings;
  - daily run:
    - an investing account with scan on buys a scan pick that has no prior bars (bars fetched first);
    - no stored scan gives watchlists only, with the message;
  - scan: `needed_markets` includes a market needed only by an investing account;
  - day live: a day account watches its set ∩ markets;
  - strategies API and MCP: create and update without `watchlist_ids` (a sent `watchlist_ids` is a 422 or ignored, your choice, tested).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement and update the existing tests.
- [ ] **Step 4:** Run the full backend suite and ruff. Commit with `feat(trading): accounts' stocks drive signals, auto trading and the scan`.

---

### Task 3: Account settings UI; strategy forms without watchlists

**Files:**
- Create: `frontend/src/components/StocksSetting.tsx` (the two cards, reused by the replay form) and `frontend/src/components/WatchlistPicker.tsx` (a checkbox dropdown with "Select all" and per-list counts), with tests
- Modify:
  - `frontend/src/pages/Accounts.tsx` (the "Stocks it can buy" section in account settings, above risk and fees, saved with the account; the summary line and the account's strategies);
  - `frontend/src/api.ts` (Account fields; strategy types lose `watchlist_ids`; day definition loses `use_scan`/`top_n`);
  - `frontend/src/pages/Strategies.tsx` and the strategy form (remove the stocks picker; cards list accounts with "N stocks" / "+ scan");
  - `frontend/src/components/DayStrategyForm.tsx` and `dayStrategyText.ts` (remove scan and top-N fields).

**Interfaces:**
- `WatchlistPicker({ lists, all, ids, onChange }: { lists: Watchlist[]; all: boolean; ids: number[]; onChange(v: {all: boolean; ids: number[]}): void })`. Its button text lists the ticked list names, "All watchlists", or "None". It closes on outside click and Escape and is keyboard operable.
- `StocksSetting({ value, onChange, lists, todayPicks?, showBroader?, kind })`, where `value = {watchlists_all, watchlist_ids, scan_on, scan_markets, scan_top_n, broader?}`. It renders the cards and the summary line with counts. A union count of watchlist stocks comes from the lists' items, de-duplicated by symbol id.

- [ ] **Step 1: Write failing tests:**
  - the picker:
    - "Select all" ticks all, and unticking one leaves all-mode with the rest ticked;
    - the counts show;
    - Escape closes it;
  - `StocksSetting`: the summary text with de-duplicated counts; turning the scan off hides the markets and picks fields;
  - Accounts: saving sends the PATCH body with the five fields;
  - Strategies: no stocks picker in the investing or day form; the card shows "Accounts: X (24 stocks + scan)".
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the full frontend tests, `tsc` and `build`. Commit with `feat(ui): account stocks setting; strategies without watchlists`.

---

### Task 4: Replays use the new stock choice

**Files:**
- Modify:
  - `backend/invstr/models.py` (`DayReplay`: `watchlists_all`, `watchlist_ids` JSON, `scan_on`, `scan_markets` JSON, `scan_top_n` and `broader`; keep `stocks` for old rows) and its migration, in a second revision `0015_replay_stock_choice.py` (old rows: STRATEGY → `watchlist_ids` derived from the stored stock ids is not possible, so `watchlists_all=true`; BROADER → `broader=true`; day scan replays → `scan_on` true with their markets);
  - `backend/invstr/replays/common.py` (replace `strategy_stocks`/`starter_stocks` choice with the replay's choice);
  - `paper/replay.py`:
    - the investment replay's fixed list = watchlists (∪ broader);
    - with scan, each replayed day's picks are ranked from daily prices over S&P 500 + TSX 60 + past live picks, reusing the day replay's daily ranking (`day_daily_bars`, `replay_daily_sources`);
    - the buys of day d are limited to the fixed list ∪ d's picks;
    - buy-and-hold covers the fixed list only;
  - `day/replay.py` (the scan pool, the watchlists and the broader flag from the replay's fields);
  - `services/replays.py` and `routes_replays.py` (start body: `watchlists_all`, `watchlist_ids`, `scan_on`, `scan_markets`, `scan_top_n`, `broader`; the old `stocks` is still accepted and mapped);
  - MCP `start_replay`, with the same parameters, the preview naming them;
  - `frontend/src/api.ts` (`ReplayStart` and `ReplayRow` fields).
- Test: backend replay tests updated, plus new ones.

- [ ] **Step 1: Write failing tests:**
  - an investment replay with watchlists only buys only those;
  - with scan, day d's buys can include d's ranked picks;
  - no look-ahead: the picks of d use prices up to d only;
  - broader includes the starter list;
  - an old row with `stocks` BROADER still opens and maps;
  - the start body validation works;
  - the MCP `start_replay` preview lists the choice.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the full backend suite and ruff. Commit with `feat(replays): watchlists, morning scan and broader list for replays`.

---

### Task 5: Replay form cards and docs

**Files:**
- Modify:
  - `frontend/src/components/replays/ReplayForm.tsx` ("Stocks to replay" uses `StocksSetting` with `showBroader`; prefilled from the "Settings from" account, else all watchlists with scan off for investing or on with US for day; the summary "The replay can buy from …", or "about N stocks" with broader; the "takes longer" note for broader, or for scan on an investment replay, and for broader on a day replay without the scan);
  - the replay settings rows (`replayText.ts` `settingRows` "Stocks" shows "Tech, Banks + scan (US, 10/day)" or "Broader list");
  - the list row detail line;
  - `CLAUDE.md` (the strategies, accounts, day trading and replays bullets), `docs/day-trading.md`, `docs/replays.md` and `docs/claude-desktop.md`.
- Test: `ReplayForm.test.tsx` and `Replays.test.tsx` updated.

- [ ] **Step 1: Write failing tests:**
  - the three cards tick together;
  - the prefill comes from the settings-from account;
  - the POST body carries the six fields;
  - the summary text;
  - the "takes longer" note when broader is ticked;
  - the old radio buttons are gone.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement and update the docs.
- [ ] **Step 4:** Run the backend suite and ruff, then the frontend tests, `tsc` and `build`. Commit with `feat(replays): stocks to replay cards; docs`.
