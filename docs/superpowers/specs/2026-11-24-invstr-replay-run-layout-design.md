# invstr: open-replay layout and returns by currency — design

Status: drafted 2026-11-24 from a conversation with the owner; mockup approved
(`.superpowers/brainstorm/24818-1795541665/content/run-layout-c2.html`, local, git-ignored;
option C chosen from `run-layout.html`). Builds on the Replays page and Trades tabs specs of
2026-11-24.

## 1. Intent
In an open replay, Measures and Settings are two full-width tables that push Trades far down.
The owner: "settings and measures takes up too much space… trades is more important and should
be below the graph". They chose a slim, collapsible side panel for measures and settings
(option C), and asked that the headline return show **dollars and %**, with **CAD, USD and
combined** options.

## 2. Goals, non-goals, anti-goals
Goals
- Single-replay view: graph, then Trades directly under it, in a wide main column; Measures,
  Settings and Rules in a slim right panel that folds to a thin rail.
- Headline: the run's gain or loss in dollars (big), with % and start → end value under it, and
  the same for buy-and-hold; a switch **Combined C$ · CAD · USD** that also drives the graph.

Non-goals
- The compare view's layout (unchanged; it keeps its tables).
- New measures; the panel shows the existing ones.

Anti-goals
- Numbers that disagree: Combined must equal today's return and end value; CAD side + USD side
  (converted) must account for the combined result apart from exchange-rate effects.
- A panel that hides information with no way back, or that must be reopened on every visit.

## 3. Layout (owner's choice, option C)
- Main column: heading (strategy, dates, stock list), the currency switch at the top right, the
  big numbers, the graph (taller than today, ~200px+), then the **Trades** section (Summary ·
  Table · Timeline), then Run again / Delete and the note.
- Right panel (~230px, a left border, on the run pane's right): **Measures** (largest drop, win
  rate, average win, average loss, closed trades, trades a month/day, end value) and **Settings**
  (starting cash, risk per trade, stop, commission, FX fee, took) as tight label/value lists;
  **Rules** as short lines (one condition per line). A "›" button folds it.
- Folded: a ~34px rail with a "‹" button and the vertical label "Measures and settings"; the main
  column widens. The folded/open choice is remembered per browser (localStorage, wrapped in
  try/catch; default open). *(Claude's call.)*
- Phone width: no side panel; Measures and Settings follow Trades as a collapsed
  "Measures and settings" section that opens on tap. *(Claude's call.)*
- The Return figure leaves the panel (it's the headline now).

## 4. Returns by currency
Switch **Combined C$ · CAD · USD**, default Combined; remembered with the panel choice.
*(Claude's call.)* Definitions (approved with the mockup):
- **Combined:** everything in C$, as today: gain = end value − start value − deposits in between
  (C$); % = today's `return_pct`; "start → end" in C$; graph = today's series.
- **CAD side:** CAD cash plus Canadian-listed (CAD) stocks, in C$.
- **USD side:** USD cash plus US-listed (USD) stocks, in US$, no exchange-rate effect.
- For a side, its value on a day = that currency's cash balance + Σ its stocks' shares × that
  day's close (stored close, as paper accounts value holdings). Money moving into or out of a
  side (deposits, withdrawals, and both legs of a currency conversion) is a flow, not a gain:
  side gain = end value − start value − net flows; side % = gain ÷ (start value + money moved in)
  × 100, "—" when that base is 0. FX fees (charged in CAD) are a cost to the CAD side.
  *(Claude's call for the flow rule.)*
- Graph per side: on each snapshot day, that side's gain so far ÷ its base so far (start value +
  money moved in up to that day) — a simple running basis, not time-weighted like Combined's
  line; the docs say so. *(Claude's call.)*
- Both legs of a currency conversion are flows (out of one side, into the other). Prices: the
  stored close (`bars` for investment replays, `day_daily_bars` for day replays), carrying the
  last close forward on a day a stock has none. A side the replay never used (no cash and no
  stocks in that currency) is shown disabled in the switch. *(Claude's calls.)*
- Reconciliation (tests): CAD-side gain + USD-side gain × the end USD/CAD rate equals the combined
  gain when the rate doesn't move; percentages are not expected to add up.
- **Buy-and-hold** by side (investment replays): only its stocks (no cash) — its CAD stocks
  valued in C$ and its USD stocks in US$, each from its own first-day value, plain price return,
  no fees, no dividends (as today); Combined is today's buy-and-hold. Day replays have
  no buy-and-hold (unchanged).
- Investment replays compute the side lines once when the replay finishes and keep them with
  buy-and-hold (as today's `replay_buy_and_hold`); day replays compute them on read (they are
  short). Replays finished before this change compute them on read without storing (no writes in a GET),
as buy-and-hold already does for them.
  While running, nothing is computed (as for buy-and-hold now).

## 5. Constraints
- CLAUDE.md applies (Decimal money; REPLAY data stays out of live views).
- App look and tokens; the existing `LineChart`; no new libraries.
- Tests: backend side-value maths (CAD-only, USD-only, a conversion between sides, FX fee, side
  with zero base), Combined equals today's figures; frontend: switch drives numbers and graph,
  panel folds and stays folded on reload, phone layout, Trades sits under the graph.
- Update `docs/replays.md`.

## 6. Left to the builder
Where the side computation lives (alongside buy-and-hold in `paper/replay.py`, shared helper in
`replays/common.py` for day replays), field names in the API, exact widths.
