# invstr Ledger Design System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the frontend's piecemeal widgets with one token set and one set of parts, rebuild every page from them as in the approved mockups, and fix the defects found in the UI review.

**Architecture:** Tokens live in `frontend/src/theme.css` (new names, old names kept as aliases until the last task). Parts are small React components in `frontend/src/components/ui/` with their CSS in `frontend/src/ledger.css`, imported by `styles.css`. Pages migrate one per task; each task deletes the CSS it made dead. Two additive backend endpoints/fields feed Watchlists and Accounts.

**Tech Stack:** React 19, TypeScript, Vite, Vitest + Testing Library; FastAPI + SQLAlchemy + pytest.

**Spec:** `docs/superpowers/specs/2026-11-26-invstr-ledger-design.md`, visual reference `docs/superpowers/specs/2026-11-26-invstr-ledger-mockups.html` (its `<style>` is the reference CSS for tokens and parts; copy values from it).

## Global Constraints

- Tokens (light / dark) exactly as in the mockup `:root` and dark blocks: `--paper #faf9f6/#121316`, `--surface #ffffff/#1a1b1f`, `--sunken #f2f0eb/#22242a`, `--rule #e7e4dc/#2b2d33`, `--rule-strong #d3cfc4/#3d4048`, `--ink #1c1d1f/#ececec`, `--ink-2 #5f5d58/#a9abb2`, `--ink-3 #8f8c85/#7d8088`, `--up #1d7f47/#3cc777`, `--down #c23b33/#ff6b61`, `--warn #a86d12/#e3a640`, `--accent #2d5d93/#7aa7dc`, `--claude #b85c38/#e08a68`, `--on-ink #ffffff/#121316`. Series tokens `--series-1..6` unchanged.
- Type scale only: 11 (label, caps, .06em tracking), 12 (meta), 13 (small), 14 (body), 16 (title), 20 (page), 22 (stat, serif), 40 (hero, serif; 34 on phones). Serif = `"Source Serif 4", Georgia, "Times New Roman", serif`, used only for hero and stat values.
- Spacing 4/8/12/16/24/32/48; radii 8 (controls), 12 (boxes), 999 (pills, buttons, tags, segments).
- Every digit that can line up uses `font-variant-numeric: tabular-nums`.
- No literal colour in component CSS or TSX except `#fff` on `--down`/`--warn` fills; no colour defined only inside a dark block.
- Keep all existing roles, `aria-pressed`, `aria-label`s and accessible names unless a task says otherwise; tests query by them.
- Copy: plain, active, says what happens; no em-dash asides. Phone layout must work at 400px with no horizontal page scroll.
- Money stays `Decimal` strings from the API; formatting through `format.ts`.
- Frontend tests: `cd frontend && npm test -- --run`; build: `npm run build`. Backend: `cd backend && .uv/bin/uv run pytest -q` and `.uv/bin/uv run ruff check .`.
- One commit per task, all tests green before committing.

## Review Focus

1. A value chart whose period is flat (first == last) or has a single point: line takes `--up`, no crash, empty message as today.
2. Overflow menus: Escape and outside click close them, focus returns to the ⋯ button, only one open at a time per list; tested in Task 2.
3. Account switcher with no last account stored, or a stored id that was deleted: falls back to the first account, never "Choose account" when accounts exist; tested in Task 5.
4. Watchlist endpoint with a stock that has no bars (price null) and no OK run yet (buy_signals 0); tested in Task 13.
5. Drawer footer on a phone-height viewport with a long form: the footer stays visible and the body scrolls; tested by class/structure in Task 4, checked by eye in the final task.

---

### Task 1: Tokens and the bundled serif

**Files:**
- Modify: `frontend/src/theme.css`, `frontend/src/styles.css:1-12`, `frontend/src/main.tsx`, `frontend/package.json`
- Test: `frontend/src/theme.test.ts`

**Interfaces:**
- Produces: CSS custom properties listed in Global Constraints plus `--serif`, `--sans`, `--t-label … --t-hero`, `--s1 … --s7`, `--r-ctl`, `--r-box`, `--r-pill`, `--shadow-pop`, `--shadow-drawer`. Aliases kept for now: `--bg: var(--paper)`, `--panel: var(--surface)`, `--soft: var(--sunken)`, `--line: var(--rule)`, `--mute: var(--ink-2)`, `--dn: var(--down)`, `--btn: var(--ink)`, `--btn-ink: var(--on-ink)`.

- [ ] **Step 1: Write failing tests** in `theme.test.ts` that read `theme.css?raw` and assert: bare `:root` defines every new token; both dark blocks (`:root:not([data-theme="light"])` inside `prefers-color-scheme: dark`, and `:root[data-theme="dark"]`) redefine `--paper` as `#121316` and `--accent` as `#7aa7dc`; `--serif` starts with `"Source Serif 4"`.
- [ ] **Step 2: Run** `npm test -- --run src/theme.test.ts`; expect FAIL on the missing tokens.
- [ ] **Step 3: Implement.** Rewrite `theme.css` with the new tokens and the aliases; `npm install --save-exact @fontsource/source-serif-4` and import `@fontsource/source-serif-4/400.css` and `/500.css` in `main.tsx`; body font `var(--t-body)/1.5 var(--sans)`; `.big` becomes `font: 500 var(--t-hero)/1.05 var(--serif)` with `tabular-nums` (34px under 700px).
- [ ] **Step 4: Run** `npm test -- --run` and `npm run build`; expect PASS and a build with the font files in `dist/assets`.
- [ ] **Step 5: Commit** `feat(ui): Ledger tokens and bundled Source Serif 4`.

### Task 2: The parts

**Files:**
- Create: `frontend/src/ledger.css`, `frontend/src/components/ui/{Button.tsx,Seg.tsx,Tabs.tsx,Tag.tsx,Stats.tsx,Section.tsx,Row.tsx,Notice.tsx,Empty.tsx,Skeleton.tsx,OverflowMenu.tsx,index.ts}`
- Modify: `frontend/src/styles.css` (import `./ledger.css` after the theme)
- Test: `frontend/src/components/ui/ui.test.tsx`

**Interfaces (all exported from `components/ui/index.ts`):**
- `Button(props: ButtonHTMLAttributes & { kind?: "primary"|"secondary"|"quiet"|"danger"; size?: "md"|"sm"; icon?: IconName; block?: boolean })` → `<button class="btn btn-{kind} [btn-sm] [btn-block]">`, default kind secondary, `type="button"` unless given.
- `IconButton({ icon: IconName; label: string; ...button attrs })` → `.btn.btn-icon` with `aria-label={label}`.
- `Seg<T extends string>({ label: string; value: T; options: { value: T; label: ReactNode; count?: number }[]; onChange(v: T): void; block?: boolean })` → `div.seg[role=group][aria-label]` of buttons with `aria-pressed`.
- `Range({ value: HistoryRange; onChange })` → `.range[role=group][aria-label="Chart range"]` over `RANGES` from `valueBits.tsx`.
- `Tabs<T extends string>({ label: string; value: T; tabs: { value: T; label: ReactNode }[]; onChange })` → `div.tabs[role=tablist]` with `role=tab` + `aria-selected`.
- `Tag({ tone?: "neutral"|"up"|"down"|"warn"|"info"|"claude"|"line"; title?: string; children })` → `span.tag.tag-{tone}`.
- `StatStrip({ children })`, `Stat({ label: string; value: ReactNode; sub?: ReactNode; tone?: "up"|"down"; meter?: { pct: number; warnAt?: number } })` → `.stats > .stat` with `.stat-label`, `.stat-value`, `.stat-sub`, `.meter` (amber at or above `warnAt`, default 75).
- `SectionHead({ title: string; count?: ReactNode; children?: ReactNode })` → `.sec-head` with `h3`, `.count`, `.act` for children.
- `Row({ title: ReactNode; meta?: ReactNode[]; num?: ReactNode; sub?: ReactNode; actions?: ReactNode; lead?: ReactNode; selected?: boolean; id?: string; onOpen?: () => void; openLabel?: string })` → `.row` grid; when `onOpen`, the identity+number area is a `button` with `aria-label={openLabel}`; meta items joined with `.sep` dots.
- `Notice({ tone?: "idle"|"ok"|"warn"|"bad"; title: string; children?: ReactNode; action?: ReactNode })` → `.notice[.warn|.bad]` with a state dot; `role="status"` (bad: `role="alert"`).
- `Empty({ title: string; children?: ReactNode; action?: ReactNode })`; `Skeleton({ lines?: number })` (`aria-busy` wrapper, `aria-label="Loading"`).
- `OverflowMenu({ label: string; items: ({ label: string; icon?: IconName; onSelect(): void; danger?: boolean; disabled?: boolean } | "sep")[] })` → `IconButton icon="more"` with `aria-haspopup="menu"`, `aria-expanded`; a `div.menu[role=menu]` of `role=menuitem` buttons.
- Add `more` and `chevronDown` paths to `Icon.tsx`.

- [ ] **Step 1: Write failing tests** in `ui.test.tsx`: `Seg` marks only the chosen option `aria-pressed="true"` and calls `onChange("b")` on click; `Tag tone="claude"` has class `tag-claude`; `Stat` with `meter={{ pct: 80 }}` renders a meter with class `warn`; `OverflowMenu` opens on click, closes on Escape and returns focus to the ⋯ button, closes on a click outside, calls `onSelect` and closes, renders `danger` items with class `danger`; `Row` with `onOpen` exposes a button named by `openLabel`.
- [ ] **Step 2: Run** `npm test -- --run src/components/ui`; expect FAIL (modules missing).
- [ ] **Step 3: Implement** the components and `ledger.css` from the mockup's component CSS (sections "THE PROPOSED COMPONENTS"); phone sizes: under 700px `.btn-sm` and `.btn-icon` are 36px tall, `.row-act` gap 4px.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(ui): Ledger parts (button, seg, tabs, tag, stats, row, notice, empty, menu)`.

### Task 3: Charts follow the sign, labels on the left

**Files:**
- Modify: `frontend/src/components/LineChart.tsx`, `frontend/src/components/ValueChart.tsx`, `frontend/src/format.ts`
- Test: `frontend/src/components/LineChart.test.tsx`, `frontend/src/components/ValueChart.test.tsx`, `frontend/src/format.test.ts`

**Interfaces:**
- Produces: `cadCompact(v: number): string` in `format.ts` ("C$66k", "C$1.2M", "C$950", "-C$3k"; one decimal only below 10 of the unit, trailing ".0" dropped). `LineChartProps.endDot?: boolean`. `ValueChart` picks `color` = `var(--up)` when last ≥ first else `var(--down)` and passes `endDot`.

- [ ] **Step 1: Write failing tests:** `cadCompact(66534) === "C$67k"`, `cadCompact(1_234_000) === "C$1.2M"`, `cadCompact(-3000) === "-C$3k"`, `cadCompact(950) === "C$950"`; LineChart y-axis `text` elements have `x` less than the plot's left edge and `text-anchor="end"`; with `endDot` there is a `circle[data-end]` at the last point; ValueChart with points 100 → 90 draws its polyline with `stroke="var(--down)"`, 100 → 100 with `var(--up)`.
- [ ] **Step 2: Run** the three test files; expect FAIL.
- [ ] **Step 3: Implement.** Swap paddings to `PAD_L = 56, PAD_R = 8`; y labels at `PAD_L - 8`, anchor end, `fontSize 11`, fill `var(--ink-3)`; grid stroke `var(--rule)`; x labels fill `var(--ink-3)` size 11; area opacity 0.08; `endDot` draws `circle[data-end] r=3.5` in the line colour with a `var(--paper)` 2px stroke. ValueChart uses `cadCompact` for y and keeps `cadWhole` in the readout (add `readoutFormat?: (v) => string` to LineChart, defaulting to `yFormat`).
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS (existing readout tests unchanged).
- [ ] **Step 5: Commit** `fix(charts): colour by period sign, compact left labels, end dot`.

### Task 4: Drawer footer

**Files:**
- Modify: `frontend/src/components/Drawer.tsx`, `frontend/src/ledger.css`
- Test: `frontend/src/components/Drawer.test.tsx`, `frontend/src/components/OrderTicket.test.tsx:330-334`, `frontend/src/pages/HomeTicket.test.tsx`

**Interfaces:**
- Produces: the drawer's action slot renders as `div.drawer-foot` after `.drawer-body`, sticky at the bottom; `DrawerActions` API unchanged. The close button uses `IconButton icon="x" label="Close"` (class `drawer-x` kept for the focus rule).

- [ ] **Step 1: Update tests:** Drawer test asserts actions render inside `.drawer-foot` and that `.drawer-foot` is the dialog's last child; OrderTicket test line 334 queries `.drawer-foot` instead of `.drawer-actions`.
- [ ] **Step 2: Run** those tests; expect FAIL.
- [ ] **Step 3: Implement.** Drawer becomes a flex column (`.drawer-top` / scrolling `.drawer-body` / `.drawer-foot` with `border-top: 1px solid var(--rule)`, `padding: 12px 20px calc(12px + env(safe-area-inset-bottom, 0px))`, `display:flex; gap:8px; flex-wrap:wrap; justify-content:flex-end`); `.drawer-foot:empty { display:none }`; `.spacer` children go to the left (`margin-right:auto`). Primary buttons in footers grow to full width under 700px.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(ui): drawer actions in a sticky footer`.

### Task 5: Shell and navigation

**Files:**
- Modify: `frontend/src/components/Shell.tsx`, `frontend/src/components/Status.tsx`, `frontend/src/components/Notifications.tsx` (bell placement only), `frontend/src/styles.css` (shell section), `frontend/src/pages/Accounts.tsx` (drop the phone-only Settings link)
- Create: `frontend/src/components/MoreSheet.tsx`
- Test: `frontend/src/components/Shell.test.tsx`, `frontend/src/components/Status.test.tsx`

**Interfaces:**
- Consumes: `getLastAccount()` / `setLastAccount()` from `account.ts`; `Button`, `IconButton` from Task 2.
- Produces: sidebar `nav[aria-label="Main"]` with two groups labelled "This account" (Home, Activity) and "Workspace" (Strategies, Watchlists, Replays, Accounts, Settings), each link with an icon; `AccountSwitcher` resolves the current account as: route account → last account if it still exists → first account; button text shows kind label and full name (wraps to two lines) plus value and today's change. Phone `nav[aria-label="Tabs"]` has exactly Home, Activity, Strategies, Replays and a "More" button that opens `MoreSheet` (a `Drawer` titled "More" with Watchlists, Accounts, Settings links and `StatusBlock`).
- Add icons to `Icon.tsx`: `home`, `activity`, `star`, `strategy`, `replay`, `account` (paths from the mockup's `<symbol>`s).

- [ ] **Step 1: Write failing tests:** on `/strategies` with last account 3 stored, the switcher button reads "Investing" and the account-3 name, and the Home link's href is `/a/3`; with a stored id that no longer exists, it shows the first account; the phone tab bar has 5 items and "More" opens a dialog containing links "Watchlists", "Accounts", "Settings"; Run now is a `button` with class `btn btn-secondary btn-sm`.
- [ ] **Step 2: Run** `npm test -- --run src/components/Shell.test.tsx src/components/Status.test.tsx`; expect FAIL.
- [ ] **Step 3: Implement** per the "Shell and navigation" mockup: bell beside the logo, bordered account card, grouped nav, status lines with right-aligned times. On `/all` the card reads "Overview · All accounts" and "This account" is hidden.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(shell): grouped nav, persistent account, 5-tab phone bar with More`.

### Task 5b: Collapsible, resizable sidebar

**Files:**
- Create: `frontend/src/components/useSidebar.ts`, `frontend/src/components/SideResizer.tsx`
- Modify: `frontend/src/components/Shell.tsx`, `frontend/src/components/Status.tsx` (rail dot), `frontend/src/styles.css` (shell grid uses `var(--side-w)`)
- Test: `frontend/src/components/useSidebar.test.ts`, `frontend/src/components/Shell.test.tsx`

**Interfaces:**
- Consumes: Task 5 Shell structure; `IconButton`.
- Produces: `SIDE_MIN = 180`, `SIDE_MAX = 320`, `SIDE_DEFAULT = 208`, `SIDE_RAIL = 60`, `SIDE_STEP = 16`; `readSidebar(): { width: number; collapsed: boolean }` (localStorage key `invstr.sidebar`, clamps width, defaults on any error or bad value); `useSidebar(): { width; collapsed; setWidth(n: number): void; toggle(): void; reset(): void }` (persists on change, clamps). `SideResizer({ width, onWidth, onReset })` renders `div[role=separator][aria-orientation=vertical][aria-label="Resize sidebar"][tabindex=0]` with `aria-valuemin/max/now`, pointer drag (pointer capture), double-click reset, keys ArrowLeft/ArrowRight ±16, Home/End.
- Shell sets `style={{ "--side-w": collapsed ? "60px" : `${width}px` }}` and class `side-collapsed`; the collapsed rail hides labels (kept as `aria-label` and `title` on each link), shows account initials, and replaces the status block with one dot whose tone is the worst status (`StatusDot` exported from `Status.tsx`).

- [ ] **Step 1: Write failing tests:** `readSidebar()` returns defaults when storage is empty, holds `"oops"`, or throws; clamps `{width: 999}` to 320; `useSidebar().setWidth(100)` stores 180. In Shell (desktop, matchMedia stubbed to ≥1100px): ArrowRight on the separator raises `aria-valuenow` from 208 to 224, End sets 320, a double-click resets to 208; "Collapse sidebar" sets `aria-expanded="false"`, hides the separator, keeps the "Strategies" link reachable by its accessible name, and the state survives a remount.
- [ ] **Step 2: Run** `npm test -- --run src/components/useSidebar.test.ts src/components/Shell.test.tsx`; expect FAIL.
- [ ] **Step 3: Implement** per the "Collapsible, resizable sidebar" mockup. The handle is an 8px hit area over the sidebar's right border, with a 2px `--accent` highlight on hover, focus or drag and `cursor: col-resize`. Skip the width transition under `prefers-reduced-motion`. Below 1100px nothing renders.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(shell): collapsible and resizable sidebar`.

### Task 6: Investing home

**Files:**
- Modify: `frontend/src/pages/InvestingHome.tsx`, `frontend/src/components/SignalList.tsx`, `frontend/src/components/HoldingsList.tsx`, `frontend/src/components/ScanStrip.tsx` (strip only, not the picks drawer), `frontend/src/components/ResearchBadge.tsx`, `frontend/src/pages/Home.tsx`
- Create: `frontend/src/components/BuySearch.tsx`
- Test: `frontend/src/pages/Home.test.tsx`, `frontend/src/components/HoldingsList.test.tsx`, `frontend/src/components/Research.test.tsx`, `frontend/src/components/ScanStrip.test.tsx`

**Interfaces:**
- Consumes: Task 2 parts, Task 3 `ValueChart`.
- Produces: `BuySearch({ onPick(symbol: TicketSymbol): void; onClose(): void })`: a Drawer titled "Buy a stock" holding the existing search form and results. `SignalList` rows use `Row`: title = ticker + research `ResearchBadge` (when a note exists), meta = `[strategy_name, indicator text, sizing text]`, num = close in the stock's currency with "last close", actions = primary sm "Buy"/secondary "Sell" (or secondary "View" plus `Tag tone="warn"` "No room" when `!fundable`) and an `OverflowMenu` labelled `More for {ticker}` with "Skip today" and, when no note, "Copy research request". `HoldingsList` rows: tags inline, one sell-check line with a state dot, num = value with change and percent, `OverflowMenu` `Menu for {ticker}` with Sell, Edit stop, Plan, Copy research request. `CopyRequestLink` is deleted.

- [ ] **Step 1: Update/write failing tests:** header has a "Buy" button that opens a dialog named "Buy a stock"; the stats region shows labels "Buying power", "CAD cash", "USD cash", "Invested" (Invested = total − CAD cash − USD cash in CAD, computed with the account's `usd_cad`; its sub line includes "FX fees"); a signal row has no visible "Copy research request" button, and its menu "More for CNQ" contains "Skip today" and "Copy research request"; an unfundable signal shows "No room" and a "View" button; `/a/999` (not in accounts) shows an alert "No account 999" with a link "Go to All accounts" without waiting for the dashboard query; existing `#holding-<id>` tests still pass on `.row`.
- [ ] **Step 2: Run** the listed tests; expect FAIL.
- [ ] **Step 3: Implement** per the "Investing home" mockup (sections A–F). Scan strip becomes a full-width `Notice` above the two columns ("Turn on" opens account settings). Open orders use `Row` with a quiet "Cancel" action. Loading state uses `Skeleton`.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(home): investing home on Ledger parts; research copy in row menus`.

### Task 7: Order ticket

**Files:**
- Modify: `frontend/src/components/OrderTicket.tsx`
- Test: `frontend/src/components/OrderTicket.test.tsx`

**Interfaces:**
- Consumes: Task 4 footer, Task 2 `Seg` (`label="Side"`, `label="Order type"`), `Button kind="primary" block`.

- [ ] **Step 1: Write failing tests:** the price renders as the drawer headline with today's change; the exchange/currency is a `Tag`; summary rows in order "Est. cost", "Commission", total ("Total in CAD"), "Buying power after"; "Review buy" is inside `.drawer-foot`; typing 102 shares and waiting past the debounce shows Est. cost for 102 shares (a fresh preview), not the 1-share figure.
- [ ] **Step 2: Run**; expect FAIL. If the stale-preview test passes already, keep it as a guard and note the earlier screenshot was mid-debounce.
- [ ] **Step 3: Implement** per the "Order ticket" mockup; add "Paper trade · nothing is sent to IBKR" under the button; if the preview is stale, disable the button until the preview matches the typed request (the existing `stale` flag) and show a skeleton in the summary meanwhile.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(ticket): quote headline, ordered summary, commit button at the bottom`.

### Task 8: Day trading home

**Files:**
- Modify: `frontend/src/pages/DayHome.tsx`, `frontend/src/components/day/DayStrip.tsx`, `frontend/src/components/day/DayPositions.tsx`, `frontend/src/components/day/DayTrades.tsx`, `frontend/src/components/DayLog.tsx`
- Test: `frontend/src/pages/DayHome.test.tsx`

**Interfaces:**
- Consumes: `StatStrip`/`Stat` with `meter`, `Notice`, `Empty`, `Tag`, `Range`.
- Produces: header title carries `Tag tone="up"` "Market open" or neutral "Market closed" (from `marketOpen`), subtitle = existing `priceLine`; limits as `Stat`s with meters (loss used / limit, trades / max, open / max); log is a feed of `time` + sentence, warnings in `--warn`.

- [ ] **Step 1: Write failing tests:** the title shows "Market open" during market hours (fake timers at a weekday 11:00 Toronto); the "Trades" stat has a meter; with no positions the empty state says "No open positions" and offers a "Buy" button; log events with `kind` "DATA" render with class `wn`.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** per the "Day trading home" mockup; the log column is `minmax(0,1fr)` beside `1.5fr` on desktop and stacks under 900px (drop the vertical toggle and its localStorage key).
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(day): day home on Ledger parts with limit meters and readable log`.

### Task 9: All accounts

**Files:**
- Modify: `frontend/src/pages/AllAccounts.tsx`, `frontend/src/components/overview/AccountsTable.tsx`, `frontend/src/styles.css` (remove `.allholdings`, `.allattn`)
- Test: `frontend/src/pages/AllAccounts.test.tsx`

- [ ] **Step 1: Write failing tests:** the kind filter is a group "Show accounts" of `aria-pressed` buttons in the header; holdings render as a table with column headers Stock, Held in, Shares, Value, Today; with no attention items there is no "Needs attention" heading; with items, they render above the accounts table.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** per the "All accounts" mockup; table class `tbl`, shaded group rows, names as bold links without underline; keep the phone two-line layout of the accounts table.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `fix(overview): aligned holdings table, attention on top only when needed`.

### Task 10: Activity

**Files:**
- Modify: `frontend/src/pages/Activity.tsx`, `frontend/src/styles.css` (remove `.act-*` rules now unused)
- Test: `frontend/src/pages/Activity.test.tsx`

- [ ] **Step 1: Update tests** to expect the period `Seg` (label "Period") inside the page header next to "Export CSV", the summary as a `StatStrip`, and the type filter as a `Seg` labelled "Show".
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** with `Row lead={icon}`; Claude icon uses `--claude`; deposits show a signed, coloured amount.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `refactor(activity): Ledger parts`.

### Task 11: Strategies

**Files:**
- Modify: `frontend/src/pages/Strategies.tsx`
- Test: `frontend/src/pages/Strategies.test.tsx`, `frontend/src/pages/StrategiesDay.test.tsx`

**Interfaces:**
- Consumes: `listReplays` (existing API) to find each strategy's latest DONE replay (`return_pct`, buy-and-hold `return_pct` when present).
- Produces: `Tabs label="Kind"` (Investing / Day trading with counts) and `Seg label="Show"` (All / In use / Not assigned); cards in a 2-column grid (1 under 700px) with labelled Buy / Sell / Stop rules, account `Tag tone="line"`s or a warn tag "Not assigned to an account", footer with open value and closed trades or "Replay N mo" result, a visible secondary "Replay" button, and an `OverflowMenu` `More for {name}` with Edit rules (or "Duplicate to change" when locked), Duplicate, Test in a new account, Archive/Restore, Delete… (danger; hidden when the strategy has traded). The Delete confirmation stays inline in the card.

- [ ] **Step 1: Update tests:** card actions other than Replay and the Active switch are reachable only through the menu; "Not assigned" filter shows only cards with no accounts; a locked strategy shows `Tag tone="warn"` "Rules locked".
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** per the "Strategies" mockup; Compare and scorecard sections below keep their content and use `SectionHead` + `tbl`.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `feat(strategies): comparable cards, filters, actions in a menu`.

### Task 12: Replays

**Files:**
- Modify: `frontend/src/components/replays/{ReplayRun.tsx,RunHeadline.tsx,RunSidePanel.tsx,ReplayList.tsx}`, `frontend/src/components/replays/trades/ReplayTradesSection.tsx`, `frontend/src/pages/Replays.tsx`
- Test: the matching `*.test.tsx` files

- [ ] **Step 1: Update tests:** currency and graph-unit switches are `Seg`s (labels "Show returns in", "Graph shows"); the trade-markers toggle is a secondary sm `Button` with `aria-pressed`, named "Trade markers", placed beside the legend rather than inside the unit `Seg`; the headline is a `StatStrip` with "Replay", "Buy-and-hold" (value "n/a" plus the reason when absent), "Largest drop", "Win rate"; measures and settings render under a "Settings used" tab beside Summary / Table / Timeline, and the folding side panel is gone.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement** per the "Replays" mockup; list rows use `Row` compact with the spark and right-aligned return; the kind filter becomes a `Seg` in the list's `SectionHead`.
- [ ] **Step 4: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 5: Commit** `refactor(replays): Ledger toggles, stat headline, settings tab`.

### Task 13: Watchlists data and two-pane page

**Files:**
- Modify: `backend/invstr/api/routes_watchlists.py`, `backend/invstr/services/watchlists.py`, `frontend/src/api.ts`, `frontend/src/pages/Watchlists.tsx`
- Test: `backend/tests/api/test_api.py`, `frontend/src/pages/Watchlists.test.tsx`

**Interfaces:**
- Produces (backend): `watchlist_stocks(s: Session, watchlist_id: int, now: datetime) -> dict` in `services/watchlists.py` returning `{"id", "name", "used_by": list[str], "stocks": [{"symbol_id", "ticker", "exchange", "currency", "price": str|None, "change_pct": float|None, "buy_signals": int, "held_in": list[str]}]}` (stocks by ticker; raises `LookupError` for an unknown id). Route `GET /api/watchlists/{watchlist_id}/stocks` (404 on unknown). Rules as in the spec's Backend additions.
- Produces (frontend): `getWatchlistStocks(id: number): Promise<WatchlistStocks>` and the matching interface in `api.ts`.

- [ ] **Step 1: Write failing backend test** `test_watchlist_stocks`: a list with AAA (a NEW BUY signal on the latest OK run date, held OPEN in account 1) and BBB (no bars, no signal); expect AAA `buy_signals == 1`, `held_in == [<account 1 name>]`, BBB `price is None`, `change_pct is None`, `buy_signals == 0`, `held_in == []`; `used_by` contains account 1 (all watchlists by default) and excludes a REPLAY account; a replay signal (`replay_id` set) is not counted; unknown id → 404.
- [ ] **Step 2: Run** `.uv/bin/uv run pytest tests/api/test_api.py -k watchlist_stocks -q`; expect FAIL (404 route missing).
- [ ] **Step 3: Implement** the service (one query per concern; `quotes_for` for prices; latest OK run like `refresh_latest_signals`) and the route.
- [ ] **Step 4: Run** `.uv/bin/uv run pytest -q && .uv/bin/uv run ruff check .`; expect PASS.
- [ ] **Step 5: Write failing frontend tests:** the lists pane shows each list with "N stocks"; choosing one shows a table with columns Stock, Price, Today, Signals, Held; "Add a stock" search adds through `addWatchlistItem`; each row has a remove button named `Remove {ticker}`; the footer names the accounts using it; the subtitle reads "Accounts choose which lists their strategies may buy from."; Import CSV and Delete live in the list's `OverflowMenu` (Import opens the existing CSV drawer; Delete confirms inline, not with `confirm()`).
- [ ] **Step 6: Run** `npm test -- --run src/pages/Watchlists.test.tsx`; expect FAIL.
- [ ] **Step 7: Implement** per the "Watchlists" mockup; under 700px the panes stack (list picker becomes a `Seg`-style select row above the table).
- [ ] **Step 8: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 9: Commit** `feat(watchlists): stocks endpoint and two-pane page with prices and signals`.

### Task 14: Accounts management page

**Files:**
- Modify: `backend/invstr/services/accounts.py`, `frontend/src/api.ts` (`SummaryRow.setup`), `frontend/src/pages/Accounts.tsx`
- Create: `frontend/src/accountSetup.ts`
- Test: `backend/tests/api/test_api.py`, `frontend/src/pages/Accounts.test.tsx`, `frontend/src/accountSetup.test.ts`

**Interfaces:**
- Produces (backend): `summary_rows` adds `setup` (shape in the spec) to account rows, `None` on the total row.
- Produces (frontend): `setupLine(setup: AccountSetup, watchlistNames: string[]) -> string[]`, e.g. `["2 strategies", "all watchlists", "scan off", "auto trading off"]`, `["4 strategies", "Main + scan US, CA top 20", "auto trading on"]`, `["1 strategy", "scan US top 10", "max 5 open, 10 trades a day"]`.

- [ ] **Step 1: Write failing backend test** `test_summary_rows_carry_setup`: account 1 row has `setup.watchlists_all is True`, `setup.auto_trade is False`, `setup.day is None`; a DAY account row has `setup.day == {"max_open_positions": 5, "max_trades_per_day": 10}`; the total row has `setup is None`.
- [ ] **Step 2: Run** it; expect FAIL. **Step 3: Implement.** **Step 4: Run** the backend suite and ruff; expect PASS.
- [ ] **Step 5: Write failing frontend tests:** `setupLine` returns the three examples above; the page shows sections "Investing" and "Day trading" with counts, no total row, no percentage text, each row with a "Settings" button (accessible name includes the account name) and a menu `More for {name}` containing Import (investing only), and Delete… (opens the existing delete flow in `AccountPanel`).
- [ ] **Step 6: Run**; expect FAIL. **Step 7: Implement** per the "Accounts" mockup; values rounded with `cadWhole`. **Step 8: Run** `npm test -- --run`; expect PASS.
- [ ] **Step 9: Commit** `feat(accounts): management page with setup lines; drop the double-scaled percent`.

### Task 15: Settings, remaining pages, cleanup

**Files:**
- Modify: `frontend/src/pages/Settings.tsx`, `frontend/src/pages/Import.tsx`, `frontend/src/pages/WealthsimpleImport.tsx`, `frontend/src/components/{AccountPanel,PlanEditor,PlanCard,ScanPicks,BracketTicket,StocksSetting,Notifications,ResearchNote,DayStrategyForm}.tsx` (class swaps only), `frontend/src/theme.css` (remove aliases), `frontend/src/styles.css`, `CLAUDE.md`
- Test: `frontend/src/pages/Settings.test.tsx`, `frontend/src/components/Notifications.test.tsx:55-56`, all suites

- [ ] **Step 1: Write failing tests:** Settings shows sections "Look" and "IBKR and new accounts"; run history results render as tags ("OK", "Incomplete"); retries of the same market day are folded under the day's final run (a "2 earlier tries" toggle); a test reads `styles.css?raw` + `ledger.css?raw` and asserts none of `.pill`, `.nbtn`, `.act-btn`, `.tile`, `.dstat`, `.tr-pill`, `.research-copy`, `button.link`, `rgba(128` remain, and `theme.css` no longer defines `--soft`, `--mute`, `--btn`.
- [ ] **Step 2: Run**; expect FAIL.
- [ ] **Step 3: Implement:** Settings per the mockup; swap every remaining old class to the parts (Notifications primary action → `Button kind="primary" size="sm"`, update its test to the new class); delete dead CSS; replace alias usages with the new tokens and remove the aliases.
- [ ] **Step 4: Run** `npm test -- --run && npm run build`; expect PASS.
- [ ] **Step 5: Check by eye** with the dev servers (`npm run dev`, backend per CLAUDE.md): every page at 1440px and 400px, light and dark, against the mockups; a long drawer form at 400×700 keeps its footer visible. Fix what's off.
- [ ] **Step 6: Update `CLAUDE.md`**: add one Architecture bullet "UI (Ledger): tokens in `theme.css`, parts in `components/ui/` + `ledger.css`; rules: one primary per view, one visible row action plus ⋯, tabular numbers, value charts coloured by period sign, drawer actions in the footer; spec `docs/superpowers/specs/2026-11-26-invstr-ledger-design.md`", and mention `GET /api/watchlists/{id}/stocks` and summary `setup`.
- [ ] **Step 7: Commit** `refactor(ui): finish Ledger migration, remove old styles and token aliases`.
