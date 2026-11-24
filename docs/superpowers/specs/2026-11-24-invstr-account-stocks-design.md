# invstr: accounts choose their stocks (watchlists + morning scan) — design

Status: drafted 2026-11-24 from a conversation with the owner; mockups approved
(`.superpowers/brainstorm/4616-1795548499/content/account-stocks.html` and `stocks-choice.html`,
local, git-ignored). Replaces strategy watchlists. Builds on the day-trading design (morning
scan), the investment replays design and the Replays page designs of 2026-11-23/24.

## 1. Intent
The owner found the replay form's "Stocks to replay" confusing (unclear what "the strategy's
stocks" means; radio buttons off-style). Talking it through, they decided:
- a strategy is **only rules**: "Strategy should not have any watchlist associated with it";
- **each account** chooses which stocks it can buy: "select or deselect one or more watchlists
  for an account, but it should do morning scan as well, option for each account" — for live
  trading, investing and day accounts alike ("live trading as well");
- the replay form offers **Morning scan, Watchlists (multi-select with select all), Broader
  list**, for both investment and day replays.

## 2. Goals, non-goals, anti-goals
Goals
- Account setting "Stocks it can buy": Watchlists (any subset, "Select all") and Morning scan
  (on/off, markets US/Canada, picks a day per market), for INVESTING and DAY accounts.
- Strategies lose their watchlists everywhere (model, API, UI, MCP, docs).
- Investing accounts can buy morning-scan picks in live trading (daily run).
- Replay form: three tickable cards (Watchlists, Morning scan, Broader list) with counts,
  ticker previews and a summary line, prefilled from "Settings from".

Non-goals
- Changing the scan's ranking, sources or timing; changing sell rules (holdings are always
  managed by their strategy's rules whatever the account's stocks).
- Per-strategy stock choices within one account.

Anti-goals
- An account silently buying stocks outside what it shows as its stocks.
- Losing what existing accounts trade today when the migration runs.
- Look-ahead in replays: a replayed day's scan picks use only prices up to that day's open
  window, as day replays' ranking does today.

## 3. The account setting
Fields on `Account` (migration 0014): `watchlists_all` (bool: "Select all" — every watchlist,
including ones created later), `watchlist_ids` (JSON list, used when not `watchlists_all`; empty =
none), `scan_on` (bool), `scan_markets` (JSON list of "US"/"CA"), `scan_top_n` (int 1–50, default
10). *(Claude's calls: "Select all" is a mode so new watchlists are included, as "no watchlist =
all" did for strategies; names and default.)*
- **Stocks an account can buy on day d** = symbols on its ticked watchlists ∪ (if `scan_on`)
  the top `scan_top_n` picks per market in `scan_markets` from day d's stored morning scan
  (`DayScan`), by rank.
- UI (Accounts page, account settings, above risk and fees): heading "Stocks it can buy",
  sub-line "Its strategies look for buys only in these stocks. Holdings are always sold by the
  rules, whatever is ticked here."; two cards — **Watchlists** (dropdown of checkboxes with
  "Select all" first and each list's stock count; count and ticker preview) and **Morning scan**
  (markets, picks a day per market, "Today: …" preview of today's picks if any); summary
  "This account can buy from N watchlist stocks + up to M scan picks a day" and the strategies
  on the account. Saved like the other account settings.
- New accounts ("Test this strategy", new account, imports): all watchlists ticked, scan off
  for INVESTING, scan on (US) for DAY. *(Claude's call.)*
- MCP: `get_account`/`list_accounts` show the setting; a write tool to change it is **not**
  added this round (Claude can propose; the owner changes it in the app). *(Claude's call.)*

## 4. Live trading
- **Signals** stay global per strategy and stock. Buy signals for a strategy are generated for
  the union of the stocks of every account it's assigned to (day d's set, above). Signals no
  longer use strategy watchlists.
- **Automatic trading** (investing): an account acts only on buy signals for stocks in its own
  set for that day; sells unchanged. The Signals page and manual orders are unchanged (the owner
  may still buy anything by hand).
- **Morning scan for investing accounts**: the scan runs on a market day when any active account
  (INVESTING or DAY) with `scan_on` needs that market (today only DAY strategies trigger it).
  The daily run uses the day's stored picks. If no picks were stored for a day (app down during
  the morning, source unavailable), that day's set is the watchlists only, and the run message
  says so. Scan picks without stored daily bars are fetched like any new symbol before signals
  (backfill path), so the daily run can evaluate them that day. *(Claude's calls.)*
- **Day accounts**: what a day account watches = its set (watchlists ∪ its scan picks), plus its
  open positions and pending day orders (as now). Day strategy definitions keep `markets` (which
  markets the rules trade) but lose `use_scan` and `top_n`, which become the account's.
- Day strategies on one account now share the account's scan picks (the largest top N on
  migration); each day strategy's `markets` still filters which picks it trades. A day strategy
  that didn't scan now also sees the account's picks if the account scans — accepted with the
  owner's "account replaces the strategy's watchlists". *(Claude's call.)*
- Fresh prices for scan picks: on a day an investing account scans, that day's picks join the
  daily run's fetch set (`_day_symbols`), so a stock picked again months later is evaluated on
  current history; past picks are not refreshed every day. *(Claude's call.)*
- Reruns of earlier days (`catch_up` retries, missed days) use the account's current setting;
  settings are not kept by date. *(Claude's call.)*
- Strategy rule locking is unaffected (watchlists were never part of the rules).

## 5. Migration (0014)
- INVESTING accounts: `watchlist_ids` = union of the watchlists of the strategies assigned to it;
  `watchlists_all` = true if any assigned strategy had none ("all watchlists") or it has no
  strategies.
- DAY accounts: `watchlist_ids` = union of the lists their day strategies actually had (an empty
  list meant **none** for day strategies, so it adds nothing); `watchlists_all` false.
  *(Claude's call, keeping what each account trades today.)*
- DAY accounts: `scan_on` = any assigned day strategy had `use_scan`; `scan_markets` = union of
  those strategies' markets; `scan_top_n` = the largest `top_n` among them (default 20 as now).
  INVESTING accounts: `scan_on` false, markets ["US","CA"], top N 10.
- Day strategy definitions: drop `use_scan` and `top_n` keys; `strategies.watchlist_ids` dropped.
- Downgrade restores the strategy column empty and the def keys from the account values where
  possible (best effort). REPLAY accounts keep whatever their replay stored.

## 6. Replays
"Stocks to replay" becomes three tickable cards (any combination; Broader list already includes
the others):
- **Watchlists** — dropdown with "Select all"; count and preview. Fixed for the whole replay.
- **Morning scan** — markets and picks a day; each replayed day adds that day's picks, rebuilt
  from past prices over the S&P 500 + TSX 60 + past live picks (the ranking day replays use now:
  daily ranking prices in `day_daily_bars`). For investment replays the picks of day d are
  tradable from d's close (signals at d's close fill at d+1's open), like live.
- **Broader list** — S&P 500 + TSX 60 plus the ticked watchlists (or all watchlists).
- Cost: ticking Morning scan fetches the same price pool as Broader list (the ranking needs it),
  so it shows the same "takes longer" note and reuses the broader fetch path. *(Claude's call.)*
- Prefill: from "Settings from" account's setting; without one, all watchlists ticked, scan off
  (investing) / on with US (day), broader off.
- Summary line "The replay can buy from N watchlist stocks + up to M scan picks a day" (or "about
  N stocks" for broader). The "much longer" warning stays for day replays with Broader list.
- Stored on the replay: chosen watchlist ids, scan on/markets/top N, broader flag (replace the
  `stocks` STRATEGY|BROADER field; existing rows map STRATEGY → their stored stock ids as
  watchlists-equivalent, BROADER → broader). Buy-and-hold is over the watchlist + broader stocks
  (not the daily scan picks, which change). *(Claude's call.)*
- MCP `start_replay`: replaces `stocks` with `watchlist_ids`, `scan`, `scan_markets`,
  `scan_top_n`, `broader`.

## 7. Constraints
- CLAUDE.md applies; Alembic migration 0014 with tests (upgrade maps old data; downgrade best
  effort); REPLAY accounts stay hidden; one replay at a time; IBKR client ids unchanged.
- App look: cards, checkbox dropdown in the app's style (no native multi-select), copy in
  sentence case.
- Update CLAUDE.md (strategies, day trading, replays sections), docs/day-trading.md,
  docs/replays.md, docs/claude-desktop.md.

## 8. Left to the builder
Component split; where "day d's set" is computed (a shared helper used by signals, auto trade,
day live and replays); exact scan-pick ranking reuse for investment replays; API shapes.
