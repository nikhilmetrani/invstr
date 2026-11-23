# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Backend (uv is not installed globally; it lives in `backend/.uv`, separate from the project venv `backend/.venv`, which is pinned to Python 3.12 by `.python-version`):

```
cd backend && python3 -m venv .uv && .uv/bin/pip install uv   # one-time; uv lives in its own venv because uv sync removes anything not in the lockfile from .venv
.uv/bin/uv sync
.uv/bin/uv run pytest -q
.uv/bin/uv run pytest tests/paper/test_stops.py::test_gap_down_fills_at_open -q   # single test
.uv/bin/uv run ruff check .
DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' .uv/bin/uv run uvicorn --factory invstr.api.app:default_app --port 8000
```

Frontend (`cd frontend`): `npm ci`, `npm run dev`, `npm test -- --run`, `npm run build` (output `frontend/dist`).

Image for the NAS (linux/amd64): `scripts/build-image.sh` writes `dist/invstr-image.tar.gz`.

Config is env-only, no prefix (`backend/invstr/config.py`): `DB_PATH`, `IB_HOST`, `IB_PORT`, `IB_CLIENT_ID`, `DATA_SOURCES`, `STATIC_DIR`, `TZ`, `MCP` (`off` | `read` | `write`).

## Architecture

FastAPI + SQLite backend with a React SPA (served from `STATIC_DIR` in production). Daily stock signals and CAD/USD paper trading.

- **Daily run pipeline**, in order: ensure_fx, ensure_bars, then per account (id order) fill pending orders (sells first, then buys in placement order) and stops, then signals once, then automatic trading per account with `auto_trade` on (sells of strategy-owned positions first, then fundable buys strongest first, as MARKET DAY orders with `now` = the run day; a refused order is noted in the run message, never fails the run), then holding plans per account (`evaluate_plans`: ORDERED steps settle to DONE or back to READY, WAITING steps check their trigger on the day's bar, READY steps are ordered as MARKET DAY buys on `auto_trade` accounts, cut to the cap room; notes never make a run PARTIAL), then a snapshot per account. It runs inside `catch_up` under `RunLock`, one transaction per day, with bounded PARTIAL retries.
- **Bar backfill**: `backfill_bars` fetches history for symbols with no stored bar, always under `RUN_LOCK` (it uses the runs' sources and client id): after each `catch_up`, on `POST /api/symbols` and when stocks are added to a watchlist (background thread, skipped if a run holds the lock; it then re-evaluates signals on the latest OK run day's close via `refresh_latest_signals`, as does the post-catch-up backfill) and before an import (409 if busy, 422 if a symbol still has no price).
- **Money** is `Decimal`, stored as TEXT in SQLite, quantized with `cash()` / `px()`. Never use float for money.
- **Shares are fractional**: `Decimal` to 4 decimal places (`money.qty()`, rounded down), stored as TEXT on positions, orders and trades. Sizing suggestions and cash-limited fills round down to 0.0001. Don't aggregate shares in SQL (`func.sum` on TEXT gives floats); sum in Python. The API sends them as decimal strings.
- **Transactions**: engine functions `flush`; callers `commit`.
- **Accounts**: every ledger table (cash, positions, orders, trades, snapshots) carries `account_id`, and every ledger query filters by it. Risk %, concentration %, stop %, commission and the FX fee are per account. Deleting an account (`accounts.delete_account`) removes its whole ledger and the sell signals for its positions; the last account can't be deleted. Bars and FX are fetched once; fills, stops and snapshots run per account.
- **Strategy library** (`strategy/library.py`): Golden cross 50/200, EMA crossover 12/26, RSI 2 pullback, 20-day breakout and Stabilized after a fall, added once per install by `seed.add_strategy_library` (a `strategy_library` setting remembers it, so deleted ones stay deleted). Buy signals are generated only for active strategies assigned to at least one account.
- **Indicators** (`indicators.py`, used via `strategy/rules.py`): RSI, SMA, EMA, average volume, lowest low / highest high of the previous N days (today excluded), days since the N-day low (0 = today), and historical volatility (annualized % from N daily log returns). All take a period 2–200 and use adjusted prices.
- **Signals are global** (per strategy and stock); acting on or skipping one is a per-account `SignalAction`.
- **Strategies** are user-built rules (`StrategyDef`: buy_all / sell_any conditions, stop %) with their own watchlists (empty = all) and per-account assignment. Rules lock once the strategy has traded (owns a position or has a FILLED order); duplicate to change them. Pausing or archiving stops new buys and sells of imported holdings, but sells of positions the strategy owns continue. A buy from a strategy's signal uses the strategy's stop %, for sizing and at fill. The Strategies page compares auto-trade accounts (TWR series, drawdown, trade stats; `/api/compare`), and "Test this strategy" creates one.
- **Holding plans** (`paper/plans.py`, `api/routes_plans.py`, UI `PlanEditor`/`PlanCard`): one plan per stock per account (kept after the holding is sold) with a CAD cap (`max_value_cad`, `max_loss_cad`; room and loss so far are computed), a hard `exit_price` (saving it sets `stop_price` on every OPEN position of that stock), thesis exits the owner ticks (Home then offers a sell; plans never sell by themselves), up to 5 add steps (SHARES or CAD; trigger PRICE, RULES using the strategy `Condition` schema, DATE or EVENT; WAITING, READY, ORDERED, DONE, SKIPPED) and review dates. ORDERED/DONE steps and closed reviews are locked (409). A buy carries `plan_step_id` (must be a READY step of that stock, BUY only); the preview warns over the cap but never blocks. Home shows plan items (`plan_attention`) above Holdings. Templates (`paper/plan_templates.py`, `GET …/plans/templates?symbol_id=`) fill a plan from the holding's shares, average cost and last close: Hold with a hard exit, Add on confirmation, Scheduled adds, Add after the news, Half on confirmation half on news; they only fill the editor's form.
- **Positions are owned by strategies** (`strategy_id`, NULL for imported or manual holdings); exits and sizing are per strategy. A NULL `stop_price` is never sold by `process_stops`.
- **Orders** come from `OrderRequest` (the only way to place one): MARKET or LIMIT, DAY or GTC, shares as typed (cut only when cash is short). Limit buys fill when `low <= limit` at `min(open, limit)`, limit sells when `high >= limit` at `max(open, limit)`; an unfilled DAY order with a bar present becomes EXPIRED, with no bar it waits. Pending limit buys reserve cash.
- **FX fee** is `fees.FxFee` (`PCT` of the CAD side, or `FIXED` CAD per conversion), booked as its own `FX_CHARGE` cash entry.
- **Imports** (IBKR read-only, template CSV, Wealthsimple activities export, typed rows) replace an account's holdings and cash; fractional shares are kept (beyond 4 decimal places they are rounded down); the value difference is booked as a deposit or withdrawal so TWR does not jump.
- **Wealthsimple exports** are histories: `paper/wealthsimple.py` rebuilds holdings from Trade rows (an "FX Rate" in the description means a USD stock) and cash from `net_cash_amount`, one paper account per Wealthsimple account (its CAD/USD ids merge). `Account.external_ref` (`wealthsimple:<id>`) links a paper account to the real one, so `/api/import/wealthsimple` imports every account in a file at once, replacing linked accounts (after confirmation) and creating the rest.
- **Data sources**: IBKR first, Yahoo fallback, with integrity rules for adjusted close. Without `ibkr` in `DATA_SOURCES` (local dev) the app never contacts IB Gateway: no gateway checks, and symbol search uses Yahoo.
- **The app never places real orders.** The gateway runs with `READ_ONLY_API=yes`. Do not add order placement.
- **IBKR client ids**: four consecutive ids from `IB_CLIENT_ID` (default 17): +0 daily runs, +1 gateway health check, +2 symbol search, +3 import.
- **MCP server** for Claude Desktop (`backend/invstr/mcp/`, setup in `docs/claude-desktop.md`): off by default (`MCP`), mounted at exactly `/mcp` before the SPA catch-all, stateless streamable HTTP, session manager started in the app lifespan. mcp 2.x (`MCPServer`, not `FastMCP`). Tools run in a thread with their own session via `with_session`; only `ToolError` messages reach Claude (`with_session` turns LookupError/ValueError into one). Shared view logic lives in `invstr/services/`, not in routes. Don't name a test directory `mcp` with an `__init__.py` (it shadows the SDK). Requests to `/mcp` with an `Origin` header (browsers) get 403. Write tools (`mcp/write_tools.py`, `MCP=write` only) are two-step via `two_step`: the change runs in a rolled-back session for the preview (summary + token from `mcp/confirm.py`), and again on confirm, committed only if the summary is unchanged; they refuse while `RUN_LOCK` is held and mark what they create `created_by="claude"` (plans: a CLAUDE event). Every confirmed write adds a `claude_actions` row in the same transaction (one place, `two_step`'s apply step); read it via `GET /api/claude/actions` or the `claude_actions` tool (the Activity page shows it as "Actions by Claude"). Busy text is "invstr is busy (a daily run or price fetch is in progress); try again shortly", and strategy summaries state whether the rules are locked.
- **Claude scorecard** (`services/scorecard.py`, `GET /api/claude/scorecard`, tool `claude_scorecard`): positions with `created_by="claude"` vs the owner's manual ones (no strategy, not imported) since Claude's first order, plus Claude-created vs owner test strategies. The app tags Claude's work with `ByClaude` (reason as title) on strategy cards, accounts, holdings, Activity trades and plan history. Trade JSON carries `created_by` / `created_reason` (`reason` is the trade's own). Claude connection setup and tools: `docs/claude-desktop.md`.
- Migrations are Alembic (`backend/alembic`), applied by `init_db` on start; it finds `alembic/` and `alembic.ini` relative to the backend directory.

Design and plans: `docs/superpowers/specs/` and `docs/superpowers/plans/`. Deployment: `docs/deploy-synology.md`.
