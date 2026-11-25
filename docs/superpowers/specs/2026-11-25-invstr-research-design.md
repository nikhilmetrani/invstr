# invstr: research with Claude — design

Status: 2026-11-25; mockup approved ("yes, go ahead with the plan")
(`.superpowers/brainstorm/4360-1795622041/content/research.html`, local, git-ignored).

## 1. Intent
Owner: "there should also be a way to ask claude desktop to do market research". Claude Desktop
already reads invstr over MCP and can search the web itself; what's missing is an easy start and a
place for results. invstr itself never goes on the internet.

## 2. Goals
- **MCP prompts** (Claude Desktop "+" menu), each filled with live invstr data:
  - "Morning research" (arg: account, default the first INVESTING account): today's scan picks
    for the account, today's buy signals, holdings (with plan summary if any). Asks for news,
    upcoming dates and risks per stock, then to save notes with `save_research`.
  - "Research a stock" (arg: ticker): one stock in depth (holdings/plans of it if any).
  - "Review my holdings" (arg: account): does each holding's case still hold; what could go
    wrong; then save notes.
- **MCP write tool `save_research`** (MCP=write only, two-step via `two_step`, `created_by
  "claude"`, a `claude_actions` row): 1–20 notes, each: ticker (+ currency/exchange to
  disambiguate when needed), stance BULLISH|NEUTRAL|BEARISH, summary (≤ 1,200 chars), key_dates
  [{date, text}] ≤ 10, risks [str] ≤ 10, sources [{title, url}] ≤ 10 (http/https only), context
  (≤ 80 chars, e.g. "morning research"). Preview summary lists "TICKER stance" per note. Unknown
  tickers are refused in the preview (no new symbols created).
- **MCP read tool `get_research`** (ticker, limit) — latest notes, so Claude can build on them.
- **Storage**: table `research_notes` (migration 0016): id, symbol_id, created_at, stance,
  summary, key_dates JSON, risks JSON, sources JSON, context, created_by, reason. Notes belong to
  the stock (all accounts). New notes keep old ones.
- **API**: `GET /api/research/latest?symbol_ids=1,2,3` (latest per stock), `GET
  /api/symbols/{id}/research` (all, newest first), `DELETE /api/research/{id}`, `GET
  /api/research/request?symbol_id=&account_id=` → `{text}` (the same text as "Research a stock",
  for "Copy research request").
- **UI**:
  - Badge "✦ Research · <stance> · <today|N days ago>" on Home holdings, scan picks (drawer and
    strip chips' drawer) and Home signals; grey "Research · N days old" when older than 14 days.
  - Clicking opens a Drawer with the latest note: ticker + stance tag, "Research by Claude · <d
    Mon yyyy, h:mm> · for <context>", summary, Key dates, Risks, Sources (links open in a new tab,
    `rel="noopener noreferrer"`), "Earlier notes (N)" (expands older notes), "Copy research
    request", "Delete note" (confirm step).
  - Stocks without a note: "Copy research request" (clipboard; toast "Copied. Paste it into
    Claude Desktop.").
  - Order ticket: a compact research box (badge + first sentence of the summary + "Read note").
- Docs: docs/claude-desktop.md (prompts, tools, approval), CLAUDE.md MCP bullet.

## 3. Non-goals / anti-goals
- invstr never fetches the web; research never places orders or changes plans.
- Claude-supplied text is rendered as plain text (never HTML); only http/https links.

## 4. Constraints
CLAUDE.md MCP rules (two_step, refuse while RUN_LOCK held, ToolError messages, `with_session`);
migration with test; copy in sentence case.
