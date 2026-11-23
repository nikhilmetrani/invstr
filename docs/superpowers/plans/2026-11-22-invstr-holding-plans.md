# Holding Plans Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Per-stock holding plans (cap, hard exit, thesis exits, staged adds, reviews, history) checked by the daily run and surfaced on Home.

**Architecture:** New tables and a service module `paper/plans.py` (CRUD, figures, evaluation). `evaluate_plans` runs in `run_day` after `auto_trade`. Orders carry `plan_step_id`. A plans API feeds a Plan Drawer and a Home "Plans" card.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, SQLite, pytest; React 19, TanStack Query 5, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-22-invstr-holding-plans-design.md`

## Global Constraints

- Follow `CLAUDE.md`: Decimal money/shares (`cash()`/`px()`/`qty()`), engine functions flush and callers commit, every ledger query filters by `account_id`, sum shares in Python.
- The app never places real orders; plan buys go only through `OrderRequest` → `place_order`.
- Limits: ≤5 exits, ≤5 steps, ≤5 reviews per plan; texts ≤200 chars; caps and amounts > 0; share amounts ≤4 dp.
- Backend from `backend/`: `.uv/bin/uv run pytest -q`, `.uv/bin/uv run ruff check .`. Frontend from `frontend/`: `npx vitest run`, `npx tsc --noEmit -p .`, `npm run build`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A READY step in an auto account with no cap room: no order, stays READY, run note; never buys past the cap (Task 2 test).
2. Re-running a day: a step ordered once is never ordered again (Task 2 test).
3. A plan step order that expires: the step goes back to READY (Task 2 test).
4. Setting the exit price updates stops on every open position of that stock, imported included, and only in that account (Task 1 test).
5. Deleting an account with a plan, and deleting a plan whose step has an order: no FK errors (Task 1 test).

---

### Task 1: Schema and plan service

**Files:** Create `backend/alembic/versions/0007_holding_plans.py`, `backend/invstr/paper/plans.py`; modify `backend/invstr/models.py`, `backend/invstr/accounts.py` (`delete_account`); tests `backend/tests/test_migration_0007.py`, `backend/tests/paper/test_plans.py`.

**Interfaces (produces):**
- Models `HoldingPlan`, `PlanExit`, `PlanStep`, `PlanReview`, `PlanEvent` per spec §4; `Order.plan_step_id`.
- `paper/plans.py` (flush only; `ValueError` for bad input, `LookupError` unknown id, `PlanLocked(ValueError)` for changing an ORDERED/DONE step or closed review):
  - `PlanBody` pydantic models for exits/steps/reviews with spec limits; step trigger validated as a discriminated union (`PRICE`/`RULES`/`DATE`/`EVENT`), RULES conditions are `strategy.rules.Condition`.
  - `create_plan(s, *, account_id, symbol_id, today) -> HoldingPlan` (409-worthy `ValueError` if one exists).
  - `save_plan(s, plan_id, body, *, today) -> HoldingPlan` — replaces exits/steps/reviews per spec §4 (existing items matched by `id`), sets exit price and pushes it to every OPEN position's `stop_price` for that account+symbol when not null; logs events.
  - `delete_plan(s, plan_id)` — nulls `orders.plan_step_id`, deletes children.
  - `hit_exit(s, plan_id, exit_id, hit: bool, *, today)`, `tick_event(s, plan_id, step_id, *, today)` (EVENT → READY), `skip_step(...)`, `close_review(s, plan_id, review_id, outcome, *, today)`.
  - `plan_figures(s, plan, today) -> PlanFigures` dataclass: `shares`, `avg_cost`, `currency`, `value_cad`, `room_cad`, `loss_cad`, `suggested_exit` (Decimal | None each), per spec §3.1. Use `valuation.holdings_value_cad` for market value; realized losses = Σ negative `realized_pnl × fx_rate` of SELL trades on this account+symbol with `fill_date >= plan.created_at.date()`.
  - `attention(s, account_id, today) -> list[dict]` — `{"kind": "EXIT"|"STEP"|"REVIEW", "plan_id", "symbol_id", "ticker", ...}` for ticked exits with open shares, READY steps, due open reviews.
- `delete_account` also deletes the account's plans (use `delete_plan` or bulk deletes).

- [ ] Write failing tests: migration 0007 up/down; create/duplicate refusal; save validates limits and trigger kinds; exit price updates stops on all open positions of that symbol in that account (imported included) and not other accounts; ORDERED step can't be changed or dropped (`PlanLocked`); figures for a CAD and a USD holding (room, loss incl. a realized loss after creation, suggested exit); attention lists ticked exit, READY step, due review; delete_plan with an order pointing at a step; delete_account with a plan.
- [ ] Run, see failures. Implement. Full suite + ruff green. Commit `feat(plans): holding plan schema and service`.

### Task 2: Daily-run evaluation, auto orders, ticket link

**Files:** Modify `backend/invstr/paper/plans.py` (add `evaluate_plans`), `backend/invstr/engine/daily_run.py`, `backend/invstr/paper/orders.py` (`OrderRequest.plan_step_id`, validation, step → ORDERED), `backend/invstr/api/schemas.py` (`OrderBody.plan_step_id`), `backend/invstr/api/routes_orders.py` (pass through; preview cap warning); tests `backend/tests/paper/test_plan_eval.py`, additions to `backend/tests/api/test_api.py`.

**Interfaces:**
- Consumes Task 1.
- `evaluate_plans(s, d, *, account_id) -> list[str]` per spec §3.2 (notes like `plan (<account>): NVDA step 2 waits — cap reached`). Called in `run_day` right after the `auto_trade` loop, inside the same `_later_day_done` guard.
- `OrderRequest.plan_step_id: int | None` — BUY only; step must be READY and belong to a plan of this account and symbol, else `ValueError`; `place_order` sets `Order.plan_step_id` and the step to ORDERED (with a `ready`→`ordered` event).
- Preview warning text: `over your plan cap (room C$<room>)` when the plan has `max_value_cad` and the order's CAD value exceeds room.

- [ ] Failing tests: PRICE above/below on day d; RULES using `days_since_low`; DATE; EVENT not touched by the run; auto account orders READY step with shares cut to cap room and PRICE stop = exit price; CAD amount → shares; 0 room → stays READY + note; rerun places nothing twice; FILLED → DONE; EXPIRED → READY; manual account: READY stays READY; order with `plan_step_id` via API marks ORDERED, wrong step → 422; preview cap warning; retried older day doesn't evaluate.
- [ ] Implement; full suite + ruff; commit `feat(plans): daily evaluation and plan-step orders`.

### Task 3: Plans API

**Files:** Create `backend/invstr/api/routes_plans.py`; modify `backend/invstr/api/app.py`, `backend/invstr/api/routes_dashboard.py` (`plan_attention`, `plan_symbol_ids`), schemas; tests `backend/tests/api/test_plans_api.py`.

**Interfaces:** Endpoints per spec §5, under `/api/accounts/{account_id}/plans` (use `AccountDep`; 404 for a plan of another account). Plan JSON = plan fields + `plan_figures` + exits/steps/reviews (with ids and status) + events (newest first). Map `LookupError`→404, `PlanLocked`→409, existing plan on create→409, `ValueError`→422. Decimals as strings.

- [ ] Failing tests: CRUD round-trip; each action endpoint; error codes; cross-account 404; dashboard includes attention and plan symbol ids.
- [ ] Implement; full suite + ruff; commit `feat(plans): plans API`.

### Task 4: Plan editor and Home card

**Files:** Create `frontend/src/components/PlanEditor.tsx`, `frontend/src/components/PlanCard.tsx` (+ tests); modify `frontend/src/api.ts`, `frontend/src/pages/Home.tsx`, `frontend/src/components/HoldingsList.tsx`, `frontend/src/components/OrderTicket.tsx` (accept initial shares, PRICE stop and `planStepId`), extract the strategy builder's condition-row editor from `frontend/src/pages/Strategies.tsx` into `frontend/src/components/ConditionRows.tsx` and reuse it; `CLAUDE.md` (plans paragraph + run step).

**Interfaces:** consumes Task 3 JSON. UI per spec §3.3–3.4: holding row "Plan" tag and menu item; Drawer editor with live figures from the API (refetch after save); Home Plans card above Holdings (hidden when empty) with Exit now → sell ticket, READY step → Buy (ticket pre-filled per §3.3) / Skip, review due → Close review (inline outcome input). Plan buys send `plan_step_id`.

- [ ] Failing tests: editor saves a full body (cap, exit price, exit, a RULES step, a review); locked step fields disabled; Home card items and actions (Buy opens ticket with shares and stop; Skip calls skip; Close review sends outcome); holding row shows Plan tag; strategies builder still passes its tests after the extraction.
- [ ] Implement; vitest, tsc, build, backend suite; commit `feat(ui): holding plans editor and Home card`.
