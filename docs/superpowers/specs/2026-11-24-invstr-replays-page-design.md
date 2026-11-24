# invstr: Replays page and one graph style — design

Status: drafted 2026-11-24 from a conversation with the owner (brainstorm with mockups;
the approved mockup is `.superpowers/brainstorm/98969-1795531747/content/replays-app-style.html`,
git-ignored, kept locally). Builds on the replay work in
`docs/superpowers/specs/2026-11-24-invstr-investment-replays-design.md` and commit 69ccfb6.
Frontend-first; backend changes only where the page needs data it can't get today.

## 1. Intent

The owner finds replays "poor and confusing" today:
- past replays sit in a list at the bottom of the Strategies page that does nothing when clicked;
- the only way to see a previous run's details is to press **Replay** on a strategy card, which
  reads like starting a new run.

They want one place to **see, run and manage** replays, and to **compare runs side by side**
sometimes (the same strategy over different periods, or two strategies over the same stocks).
They also asked that every graph in the app look like the replay graph, so the app reads as one.

Managing downloaded price history (seeing what's stored, deleting old data to save NAS space)
came up too; the owner parked it ("will get back to it later"). It is **not** in this design.

## 2. Goals, non-goals, anti-goals

Goals
- A **Replays** page in the main navigation listing every replay, investment and day trading.
- Click a replay to open its results; tick two or more to compare them in one graph and one table.
- Start, follow (progress, time left), stop, run again and delete replays from that page.
- All graphs in the app share one look (section 5).

Non-goals (this round)
- Managing stored price history (parked by the owner).
- Changing how replays compute anything (engine, prices, buy-and-hold) — display only, plus any
  small API additions the page needs.
- Running several replays at once (still one at a time).
- MCP tool changes.

Anti-goals
- **A page that looks different from the rest of invstr.** The owner rejected a dense
  trading-desk mockup because the font was smaller and everything more compact than the rest of
  the app. Use the app's existing type sizes (14px body, 12px small, serif `.big` for headline
  numbers), spacing, tokens (`theme.css`), buttons, underline tabs and table style.
- Clicking a past run that looks or feels like starting a new one.
- A compare view that hides which line is which, or silently compares runs that aren't comparable
  without saying so.

## 3. The Replays page

Route `/replays`, nav item **Replays** placed right after **Strategies** in the sidebar and the
phone tab bar/menu (where the app's other pages are listed).

### 3.1 Header
Title "Replays", subtitle "Run a strategy over past prices and see how it would have done against
buy-and-hold. Results are estimates." Primary button **+ New replay** (section 3.5). Underline tabs
**All · Investing · Day trading** filtering the list.

### 3.2 Layout (desktop)
Two columns: the list on the left (about 330–360px), the open run or comparison on the right.
On phone widths the list is shown alone; opening a run shows it full-width with a back link.
*(Claude's call for phones; the owner reviewed desktop only.)*

### 3.3 The list
One row per replay, newest first. Each row:
- a checkbox (to compare), the strategy name (a "Day" tag for day replays), and a line of detail:
  period ("6 months" / "10 days"), stock list ("strategy's stocks" / "broader list" / "scan"),
  and date started, or the status if not done (Stopped, Failed in red);
- a small trend line of the run's value (no axes);
- its return, and under it buy-and-hold's return (investment replays only).
- A **running** replay shows its step text, %, time left, a progress bar and a **Stop** button in
  the row; it can't be ticked until it ends. It goes to the top of the list.

Clicking a row (anywhere but the checkbox) opens that run on the right and highlights the row.
The selected run is in the URL (`/replays/:id`) so it survives refresh and can be linked to.
*(Claude's call.)*

### 3.4 The right side

**One run open:**
- heading: strategy name, period dates, stock list;
- headline numbers in the serif `.big` style: the run's return and buy-and-hold's (investment), or
  the run's return (day);
- the graph (section 5): the run, and buy-and-hold as a dashed line for investment replays;
  a switch between **% return** and **C$ value**;
- **Measures** table: return, largest drop, win rate, average win/loss, closed trades (already
  computed by `result_fields`), plus **end value** (C$) and **trades per month** (investment) or
  **trades per day** (day), which the backend adds to the single-replay response. In a compare
  table a measure a kind doesn't have shows "—". *(Claude's call.)*
- **Settings**: stocks (and how many), starting cash, settings from, rules as replayed (the stored
  definition, readable via the existing strategy text helpers), how long it took;
- tabs or sections for **Trades by month** (investment) / **Trades by day** (day), with the
  existing drill-down to individual trades;
- the note (estimate, dividends left out, today's index members for the broader list);
- actions: **Run again** (opens the New replay form prefilled with this run's choices; it replays
  the strategy's *current* rules, with a note if they differ from the ones this run used; disabled
  with a note if the strategy was deleted; *Claude's call*) and
  **Delete** (with the app's inline confirm).
- A running run shows the progress block (as today's panel) in place of results; a failed one
  shows its error.

**Two or more ticked ("Comparing N replays"):**
- a **Clear** button;
- headline numbers for each run, each with its colour swatch, plus buy-and-hold;
- one graph with every ticked run plus buy-and-hold;
- a Measures table with one column per run (and buy-and-hold), and a Settings table with one
  column per run.
- Only replays of the same kind can be compared (investment with investment, day with day); ticking
  one of the other kind replaces the selection with it. *(Claude's call: a 6-month daily curve and
  a 10-day intraday curve don't share an axis.)*
- Buy-and-hold: shown once if every ticked run used the same stocks and period; otherwise one
  dashed line per run, labelled "Buy-and-hold (run name)". *(Claude's call.)*
- Runs over different periods are plotted by date; the heading says when periods differ.
  (X-axis for different periods: see section 3.7.)
- **Differences are shown, not hidden:** the Settings table marks rows whose values differ between
  the ticked runs, and a line under the heading names them ("Different stocks, starting cash").
  When starting cash differs, the **C$ value** switch is disabled with a note, and the graph stays
  on % return. *(Claude's call.)*
- Up to 6 runs can be ticked (the theme has six `--series-*` colours); a seventh tick is refused
  with a short note. *(Claude's call.)*
- Clicking a row while runs are ticked clears the ticks and opens that run. Ticks are page state
  (not in the URL) and are dropped on leaving the page. *(Claude's call.)*

With nothing open and nothing ticked, the right side opens the newest finished replay; with no
replays at all, it shows a short empty state with **+ New replay**.

### 3.7 Calendar or from start (owner's decision)
The compare graph has a switch next to **% return / C$ value**: **By date** and **From start**
(the owner: "add it as a switch").
- **By date:** x-axis is calendar dates, as on every other graph.
- **From start:** every line starts at the left edge; the x-axis is trading days since that run's
  start (sessions for investment replays, trading days for day replays), labelled "Day 0, 20,
  40…"; the readout shows the day number and each run's own date at that point.
- Default: **By date** when the ticked runs cover the same period, **From start** when they don't.
  *(Claude's call.)* Buy-and-hold lines follow the same axis. A single open run has no switch.

### 3.5 Starting a replay
**+ New replay** opens a form on the Replays page (in the right column, replacing what's there):
strategy (any investment or day strategy), then the fields that kind already has today — months
or trading days, stocks (strategy's / broader, with the existing warnings), starting cash CAD/USD,
settings from an account. Defaults as today. **Start** launches it; the new run appears at the
top of the list with its progress and opens on the right. If a replay is already running the form
says so and Start is disabled.

The **Replay** button on each strategy card stays, as a shortcut: it goes to `/replays` with the
form open and that strategy picked.

### 3.6 What goes away
- The replay drawer on the Strategies page (`ReplayPanel` as a drawer) — its parts move to the page.
- The replay list at the bottom of the Strategies page (both tabs), and any replay rows in the
  Strategies compare area. Strategies' compare of auto-trading accounts stays.

## 4. Data

Existing endpoints (`/api/replays`, `?kind`, `/{id}`, `/{id}/stop`, delete, `/days`, `/months`)
cover nearly all of this. The builder adds only what the page needs, for example:
- a small value series per replay for the list's trend lines, if the list rows don't carry
  enough (list rows deliberately leave out `series` today; a short, downsampled series — say up to
  60 points — is fine);
- end value and settings fields on the single-replay response if missing.
Keep list polling cheap (the last review fixed a list that recomputed buy-and-hold on every poll).

## 5. One graph style for the whole app

Every graph — Home's account value (`ValueChart`), Strategies' compare (`CompareChart`) and the
replay graphs — follows the approved replay graph:
- calm lines (2px), colours from the theme's `--series-*` tokens; the comparison/benchmark line
  (buy-and-hold) dashed and in a muted colour;
- light horizontal gridlines in `--line`, a dashed zero line for % graphs;
- value labels on the **right**, month (or date/time) labels along the bottom, in `--mute`,
  12px — text must not stretch or scale with the graph's width (the current SVGs use
  `preserveAspectRatio="none"`, which would distort text);
- a hover/touch crosshair with a readout card (date, then each line's value in its colour);
- a legend whose items toggle lines (as `CompareChart` does today);
- works in light and dark themes; keyboard and screen-reader text as the current charts have.

Home's `ValueChart` today is a 130px `lightweight-charts` area line with no axes, no gridlines and
a date-only crosshair. It takes the shared style: value labels on the right in C$, gridlines, the
readout card; one line in `--up`, a faint fill under it is allowed. Its size on Home may grow a
little to fit labels. *(Claude's call.)*

Whether this is one shared chart component or a shared style used by several is the builder's
choice; one component is preferred.

## 6. Constraints
- Everything in CLAUDE.md applies (money as Decimal on the backend; the frontend shows the strings
  the API sends; one replay at a time; REPLAY accounts stay out of live data).
- Plain, sentence-case copy; the app's existing components and tokens; no new UI or chart library
  unless the builder finds the hand-drawn SVG approach can't do the crosshair well
  (`lightweight-charts` is already a dependency).
- Frontend tests (Vitest) cover the page's states: list, open run, compare, running with Stop,
  failed, empty, the New replay form, and the strategy card shortcut. Update docs
  (`docs/replays.md`, CLAUDE.md's Replays line).

## 7. Left to the builder
- Component breakdown, how the selection is kept (URL for the open run; ticks may be local state).
- Exact widths and breakpoints, within the app's existing ones.
- Colour assignment for compared runs (stable per run while ticked).
- Whether trades sit in tabs or stacked sections under the graph.
