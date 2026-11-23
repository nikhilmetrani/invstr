# Claude Desktop Connection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An MCP server inside invstr that lets Claude Desktop read accounts, strategies, signals and plans and — after a preview and the owner's approval — change strategies, tests, plans, watchlists and paper orders, with everything Claude does labelled and scored.

**Architecture:** Shared service functions (moved out of routes) are called by both the REST routes and new MCP tools in `invstr/mcp/`. The MCP app (official Python SDK, stateless streamable HTTP) is mounted at `/mcp` before the SPA catch-all and gated by an `MCP` env setting. Writes use a preview → token → confirm contract; `created_by`/`reason` columns attribute Claude's work, feeding a scorecard.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, SQLite, the `mcp` Python SDK (FastMCP), pytest; React 19, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-23-invstr-claude-connection-design.md` (section 6 holds the settled details)

## Global Constraints

- Follow `CLAUDE.md`: Decimal money/shares, engine functions flush and callers commit, every ledger query filters by `account_id`, migrations through Alembic.
- The app never places real orders; Claude's orders go only through `OrderRequest` → `place_order` (paper).
- Claude can't delete accounts, strategies or plans.
- No write without a preview first; confirm needs the preview's `token` and `summary`; tokens single use, 10 minutes, bound to tool name + exact arguments; changed summary on confirm → refuse with a fresh preview.
- `MCP` env setting: `off` | `read` | `write`, default `off`.
- Read defaults: 90 days / 100 rows with paging; bars/indicators 60 sessions (max 400).
- Write tools refuse with "a daily run is in progress, try again shortly" while `RUN_LOCK` is held.
- Previews for a Wealthsimple-linked account (`external_ref` set) include: "This account is linked to Wealthsimple; the next import replaces its holdings and cash."
- Backend from `backend/`: `.uv/bin/uv run pytest -q`, `.uv/bin/uv run ruff check .`; frontend: `npx vitest run`, `npx tsc --noEmit -p .`, `npm run build`. NAS image must still build (`scripts/build-image.sh` uses the lockfile).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Confirming with a token after the price moved enough to change shares/cost: refused with a fresh preview, nothing written (Task 4 test).
2. Re-using a token, or confirming with different arguments than previewed: refused (Task 4 test).
3. A Claude buy in an account that already holds that stock manually: a separate position, the owner's untouched (Task 1 test).
4. `MCP=read`: write tools aren't listed and can't be called; `MCP=off`: `/mcp` is 404 and the SPA still serves other paths (Task 3 test).
5. A write tool while a daily run holds `RUN_LOCK`: the busy message, nothing written (Task 4 test).

---

### Task 1: Attribution columns and separate Claude positions

**Files:** Create `backend/alembic/versions/0008_claude_attribution.py`; modify `backend/invstr/models.py`, `backend/invstr/paper/orders.py` (`OrderRequest`, `place_order`, `_merge_target`, `_fill_buy`), `backend/invstr/strategies.py` (`create_strategy`, `duplicate_strategy` accept attribution), `backend/invstr/paper/plans.py` (event kind `CLAUDE` helper); tests `backend/tests/test_migration_0008.py`, `backend/tests/paper/test_claude_attribution.py`.

**Interfaces (produces):**
- Columns `created_by: str | None` and `reason: str | None` (≤200 chars) on `Strategy`, `Order`, `Position`; existing rows NULL.
- `OrderRequest.created_by: str | None = None`, `OrderRequest.reason: str | None = None` → stored on the Order; a filled BUY with `created_by == "claude"` always opens a **new** position carrying `created_by`/`reason` (never merges); owner buys never merge into a Claude position.
- `create_strategy(..., created_by: str | None = None, reason: str | None = None)`; same for `duplicate_strategy`.
- `plans.log_claude(s, plan, reason: str, *, today)` → PlanEvent kind `CLAUDE`.

- [ ] Failing tests: migration up/down; Claude buy in an account holding the same stock manually → two OPEN positions, owner's shares unchanged; owner buy after a Claude position → merges into the owner's, not Claude's; Claude position's sells/stop sells keep trades on that position; strategy created with attribution stores it.
- [ ] Implement; full suite + ruff; commit `feat(claude): attribution columns and separate Claude positions`.

### Task 2: Shared services out of routes

**Files:** Create `backend/invstr/services/__init__.py`, `backend/invstr/services/orders.py`, `backend/invstr/services/strategies.py`; modify `backend/invstr/api/routes_orders.py`, `backend/invstr/api/routes_strategies.py`, `backend/invstr/api/routes_dashboard.py` as needed. Pure refactor: no behaviour change, existing tests must pass unchanged.

**Interfaces (produces):**
- `services.orders.preview_order(s, account_id: int, req: OrderRequest, *, today: date) -> dict` — exactly the JSON the `POST …/orders/preview` route returns today (cost, convert, fee, warnings, suggested/max shares, default_stop_pct, stop_price…).
- `services.strategies.strategy_rows(s, *, archived: bool, today: date) -> list[dict]` and `compare_rows(s, *, include_all: bool, today: date) -> list[dict]` — what `GET /api/strategies` and `GET /api/compare` return.
- Routes call these; route tests unchanged.

- [ ] Run the existing suite (baseline). Move the logic; routes become thin. Full suite + ruff green with no test edits (except imports if a test imported a moved private helper). Commit `refactor: share order preview and strategy rows with non-HTTP callers`.

### Task 3: MCP server, toggle, read tools, setup doc

**Files:** Create `backend/invstr/mcp/__init__.py`, `backend/invstr/mcp/server.py` (FastMCP instance, `build_mcp(app_state, mode) `), `backend/invstr/mcp/read_tools.py`; modify `backend/pyproject.toml` + `uv.lock` (`mcp` dependency, current stable), `backend/invstr/config.py` (`mcp: Literal["off","read","write"] = "off"`), `backend/invstr/api/app.py` (mount `/mcp` before `_mount_spa`, start the session manager in `lifespan`, stateless HTTP); create `docs/claude-desktop.md`; tests `backend/tests/mcp/test_read_tools.py`, `backend/tests/mcp/test_mount.py`.

**Interfaces (produces):**
- `build_mcp(state, mode: str) -> FastMCP` registering read tools always (when mode != off) and, in Task 4, write tools only when `mode == "write"`. Tools run sync work via a helper `with_session(state, fn)` (own session from `state.session_factory`, commits on success).
- Read tools (JSON results, decimals as strings): `list_accounts`, `get_account(account_id)` (settings + holdings with stops/plan link + pending orders), `get_trades(account_id, days=90, limit=100, offset=0)`, `get_value_history(account_id, days=90)`, `list_strategies(include_archived=False)` (uses `strategy_rows`, plus plain-words rules), `compare_strategies(include_all=False)` (uses `compare_rows`), `get_signals(days=5, strategy_id=None, account_id=None)` (with per-account ACTED/SKIPPED/unfunded state), `list_plans(account_id)`, `get_stock(ticker_or_symbol_id, sessions=60)` (bars + indicator values the rules use; max 400), `get_status()`.
- `docs/claude-desktop.md`: set `MCP=write` (NAS env / compose), Claude Desktop `claude_desktop_config.json` entry using `npx mcp-remote http://<nas>:<port>/mcp --allow-http`, how to check it works, how to turn it off.

- [ ] Failing tests (MCP SDK in-memory client against `build_mcp`): each read tool returns the expected shape on seeded data (account values, a strategy's plain-words rules, signals with ACTED/SKIPPED, stock indicators length 60 by default and capped at 400); mount tests: `MCP=off` → `/mcp` 404 and SPA still serves `/accounts`; `MCP=read` → write tools absent from `list_tools`.
- [ ] Implement; full suite + ruff; check `scripts/build-image.sh` still resolves deps (at least `uv lock` succeeds); commit `feat(claude): MCP server with read tools and setup guide`.

### Task 4: Write tools with preview → confirm

**Files:** Create `backend/invstr/mcp/confirm.py` (token store), `backend/invstr/mcp/write_tools.py`; modify `backend/invstr/mcp/server.py`; tests `backend/tests/mcp/test_write_tools.py`.

**Interfaces:**
- `confirm.issue(tool: str, args: dict, summary: str) -> str` and `confirm.take(token: str, tool: str, args: dict) -> str | None` (returns the stored summary; single use; 10-minute expiry; in memory).
- Each write tool takes its arguments plus `reason: str` (required, ≤200), `token: str | None = None`, `summary: str | None = None`. Without token → `{preview: True, summary, details, warnings, token}`; with token → re-run the preview; if the new summary differs from the stored one → `{applied: False, changed: True, ...fresh preview}`; else apply, commit, return `{applied: True, ...ids}`.
- Tools: `place_paper_order(account_id, ticker_or_symbol_id, side, shares, order_type="MARKET", limit_price=None, tif="DAY", stop_pct=None, position_id=None)` (preview via `services.orders.preview_order`; summary like "Buy 20 CNQ in Wealthsimple RRSP at market, next open; est. C$1,275.40; stop 10%"), `cancel_paper_order(account_id, order_id)`, `create_strategy`, `update_strategy` (lock rules as the app), `duplicate_strategy`, `set_strategy_active`, `archive_strategy`, `start_strategy_test(strategy_id, name=None, starting_cash_cad=None)`, `save_plan(account_id, symbol, body | template_key)` (lists what changes, incl. stops moved by the exit price), `add_to_watchlist(watchlist_id, ticker, currency)`, `remove_from_watchlist(...)`. All set `created_by="claude"` + `reason` (orders, strategies, test strategy) or log `plans.log_claude`. Linked-account warning text from Global Constraints. `RUN_LOCK` held → the busy message.

- [ ] Failing tests: preview writes nothing and returns a token; confirm applies with attribution; token reuse refused; different args with a token refused; price moved so shares/cost differ → `changed: True`, nothing written; RUN_LOCK held → busy, nothing written; linked-account warning present; locked strategy rule edit refused in preview; no delete tools listed.
- [ ] Implement; full suite + ruff; commit `feat(claude): write tools with preview and confirm`.

### Task 5: Scorecard and "by Claude" in the app

**Files:** Create `backend/invstr/services/scorecard.py`; modify `backend/invstr/api/routes_strategies.py` (`GET /api/claude/scorecard`), `backend/invstr/mcp/read_tools.py` (`claude_scorecard` tool), API JSON for strategies/accounts/trades/plan events to include `created_by`/`reason`; frontend `src/api.ts`, `src/pages/Strategies.tsx` (scorecard block in Compare + tag on cards), `src/pages/Accounts.tsx`, `src/pages/Activity.tsx`, `src/components/PlanEditor.tsx` (history), a small `src/components/ByClaude.tsx` tag (title = reason); update `CLAUDE.md`.

**Interfaces:** `scorecard(s, today) -> dict` = `{since: date|None, positions: {claude: TradeStats+open_pnl_cad, owner: …}, strategies: {claude: [compare rows], owner: [...]}}` per spec §6 item 2 (owner = manual positions: no strategy, not imported; same date range since the first Claude order).

- [ ] Failing tests: scorecard numbers on a seeded mix (Claude win + loss, owner trades, imported excluded); API and MCP tool return it; frontend: tag renders with reason on strategy card, account row, activity trade, plan history; scorecard block shows "No Claude activity yet" when empty.
- [ ] Implement; backend + frontend checks; commit `feat(claude): scorecard and by-Claude tags`.
