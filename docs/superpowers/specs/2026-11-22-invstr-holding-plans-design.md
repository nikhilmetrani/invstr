# invstr: holding plans

Date: 2026-11-22
Status: Approved in chat ("go ahead") on the proposal; this writes it down with Claude's calls marked.

## 1. Intent

The owner holds a stock that fell hard and wants a written plan they won't renegotiate in the
moment: a cap, a hard exit, conditions that end the thesis at any price, staged adds with
checkable triggers, and review dates. The app keeps the plan, checks what it can every day, and
puts what needs a decision on Home. Paper only: **the app never places real orders.**

## 2. Goals / non-goals / anti-goals

Goals: cap (max value, max loss) with room and loss-so-far; hard exit price; thesis exits the owner
ticks; up to 5 add steps triggered by price, rules, date or event; review dates with outcomes; a
history; Home shows what needs attention; auto accounts place triggered adds themselves.

Non-goals: push/email notifications; news detection; superficial-loss warning (later);
plan-driven automatic *sells* (exits open a sell ticket, the owner confirms; the hard exit is the
holding's stop, which the daily run already executes).

Anti-goals: a step buying past the cap; a step buying twice; a plan silently changing an
imported holding the owner didn't point it at.

## 3. Decisions

### 3.1 Shape (approved)
- A plan belongs to **one stock in one account** (`account_id`, `symbol_id`, unique). Created from
  a holding row's menu ("Plan"); it stays (with history) after the holding is sold.
- **Cap:** `max_value_cad` and `max_loss_cad`, both optional, Decimal CAD.
  - Value now = market value in CAD of the account's OPEN positions in that stock.
  - Room = `max_value_cad − value now` (never below 0).
  - Loss so far (CAD) = cost of open positions − market value + realized losses of that stock's
    SELL trades since the plan was created (gains don't refill it). Claude's call.
  - Suggested exit price (stock's currency) = the price at which loss so far would equal
    `max_loss_cad`, given current shares and average cost; null if no shares or no max loss.
- **Hard exit price:** the plan's `exit_price` (stock currency, optional). Saving it sets
  `stop_price` on **every** OPEN position of that stock in the account, imported ones included —
  the owner pointed the plan at this holding (Claude's call, matches the conversation's "one
  number"). Clearing it leaves existing stops unchanged. Buys from plan steps get it as a PRICE
  stop. The existing per-holding stop editor still works; the plan shows the current stops.
- **Thesis exits:** up to 5 short texts. The owner ticks one when it happens (`hit_on` = today):
  the plan shows **Exit now** and Home offers a Sell for the whole holding (opens the ticket for
  each open position). Unticking is allowed (mistakes happen); both are logged.
- **Add steps:** up to 5, ordered. Each: amount as **shares** (Decimal, 4 dp) or **CAD**; one
  trigger:
  - `PRICE`: close `above` / `below` a number (stock currency);
  - `RULES`: 1–5 strategy-builder conditions, all must hold (same `Condition` schema and
    validation as strategies, including the new indicators);
  - `DATE`: on or after a date;
  - `EVENT`: a text the owner ticks.
  Status: `WAITING` → `READY` → `ORDERED` → `DONE`, or `SKIPPED` by the owner.
- **Reviews:** a date and a note. Due on or after the date; the owner closes it with an outcome
  text (`done_on`, `outcome`).
- **History:** an event log per plan: created/edited, exit price set, thesis ticked/unticked, step
  ready/ordered/done/skipped/reverted, review closed (date, kind, text).

### 3.2 Daily run (approved, details Claude's call)
After `auto_trade` and before snapshots, for each plan in an account with at least one OPEN
position or a WAITING/READY/ORDERED step (`evaluate_plans(s, d, account_id)`):
- `ORDERED` steps whose order FILLED → `DONE`; whose order is CANCELLED/EXPIRED → back to
  `READY` (logged).
- `WAITING` steps: PRICE/RULES evaluated on day `d`'s bar (`get_frame(s, symbol_id, d)`, needs `d`
  in the index; RULES via `condition_mask`); DATE when `on <= d`. Met → `READY` (`ready_on = d`).
  EVENT steps become READY when ticked (in the API, not the run).
- In an account with `auto_trade` on, every `READY` step is ordered (lowest position first): a
  MARKET DAY buy through `OrderRequest`/`place_order` (`now` = `d` at RUN_TIME Toronto, as
  autotrade), shares = the step's shares, or `qty(cad / (close × fx))` for CAD amounts, **cut to
  the cap room** (`qty(room / (close × fx))`); 0 shares → stays READY with a run note
  "plan (<account>): <TICKER> step N waits — cap reached". Stop = the plan's exit price (PRICE)
  if set, else the account default. The order gets `plan_step_id`; step → `ORDERED`.
- Skipped for a retried older day like `auto_trade` (`_later_day_done`).
- Notes never make a run PARTIAL.

### 3.3 Manual accounts and the ticket
- Home has a **Plans** card (above Holdings) listing what needs attention across the account's
  plans: Exit now (thesis ticked), READY steps (with Buy / Skip), reviews due (with Close review).
  Empty → the card is hidden.
- Buy on a READY step opens the order ticket for that stock pre-filled with the step's shares
  (CAD amounts converted at the last close, rounded down, cut to room) and the plan's exit price
  as a PRICE stop; placing it sends `plan_step_id`, the step becomes `ORDERED`.
- The order preview warns "over your plan cap (room C$X)" when a buy of a stock with a plan and a
  `max_value_cad` would exceed the room. A warning, not a block (Claude's call: the owner may
  deliberately change their mind — but then should edit the plan).
- Holding rows show a small "Plan" tag when a plan exists; the row menu has "Plan" (create or
  open).

### 3.4 Plan editor
A Drawer: cap fields with live "Room" / "Loss so far" / "Suggested exit"; exit price; thesis
exits (add/remove, tick); steps (amount + kind, trigger editor reusing the strategy builder's
condition rows for RULES); reviews (date + note, close with outcome); history list; Delete plan
(confirm; history goes too).

## 4. Data

Migration 0007 (Claude's call on tables):
- `holding_plans`: id, account_id FK, symbol_id FK, max_value_cad, max_loss_cad, exit_price
  (DecimalText, nullable), created_at; unique (account_id, symbol_id).
- `plan_exits`: id, plan_id FK, position (int), text, hit_on (date, nullable).
- `plan_steps`: id, plan_id FK, position, amount_kind (SHARES|CAD), amount (DecimalText),
  trigger (JSON: `{"kind": "PRICE", "op": "above"|"below", "value": "…"}` |
  `{"kind": "RULES", "conditions": [Condition…]}` | `{"kind": "DATE", "on": "YYYY-MM-DD"}` |
  `{"kind": "EVENT", "text": "…"}`), status, ready_on, order_id FK nullable.
- `plan_reviews`: id, plan_id FK, on (date), note, done_on (nullable), outcome.
- `plan_events`: id, plan_id FK, date, kind, text.
- `orders.plan_step_id` nullable FK.
- `accounts.delete_account` deletes the account's plans and their children.

Editing a plan replaces its exits/steps/reviews lists from the editor, except that steps already
ORDERED/DONE and closed reviews are kept as they are (the API refuses to change or drop them, 409).

## 5. API (shape left to the builder)

- `GET /api/accounts/{id}/plans` → plans with computed `value_cad`, `room_cad`, `loss_cad`,
  `suggested_exit`, `shares`, `avg_cost`, `currency`, exits, steps, reviews, events, and
  `attention` items. `GET …/plans/{plan_id}`; `POST …/plans` {symbol_id}; `PUT …/plans/{plan_id}`
  (whole plan, per 4); `DELETE`.
- `POST …/plans/{plan_id}/exits/{exit_id}/hit` {hit: bool}; `…/steps/{step_id}/event` (tick EVENT →
  READY); `…/steps/{step_id}/skip`; `…/reviews/{review_id}/close` {outcome}.
- `OrderBody` gains optional `plan_step_id` (must be a READY step of a plan in this account for this
  symbol, BUY only; 422 otherwise).
- Dashboard gains `plan_attention` (the Home card's items) and `plan_symbol_ids`.

## 6. Left to the builder

Layout within the existing design language, copy, component names, exact validation messages
(caps > 0; amounts > 0, shares ≤ 4 dp; texts ≤ 200 chars; ≤ 5 of each list).
