# Account settings page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move account settings from the `AccountPanel` drawer to a full page at `/a/:accountId/settings` with a section list, plain-language examples, one Save bar and a leave guard.

**Architecture:** Frontend only. Pure form logic (errors, changes, nav values, examples) in `components/settings/settingsForm.ts`; one component per section in `components/settings/`; the page `pages/AccountSettings.tsx` owns the form state, baseline, save and leave guard. The app moves from `BrowserRouter` to a data router (one splat route rendering `<App/>`) so `useBlocker` works.

**Tech Stack:** React 18 + TypeScript, react-router-dom 7.18, TanStack Query, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-29-invstr-account-settings-page-design.md` (mockups next to it). All copy strings come from the spec verbatim.

## Global Constraints

- Ledger UI rules (CLAUDE.md "UI (Ledger)"): colours only via tokens in `theme.css`; no native `<select>`; `Seg` for form choices, `MultiPick`/`SinglePick` for picks; one primary action per view ("Save changes"); tabular numbers; tests pick with `pick()`/`picked()` from `src/testing/pick.ts`.
- No backend changes. Use existing API functions in `src/api.ts`: `getAccountSettings`, `patchAccount`, `getDaySettings`, `patchDaySettings`, `getDashboard`, `deposit`, `convert`, `deleteAccount`, `getWatchlists`, `getDayScans`, `getStrategiesFull`, `getDayStrategies`.
- Keep `validate` rules identical to today's `AccountPanel.validate` (same messages), only mapped to fields.
- Commands (run in `frontend/`): `npm test -- --run`, `npm run build`.
- Commit after each task with a conventional message ending in `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Account switch while on the page (`/a/1/settings` → `/a/2/settings` via the switcher): form must reset to the new account (key the page by id), and unsaved changes on account 1 must trigger the leave dialog.
2. Save then navigate: after a successful save the guard must not fire (baseline updated before navigation).
3. A day account: Save must PATCH both `/api/accounts/<id>` and `/api/accounts/<id>/day-settings`; a day-limit error blocks both.
4. Opening `/a/<id>/settings#delete` from the Accounts menu scrolls to the Delete card even though data loads asynchronously (scroll after the cards render).
5. Phone width (400px): pills row scrolls sideways, no horizontal page scroll, Save bar above the tab bar.

---

### Task 1: Data router and leave guard

**Files:**
- Modify: `frontend/src/main.tsx`
- Create: `frontend/src/useLeaveGuard.ts`, `frontend/src/testing/router.tsx`
- Test: `frontend/src/useLeaveGuard.test.tsx`

**Interfaces:**
- Produces: `useLeaveGuard(dirty: boolean): { blocked: boolean; stay: () => void; leave: () => void }` — blocks in-app navigation to a different `pathname` while `dirty` (hash/search-only changes pass); while `dirty`, a `beforeunload` listener calls `preventDefault()`. `leave()` proceeds the blocked navigation, `stay()` resets it.
- Produces: `renderRoutes(routes: RouteObject[], path: string, qc?: QueryClient)` in `src/testing/router.tsx` — renders a `createMemoryRouter` inside a `QueryClientProvider` (new client with `retry: false` when none given); returns the Testing Library result plus `router`.

- [ ] **Step 1:** Write `useLeaveGuard.test.tsx`: a component with a dirty toggle and links. Tests: `"blocks leaving to another page while dirty and leave() proceeds"`, `"stay() keeps the page"`, `"a hash change on the same page is never blocked"`, `"not dirty never blocks"`, `"beforeunload is prevented only while dirty"` (dispatch a cancelable `beforeunload` Event and check `defaultPrevented`). Use `renderRoutes`.
- [ ] **Step 2:** Run `npm test -- --run src/useLeaveGuard.test.tsx`; expect failures (module missing).
- [ ] **Step 3:** Implement `useLeaveGuard` with `useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)` and the `beforeunload` effect; `testing/router.tsx`; switch `main.tsx` to `createBrowserRouter([{ path: "*", element: <App /> }])` + `<RouterProvider router={router} />` (keep `StrictMode` and `QueryClientProvider` outside).
- [ ] **Step 4:** Run the new tests and the whole suite (`npm test -- --run`) and `npm run build`; all pass (existing tests keep their `MemoryRouter`).
- [ ] **Step 5:** Commit `feat(ui): data router and leave guard`.

### Task 2: Settings form logic

**Files:**
- Create: `frontend/src/components/settings/settingsForm.ts`
- Test: `frontend/src/components/settings/settingsForm.test.ts`

**Interfaces:**
- Produces:
  - `type Form = Omit<AccountSettings, "strategy_ids"> & { strategy_ids: number[] }`
  - `type SectionId = "general" | "stocks" | "strategies" | "sizing" | "limits" | "fees" | "shorting" | "cash" | "delete"`
  - `SECTION_TITLES: Record<SectionId, string>` (spec table titles)
  - `sectionsFor(kind: AccountKind): SectionId[]` — spec order; `sizing` for INVESTING, `limits` for DAY.
  - `type FieldErrors = Partial<Record<keyof Form, string>>`
  - `fieldErrors(f: Form): FieldErrors` — today's `AccountPanel.validate` rules and messages, keyed by field (`name`, `risk_pct`, `concentration_pct`, `stop_pct`, `commission_per_trade`, `fx_fee_value`, `short_margin_pct`, `borrow_fee_pct`, `short_stop_pct`, `max_short_pct`, `scan_markets`, `scan_top_n`); all errors, not just the first.
  - `FIELD_SECTION: Record<keyof Form, SectionId>` and `firstErrorSection(e: FieldErrors, kind): SectionId | null` (first in section order).
  - `changedSections(base: Form, f: Form, baseLimits: DayLimits | null, limits: DayLimits | null): SectionId[]` — in section order; strategy_ids compared as sets; watchlist_ids and scan_markets as sets.
  - `navValue(id: SectionId, f: Form, ctx: { limits?: DayLimits; listedStrategies: number; cadCash?: string }): string` — the spec's "Nav values".
  - `sizingExample(totalCad: number, f: Form): string`, `dayExample(totalCad: number, l: DayLimits): string`, `shortExample(f: Form, day: boolean): string` — spec sentences with `cadWhole` amounts (borrow per night with 2 decimals, `C$0.82`).
- Consumes: `DayLimits` from `components/DayLimitsFields.tsx`, `cadWhole` from `format.ts`.

- [ ] **Step 1:** Write tests with the spec's numbers: `sizingExample(52418, {risk 1.5, conc 10, stop 8})` equals the spec sentence ("…C$786…C$5,242…52 shares, limited by the per-stock cap."); a risk-limited case ends "limited by risk."; `shortExample` with margin 50 / fee 3 gives "C$15,000", "C$5,000 of it your own cash", "C$0.82 a night", investing vs day endings; `dayExample(24880, {CAD 500, trades 10, open 3, size 25})` equals the spec sentence and the PCT variant says "a 2% loss"; `fieldErrors` returns every message of today's validate (one test per rule group) and nothing for valid input; short fields are not checked when `short_enabled` is false; `changedSections` ignores order in id lists and reports `limits` only for a day form; `navValue` for every section (spec formats, including "No lists · scan US, CA 20", "On · 50%", "−2% · 10", fixed fee "C$1 · C$5").
- [ ] **Step 2:** Run; fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run; pass.
- [ ] **Step 5:** Commit `feat(ui): account settings form logic`.

### Task 3: Settings sections (form part)

**Files:**
- Create: `frontend/src/components/settings/Section.tsx`, `GeneralSection.tsx`, `StocksSection.tsx`, `StrategiesSection.tsx`, `SizingSection.tsx`, `FeesSection.tsx`, `ShortingSection.tsx`, `DayLimitsSection.tsx`
- Modify: `frontend/src/components/DayLimitsFields.tsx` (three subheadings Loss / Size / Timing and fills), `frontend/src/components/StocksSetting.tsx` (prop `hideHeading?: boolean`), `frontend/src/ledger.css` (section card, field grid, switch rows, example box, field error)
- Test: `frontend/src/components/settings/sections.test.tsx`

**Interfaces:**
- Produces: `SettingsSection({ id, title, description?, dirty?, children })` — `<section id={id} aria-labelledby=… className="set-sec">` with h3 and description. Each form section takes `{ f: Form; set: (f: Form) => void; errors: FieldErrors }` plus:
  - `StocksSection` + `{ lists: Watchlist[]; todayPicks? }` (wraps `StocksSetting kind="account" hideHeading`).
  - `StrategiesSection` + `{ kind: AccountKind; strategies: { id: number; name: string; text: string; direction: "LONG" | "SHORT" }[] }` — list with Remove, `MultiPick` "Add strategies", auto trade switch, "Shorting is off" tag linking `#shorting`.
  - `SizingSection` + `{ totalCad?: number }`; `ShortingSection` + `{ day: boolean }`; `DayLimitsSection({ limits, setLimits, error, totalCad? })`.
  - Field errors render under the input as `<p className="fld-err" role="alert">`; inputs get `aria-invalid` and `aria-describedby`.
- Consumes: Task 2's `Form`, `FieldErrors`, examples.

Strategy direction: both kinds carry `definition.direction` (`getStrategiesFull` / `getDayStrategies`; absent = LONG). Labels and help lines are in the spec.

- [ ] **Step 1:** Tests: each section renders its title, description and fields with the spec labels; typing calls `set` with the field changed; an error shows under its field with `aria-invalid`; Strategies lists assigned non-archived strategies with a `Short` tag, Remove drops the id, Add via MultiPick adds it, the warning tag appears only for a SHORT strategy with shorting off and links to `#shorting`; Sizing shows the example only with `totalCad`; Shorting hides the four fields when off and shows the day/investing example ending; Day limits shows the three subheadings and the example.
- [ ] **Step 2:** Run; fail.
- [ ] **Step 3:** Implement. Switches reuse the existing `role="switch"` button with class `switch` and `aria-checked` (see `pages/Strategies.tsx:214`).
- [ ] **Step 4:** Run the full suite (DayLimitsFields and StocksSetting tests still pass).
- [ ] **Step 5:** Commit `feat(ui): account settings sections`.

### Task 4: Cash and Delete sections

**Files:**
- Create: `frontend/src/components/settings/CashSection.tsx`, `DeleteSection.tsx`
- Test: `frontend/src/components/settings/actions.test.tsx`

**Interfaces:**
- Produces: `CashSection({ id: number; account?: AccountDashboard })` — balances (CAD cash, USD cash, Free to spend = `buying_power.CAD`), Deposit and Convert forms with today's behaviour and messages (invalidate `summary`, `dashboard`, `ledger`). `DeleteSection({ id, name, onDeleted })` — today's two-step delete copy, no `DrawerActions`.

- [ ] **Step 1:** Tests: balances shown with tabular numbers; deposit POSTs and clears; convert POSTs `{from_ccy, to_ccy, amount, amount_is: "from"}` picked via `pick()`; delete asks, then DELETEs and calls `onDeleted`; Cancel backs out.
- [ ] **Step 2:** Run; fail.
- [ ] **Step 3:** Implement (move logic from `AccountPanel`'s `CashForms` and `DeleteAccount`).
- [ ] **Step 4:** Run; pass.
- [ ] **Step 5:** Commit `feat(ui): cash and delete sections`.

### Task 5: The page

**Files:**
- Create: `frontend/src/pages/AccountSettings.tsx`, `frontend/src/components/settings/SettingsNav.tsx`, `SaveBar.tsx`, `LeaveDialog.tsx`
- Modify: `frontend/src/App.tsx` (route `/a/:accountId/settings`, keyed by id, inside `page()`), `frontend/src/components/Shell.tsx` (sidebar "Account settings" after Activity), `frontend/src/ledger.css` / `styles.css` (page grid, sticky nav, pills under 700px, sticky save bar)
- Test: `frontend/src/pages/AccountSettings.test.tsx`

**Interfaces:**
- Consumes: Tasks 1-4. Queries: `["account-settings", id]`, `["day-settings", id]` (DAY only), `["dashboard", id]`, `["watchlists"]`, `["day-scans"]` (when `scan_on`), strategies as in today's `AccountPanel`, `["accounts"]` for the kind and name.
- Produces: the page at `/a/:id/settings`. `SettingsNav({ sections, values, dirty, current, onGo })`; `SaveBar({ changed: string[]; saving; saved; onDiscard; onSave })`; `LeaveDialog({ name, changed, onStay, onLeave, onSaveLeave })` (`role="alertdialog"`, `aria-modal`, focus on "Save and leave", Escape = stay).

Behaviour (spec "Goals"): header, sections in `sectionsFor(kind)` order, nav values via `navValue`, dirty dots from `changedSections`, scroll-spy (IntersectionObserver; guard for jsdom where it is undefined), hash scroll + `.flash` once data has rendered, Save = `fieldErrors` + `validateLimits` → scroll to first error section, else `patchAccount` then (DAY) `patchDaySettings`, then set the baseline to the saved values and invalidate today's query keys (`accounts`, `summary`, `account-settings`, `compare`, `strategies`, `dashboard`, `day-settings`, `day-live`); "Saved." for 4 s; Discard restores the baseline; leave guard via `useLeaveGuard(changed.length > 0)` with the dialog ("Save and leave" saves, then proceeds only on success). Delete → `navigate("/")`.

- [ ] **Step 1:** Tests (via `renderRoutes` with the real `App` routes or a route to the page plus a stub `/a/:id`): investing page shows title, back link, subline, Import holdings and the investing sections in order (no Day limits); day page shows Day limits and no Sizing or Import; nav shows values (e.g. "1% · 10% · 8%", "Off"); editing Risk shows the bar "1 unsaved change · Sizing" and a dot on Sizing; Discard restores; Save PATCHes the body (and day-settings for DAY), shows "Saved.", hides the bar; an invalid field blocks Save and shows its message under the field; navigating to `/a/1` with changes opens the dialog, "Leave without saving" proceeds, "Save and leave" PATCHes then proceeds; `#shorting` in the URL marks that card; delete navigates to `/`; switching to `/a/2/settings` loads account 2's values.
- [ ] **Step 2:** Run; fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite and `npm run build`; pass.
- [ ] **Step 5:** Commit `feat(ui): account settings page`.

### Task 6: Entry points, remove the drawer, docs

**Files:**
- Modify: `frontend/src/pages/InvestingHome.tsx`, `frontend/src/pages/DayHome.tsx` (Settings button and ScanStrip `onSettings` navigate to `/a/<id>/settings` and `/a/<id>/settings#stocks`; drop the drawer state), `frontend/src/pages/Accounts.tsx` (row Settings → page; ⋯ Delete… → `#delete`; `NewAccount` `onDone(id)` → `/a/<id>/settings`; drop the settings drawer)
- Delete: `frontend/src/components/AccountPanel.tsx`
- Modify tests: `frontend/src/pages/Accounts.test.tsx` (settings-form tests move to `AccountSettings.test.tsx` if not already covered there: shorting five fields, fixed fee CAD suffix, stocks five fields, nothing-ticked warning, percent fee 0-100, auto trade + archived strategy kept, day settings/strategies, day shorting note, investing has no day settings; Accounts keeps list, create, Claude tag and navigation tests), `frontend/src/pages/Home.test.tsx` (Settings button and scan strip navigate to the page; delete-from-Home test moves to the page test), `DayHome.test.tsx` if it opens the drawer
- Modify: `CLAUDE.md` (UI section: account settings page at `/a/<id>/settings`, `pages/AccountSettings.tsx` + `components/settings/`, data router and `useLeaveGuard`), `docs/day-trading.md` if it says the settings drawer/panel

- [ ] **Step 1:** Update the tests first to expect navigation (assert the location, e.g. a `Where` component printing `pathname + hash`) and move the form tests; run; the changed ones fail.
- [ ] **Step 2:** Implement the entry-point changes and delete `AccountPanel.tsx` (grep for leftover imports and for the strings "settings drawer" / "AccountPanel" in `src/` and docs).
- [ ] **Step 3:** `npm test -- --run` and `npm run build`; all pass.
- [ ] **Step 4:** Commit `feat(ui): open account settings as a page; remove the drawer`.
