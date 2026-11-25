# Research with Claude Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude Desktop can start research from invstr prompts and save research notes (with the owner's approval); invstr shows the notes on holdings, picks, signals and the order ticket.

**Architecture:** `research_notes` table + `services/research.py` (store, read, request text); MCP prompts and `save_research`/`get_research` tools; REST routes; frontend badge + note Drawer + ticket box.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, mcp 2.x (`MCPServer`), pytest; React, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-25-invstr-research-design.md`

## Global Constraints
- CLAUDE.md applies (MCP: tools in `with_session`, only `ToolError` text reaches Claude, write tools only with `MCP=write`, two-step via `two_step`, refuse while `RUN_LOCK` is held, `created_by="claude"`, one `claude_actions` row per confirmed write). Migration 0016 with a test.
- Never `git stash` / `sed -i`; `git add <paths>` only; never commit docker-compose.yml.
- Claude text is plain text in the UI; links only http/https, new tab, `rel="noopener noreferrer"`.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus
- A ticker that exists in two currencies (e.g. a TSX and a NYSE listing): preview asks for the exchange/currency instead of guessing.
- `save_research` with MCP=read: tool not registered.
- A javascript: or data: URL in sources: refused in the preview.
- Deleting a note while its Drawer is open on another page: the list refreshes, no crash.
- Prompts with no account / no picks today: still produce useful text ("no scan picks today").

---

### Task 1: Storage, service and REST

**Files:** Create `backend/alembic/versions/0016_research_notes.py`, `backend/invstr/services/research.py`, `backend/invstr/api/routes_research.py`; Modify `backend/invstr/models.py`; Tests `backend/tests/test_migration_0016.py`, `backend/tests/api/test_research_api.py`.
- Produces: `ResearchNote` model; `add_notes(s, notes, *, reason) -> list[ResearchNote]` (validates per spec, flushes), `latest_for(s, symbol_ids) -> dict[int, dict]`, `notes_for(s, symbol_id) -> list[dict]`, `delete_note(s, id)`, `request_text(s, symbol_id, account_id|None) -> str`, `prompt_morning(s, account_id|None, today) -> str`, `prompt_review(s, account_id|None) -> str` (texts used by MCP prompts and the copy button). REST per spec §2.
- [ ] Failing tests (migration up/down; validation limits and URL schemes; latest per stock; history order; delete 404/204; request text names the ticker and the account's holding/plan if any) → implement → full backend suite + ruff → commit `feat(research): research notes storage and API`.

### Task 2: MCP prompts and tools

**Files:** Modify `backend/invstr/mcp/server.py` / `read_tools.py` / `write_tools.py` (follow existing registration); Tests in the existing MCP test folder (don't name a dir `mcp` with `__init__.py`).
- Prompts "Morning research", "Research a stock", "Review my holdings" (names and descriptions as spec) returning the service texts; `get_research` read tool; `save_research` write tool (two-step; preview summary "Save N research notes: NVDA bullish, …"; ambiguous ticker → ToolError asking for exchange/currency).
- [ ] Failing tests (prompts listed and filled; save preview → confirm stores notes with created_by claude and a claude_actions row; refused while RUN_LOCK held; not registered with MCP=read; bad URL refused) → implement → suites → commit `feat(research): MCP prompts and research tools`.

### Task 3: Research in the app

**Files:** Create `frontend/src/components/ResearchBadge.tsx`, `ResearchNote.tsx` (Drawer), `copyRequest.ts` (+ tests); Modify `frontend/src/api.ts`, `HoldingsList.tsx`, `SignalList.tsx`, the scan picks drawer (`ScanPicks.tsx`, from the scan plan), `OrderTicket.tsx`, `styles.css`.
- One `["research-latest", symbolIds]` query per page; badge/grey rules, Drawer contents and actions, copy toast, ticket box — per spec §2.
- [ ] Failing tests → implement → suite + tsc → commit `feat(research): research badges and notes in the app`.

### Task 4: Docs

- docs/claude-desktop.md: the three prompts, `get_research`/`save_research`, approval; CLAUDE.md MCP bullet. Commit `docs(research): prompts and research notes`.
