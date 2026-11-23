# invstr: Claude Desktop connection

Date: 2026-11-23
Status: Agreed in conversation; written up for review.
First of three projects the owner raised (then day trading, then options, each brainstormed separately).

## 1. Intent

The owner wants to talk to Claude Desktop about invstr: "how are my strategies doing and what
should I change?", and have Claude make the changes after the owner approves them. News and
market research stay with what Claude Desktop already has (web search, the owner's IBKR
connector); invstr contributes what nothing else knows: the paper accounts, holdings,
strategies, strategy tests, signals, holding plans and their history.

The owner will judge it by results: **consistent losses in the paper accounts would end their
trust.** So the app keeps score on Claude: everything Claude creates or changes is labelled, and its
record is shown next to the owner's.

## 2. Goals / non-goals / anti-goals

Goals
- Claude Desktop (on the owner's Mac, same home network as the NAS) can read invstr's data and
  make changes: strategies, strategy tests, holding plans, paper orders.
- Every change is previewed in plain words, then approved by the owner, before it is saved.
- Everything Claude does is labelled "by Claude" with its one-line reason, and a Claude scorecard
  compares the results of its strategies and orders with the owner's.

Non-goals
- News, quotes and research inside invstr (Claude uses web search and the IBKR connector).
- Access from outside the home network (later, if ever).
- Real orders. **The app never places real orders**; Claude can only place paper orders.
- Chat inside the invstr web app.

Anti-goals
- **Changes the owner didn't see.** No write without a preview and an explicit approval.
- **Advice that can't be checked.** Claude's actions must be attributable and measurable.
- **invstr reachable from the internet** (the original design's rule).

## 3. Decisions

### 3.1 How it connects (Claude's call, owner agreed "home only")
- invstr's backend serves an MCP server (Model Context Protocol) at `/mcp` (streamable HTTP),
  in the same process and port as the app, using the official Python MCP SDK.
- Claude Desktop reaches it through a **local stdio bridge** configured once in
  `claude_desktop_config.json` (e.g. `npx mcp-remote http://<nas>:<port>/mcp --allow-http`),
  because Claude Desktop's "add connector by URL" goes through Anthropic's servers, which cannot
  reach a home-network-only NAS. The builder picks the bridge; the setup steps go in
  `docs/claude-desktop.md`.
- No new authentication: invstr already relies on being reachable only from the home network.
  (Claude's call; noted as a risk: any device on the network could use the tools, as it can use
  the web app today.)
- Tools follow invstr's existing rules: they call the same engine functions as the API (no
  duplicated logic), respect `RUN_LOCK` where the API does, and commit like the API routes.

### 3.2 What Claude can read (tools; names are the builder's)
- Accounts: list with value, cash, return since start; one account's settings (risk %,
  concentration, stop %, auto trading, assigned strategies).
- Holdings and history: open positions (with stops, plan link), trades with reasons and realized
  P&L, cash ledger, pending orders, value history (snapshots).
- Strategies: rules (also in plain words), watchlists, active/archived/locked, trade stats, open
  value; the comparison of test accounts (return, largest drop, win rate, …).
- Signals: today's and past signals per strategy, with whether each account bought, skipped, or
  couldn't fund them (so Claude can judge signals that weren't taken).
- Holding plans: caps, exit, steps and their status, reviews, history.
- Market data invstr already stores: daily bars and indicator values for a stock (RSI, SMAs,
  volatility, days since low…), so Claude can reason with the same numbers the rules use.
- Run status and problems.

### 3.3 What Claude can change, and how approval works (owner's decision; mechanism Claude's call)
Write tools: create / edit (unlocked rules only, same lock rules as the app) / duplicate /
pause / archive a strategy; start a strategy test (new paper account); create or edit a holding
plan (including from a template); place or cancel a **paper** order (same `OrderRequest` checks
as the ticket); add or remove watchlist stocks. Deleting accounts, strategies or plans is **not**
offered to Claude.

Two-step on every write:
1. Called without `confirm`, a write tool changes nothing and returns a **preview**: what will
   happen in plain words, with the numbers (e.g. "Buy 20 CNQ in Wealthsimple RRSP at market,
   next open; est. C$1,275 incl. commission; stop 10%; uses 3% of the account") plus any
   warnings the app would show (risk limit, plan cap, cash).
2. Called again with `confirm: true` and the same arguments, it applies. Claude Desktop's own
   per-tool approval prompt is the owner's yes. Each write also requires a short `reason` text.

### 3.4 "By Claude" and the scorecard (owner agreed)
- Strategies, strategy test accounts, orders and plan changes made through the connection are
  marked as Claude's (`created_by = "claude"` or a plan event of kind `CLAUDE`) with the `reason`.
  Positions opened by a Claude order inherit the mark.
- The web app shows a small "by Claude" tag where these appear (strategy cards, accounts list,
  Activity, plan history) with the reason on hover/tap.
- A **Claude scorecard** on the Strategies page's Compare section (and as a read tool for Claude):
  - strategies Claude created: their test accounts' return / largest drop / win rate, next to the
    owner's strategies;
  - orders Claude placed: closed trades, win rate, realized P&L (CAD), open P&L, next to the
    owner's manual orders over the same period.
- Claude can read its own record, so it can say when its earlier suggestions lost money.

## 4. Constraints

Everything in `CLAUDE.md` holds (Decimal money and shares, flush/commit rules, per-account
filtering, paper only, migrations through Alembic). The NAS image (`scripts/build-image.sh`,
linux/amd64) must still build; the MCP SDK is a normal Python dependency.

## 5. Left to the builder

Tool names and argument shapes; which bridge; exact preview wording; where the scorecard sits in
the Compare section; how much history a read tool returns by default (page it); setup doc layout.

## 6. Review answers

### Owner's decision
- **Claude may act in every account, including the Wealthsimple-linked ones** ("treat the
  Wealthsimple accounts as paper accounts and make changes there"). Consequence, stated in every
  preview for a linked account: "This account is linked to Wealthsimple; the next import replaces
  its holdings and cash." A re-import marks Claude's open positions there REPLACED (trade history is
  kept), so they leave the scorecard's open P&L but their closed trades stay counted.

### Claude's calls
1. **Attribution is per row.** New nullable `created_by` (NULL = owner, `"claude"`) and `reason`
   (text) on `strategies`, `orders` and `positions`; existing rows stay NULL. A Claude buy opens its
   **own position** (never merged into an owner's position of the same stock; positions already
   support several holdings per stock, each sold separately), so its P&L is clean. Trades belong to
   their position, so "Claude's trades" = trades on Claude positions, including stop sells and
   partial fills. Test accounts Claude starts are marked through their strategy. Plan changes are
   logged as a plan event of new kind `CLAUDE` carrying the reason.
2. **Scorecard basis:** Claude positions vs the owner's manual (no strategy, not imported) positions,
   across all accounts, over the same date range (since the first Claude order); closed trades, win
   rate, average gain/loss %, realized P&L CAD, open P&L CAD. Strategies: Claude-created vs
   owner-created, using the existing comparison metrics.
3. **Preview → confirm contract.** The preview returns a `token` (random, valid 10 minutes, bound to
   the tool name and exact arguments) and a one-line `summary`. The confirm call passes `token` and
   the `summary` text, so the owner sees the sentence in Claude Desktop's approval prompt. On confirm
   the server re-validates; if anything in the summary changed (price basis, shares after cash/risk
   limits, warnings), it refuses with a fresh preview instead of applying. Tokens are single use,
   kept in memory (lost on restart, which just means re-preview).
4. **Mounting:** `/mcp` is mounted before the SPA catch-all; the MCP session manager starts in the
   app lifespan; stateless HTTP mode. Tools run synchronously in a thread with their own DB session
   and commit, like routes. Logic that lives in routes today (order preview/warnings, import of plan
   bodies, strategy row/compare building) moves into shared service functions used by both the
   routes and the tools — no copies.
5. **Previews per write:** orders reuse the order-preview logic (cost, cash, risk/cap/plan-cap
   warnings); strategies validate with `StrategyDef` and describe the rules in plain words (and lock
   state); plans validate with `parse_body` and list what changes (cap, exit price and the stops it
   will move, steps added/removed); tests state the new account's name, cash and strategy; watchlist
   changes name the stock and whether prices must be fetched.
6. **Off switch:** env `MCP` = `off` | `read` | `write` (default `off`); `read` exposes only read tools.
   The setup doc sets it to `write`. The `mcp-remote --allow-http` bridge over the home network is
   accepted.
7. **Busy runs:** write tools return "a daily run is in progress, try again shortly" when `RUN_LOCK`
   is held (as imports do); adding a watchlist stock starts the existing background price backfill.
8. **Read limits:** history tools default to the last 90 days / 100 rows with paging; bars and
   indicators default to 60 sessions (max 400).
9. **Tests:** tools are tested through the MCP SDK's in-memory client; the "by Claude" tag gets
   frontend tests like other UI.
