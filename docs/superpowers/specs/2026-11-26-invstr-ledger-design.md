# invstr Ledger design system

Approved 2026-11-26. Visual reference: `2026-11-26-invstr-ledger-mockups.html` (same folder; also published as a private artifact). The mockup page's `<style>` block is the reference CSS for tokens and parts.

## Why

The app's look (warm paper, ink buttons, serif figures) is right, but every feature added its own widgets: 12 button styles, 7 badge styles, 6 stat-tile styles, 4 segmented/tab styles, 14 font sizes, three hard-coded colours. Row actions mix filled pills, underlined links and icon links. Ledger keeps the look and reduces it to one set of parts used everywhere.

## Goals

- One token set (colour, type, space, radius, depth) in `theme.css`, light and dark.
- One set of parts: Button (primary, secondary, quiet, danger; sizes md and sm; icon button), segmented control, tabs, chart range, Tag (neutral, up, down, warn, info, claude, line), stat strip, section header, list row, notice, empty state, skeleton, overflow menu, table, field.
- Every page rebuilt from those parts, as in the mockups.
- Fix the defects found in the review (below).

## Non-goals

- No new features beyond the Watchlists data and the Accounts setup line.
- No change to trading logic, the API's existing fields, or routes (except the two additive endpoints/fields below).
- No CSS framework or component library.

## Anti-goals

- Charts or text that ignore the theme (any literal colour that only works in one theme).
- Losing keyboard or screen-reader access that exists today (roles, aria-pressed, aria labels used by the tests).
- A page that looks finished on desktop but breaks at 400px.

## Decisions (owner approved all six)

1. Bundle Source Serif 4 (400, 500) with the app via `@fontsource/source-serif-4`; Georgia stays as fallback. No outside font calls.
2. "Copy research request" moves into each row's overflow menu; the research badge stays on the row when a note exists.
3. Phone tab bar: Home, Activity, Strategies, Replays, More. More opens a sheet with Watchlists, Accounts, Settings and the status lines.
4. Accounts becomes a management page: grouped by kind, a setup line per account, rounded value, no percentage, no total row.
5. Watchlists becomes two panes (lists left, stocks right) with exchange, price, today's move, today's buy signals, held, and the accounts using the list. Needs one new backend endpoint.
6. Order of work: tokens and parts first, then one page per commit, tests passing at each commit.
7. (Added after approval, owner request) The desktop sidebar is collapsible and resizable, as a design-system feature:
   - Drag its right edge to set the width between 180 and 320px (default 208). Double-clicking the edge resets it to 208. The edge is a focusable `role="separator"` with `aria-orientation="vertical"`, `aria-valuemin/max/now`; ArrowLeft/ArrowRight change the width by 16px, Home/End jump to min/max.
   - A collapse button («, `aria-label="Collapse sidebar"` / "Expand sidebar", `aria-expanded`) turns it into a 60px icon rail. The rail shows icons only, with the link name as `title` and accessible name, account initials in the card, a single status dot (worst state) and the bell. The resize handle is hidden while collapsed.
   - Width and collapsed state are saved per browser in localStorage (`invstr.sidebar` = `{ width, collapsed }`), read safely (bad or missing values fall back to defaults). The width is applied as a CSS variable `--side-w` on the shell grid.
   - Desktop only (≥1100px). Phones keep the top bar and tab bar.

## Rules the parts enforce

- At most one primary button per view or row. Underlined text only for links that navigate.
- A row shows at most one visible action button; everything else goes in its overflow menu. Delete appears only in a menu or a drawer.
- Money and counts use tabular figures and are right-aligned in rows and tables.
- Serif only for the hero value and stat values.
- A single-value history chart's line is `--up` when the period's last value ≥ first, else `--down`. Comparison charts (replays, compare) keep series colours. Y labels sit on the left in compact form (C$66k); the last point has a dot.
- Tabs = switch views; segmented control = switch how a view is drawn, or a form choice. Both look the same (one pill track, since 2026-11-28); tabs keep tab semantics and arrow keys, and every tab row sits on its own line with a gap before the content and scrolls sideways when it does not fit.
- Filters (narrow the list in view) look nothing like either (since 2026-11-28): a `FilterBar` row (funnel icon, filters, a result line on the right) of square, dashed "Name: value ▾" buttons that open the pick-one or pick-several list (`SinglePick size="filter"`, `MultiPick trigger="filter"`, counts in the list); a filter that narrows turns blue (`--accent-soft` fill, `--accent` border) with a × that clears it. Mockups: the "Tabs vs Filters" artifact, option A2.
- Drawers put their action bar in a sticky footer at the bottom.
- Empty states say what will appear and offer the action; loading uses skeletons; errors say what went wrong and offer a way out.

## Defects to fix

- Value charts always green; y labels clipped on the right.
- All accounts holdings grid misaligned; "Show all" collides with the next heading.
- `/a/<unknown id>` shows "Loading…" while the dashboard query retries; it should say the account doesn't exist with a link to All accounts.
- Account switcher shows "Choose account" on workspace pages; Home/Activity point to "/". It should keep the last used account (`getLastAccount`).
- Accounts page shows `pct(change_pct)` where `change_pct` is already in percent (501% vs 5.01%). Removed with decision 4.
- Order ticket summary showed Est. cost equal to the share price with 102 shares typed; check whether the preview is stale and fix if so.

## Backend additions

- `GET /api/watchlists/{id}/stocks`: per stock `symbol_id, ticker, exchange, currency, price, change_pct` (from `quotes.quotes_for`), `buy_signals` (count of NEW BUY signals with `replay_id IS NULL` on the latest OK run's `market_date`), `held_in` (names of non-REPLAY accounts with an OPEN position), and top-level `used_by` (names of non-REPLAY accounts whose `watchlists_all` is true or whose `watchlist_ids` contains the id).
- `GET /api/accounts/summary` rows (not the total row) gain `setup`: `{strategy_count, watchlists_all, watchlist_count, scan_on, scan_markets, scan_top_n, auto_trade, day: {max_open_positions, max_trades_per_day} | null}`.

## Left to the builder

Exact CSS values not shown in the mockups, file split of the parts, copy for empty states not given in the mockups (same voice: plain, says what to do next), how old class names are removed once unused.
