# Drop Accounts page, New account page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the Accounts page: All accounts gains its row actions and header actions, and creating an account becomes `/accounts/new` with progressive disclosure.

**Architecture:** Frontend only, on top of the account settings page (`pages/AccountSettings.tsx`, `components/settings/*`, `settingsForm.ts`). The new page reuses those section components and form logic; All accounts joins `/api/summary` setup data onto its table.

**Tech Stack:** React 18 + TypeScript, react-router-dom 7 data router, TanStack Query, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-29-invstr-new-account-page-design.md` (mockups next to it). Copy strings come from the spec verbatim.

## Global Constraints

- Ledger UI rules (CLAUDE.md "UI (Ledger)"): tokens only; `SinglePick`/`MultiPick`, no native select; one primary action per view; row = one visible action + ⋯ menu; tabular numbers; tests pick with `pick()`/`picked()`.
- No backend changes. API: `getSummary`, `getWatchlists`, `getOverview`, `getAccounts`, `createAccount`, `patchAccount`, `getAccountSettings`, `getDaySettings`, strategies endpoints as the settings page uses them.
- Pages rendering `useBlocker` (the settings page) need `renderRoutes` (data router) in tests.
- Commands (in `frontend/`): `npm test -- --run`, `npm run build`. Commit per task, message ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. New account from a DAY source: the POST carries the source's day limits (as possibly changed) in `day_settings`, and the PATCH carries the source's stocks/strategies/sizing/fees/shorting — never the source's name or platform.
2. Switching kind after opening a group: the source, lines and open groups reset to the new kind's source (no investing strategy ids sent to a day account).
3. First run (no accounts): `/` lands on `/accounts/new` with the welcome, no Settings from, and Create works with defaults only (no PATCH).
4. A PATCH failure after a successful POST shows the "created, but…" message with a settings link and doesn't leave the user thinking nothing was created.
5. All accounts at 400px: Settings moves into ⋯, the setup line wraps under the name, no horizontal page scroll.

---

### Task 1: All accounts takes over the Accounts page's row and header actions

**Files:**
- Modify: `frontend/src/pages/AllAccounts.tsx` (header actions), `frontend/src/components/overview/AccountsTable.tsx` (setup line, platform tag, ByClaude, Settings + ⋯ per row; props for setup data), `frontend/src/ledger.css` or `styles.css` (row action column; phone rules)
- Test: `frontend/src/pages/AllAccounts.test.tsx`, `frontend/src/components/overview/AccountsTable.test.tsx` if it exists

**Interfaces:**
- Consumes: `getSummary()` rows (`account_id`, `setup`, `platform`, `created_by`, `reason`), `getWatchlists()`, `setupLine(setup, names)` from `accountSetup.ts`, `ByClaude`, `OverflowMenu`, `Tag`.
- Produces: `AccountsTable` prop `setups?: Map<number, { line: ReactNode[]; platform: string; created_by?: string | null; reason?: string | null }>` (or equivalent) — the table renders without it (setup line simply absent).

- [ ] **Step 1:** Tests: header shows "Import from Wealthsimple" (link to `/import/wealthsimple`) and "New account" (primary link to `/accounts/new`); a row shows its setup line (e.g. "3 strategies · …") under the name and "auto trading on" when on; platform tag and ByClaude for a Claude-created account; "Settings" goes to `/a/<id>/settings`; ⋯ has "Import holdings" for an investing row only and "Delete…" going to `/a/<id>/settings#delete`; group rows have no actions.
- [ ] **Step 2:** Run; fail.
- [ ] **Step 3:** Implement. Under 700px hide the Settings button and add "Settings" as the first ⋯ item (render both; CSS decides — or a `useDesktop`-style hook if the app has one for 700px).
- [ ] **Step 4:** Full suite + build pass.
- [ ] **Step 5:** Commit `feat(ui): All accounts gets account actions and New account`.

### Task 2: New account page

**Files:**
- Create: `frontend/src/pages/NewAccount.tsx`, `frontend/src/components/settings/KindCards.tsx`, `frontend/src/components/settings/CopyGroups.tsx` (the "Everything else" lines with Change/Done)
- Modify: `frontend/src/App.tsx` (route `/accounts/new` inside `page()`, declared before `/accounts/:accountId/import`), `frontend/src/ledger.css`
- Test: `frontend/src/pages/NewAccount.test.tsx`

**Interfaces:**
- Consumes: `settingsForm.ts` (`Form`, `sectionsFor`, `navValue`, `changedSections`, `fieldErrors`, `SECTION_TITLES`), section components (`StocksSection`, `StrategiesSection`, `SizingSection`, `DayLimitsSection`, `FeesSection`, `ShortingSection`), `DayLimits`/`limitsFrom`/`limitsBody`/`validateLimits`/`DEFAULT_LIMITS` from `DayLimitsFields.tsx`, `getLastAccount` from `account.ts`.
- Produces: the page at `/accounts/new`.

Behaviour: spec "New account page". State: `kind`, basics, `sourceId | null`, `base` (source form) and `f` (edited copy), day `baseLimits`/`limits`, `open: Set<SectionId>`. Changing kind resets source (default for the new kind), base, f, limits and `open`. Changing source reloads base/f/limits from that account (`getAccountSettings`, `getDaySettings` for DAY) and closes groups. Strategy rows for StrategiesSection come from the kind's strategies endpoint, built as `AccountSettings.tsx` builds them (reuse — extract a shared hook `useStrategyRows(kind)` into `components/settings/` if it isn't one already). Create = POST then (source used) PATCH of `f` minus `name`/`platform`, then invalidate `accounts`, `summary`, `overview` and navigate to `/a/<newId>`; PATCH failure shows the spec message with a `/a/<newId>/settings` link.

- [ ] **Step 1:** Tests: investing default with basics and "Settings from" defaulting to the last used investing account, lines with values from that account; Change opens the section card, editing marks the dot and the footer "Changed from <source>: Sizing"; Create POSTs `{name, platform?, starting_cash_cad?}` then PATCHes the copied settings without name/platform and navigates to `/a/<id>`; day kind shows CAD + USD, the source list has only day accounts, POST carries `kind: "DAY"`, both cash amounts and `day_settings` from the (changed) limits; switching kind after opening a group resets source and closes groups (no investing strategy ids in the day PATCH); no account of a kind → defaults text, no PATCH; first run → welcome, "Import from Wealthsimple instead", no Cancel target issues; name required and day cash > 0 errors; PATCH failure message and link.
- [ ] **Step 2:** Run; fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Full suite + build pass.
- [ ] **Step 5:** Commit `feat(ui): new account page`.

### Task 3: Remove the Accounts page and rewire its links

**Files:**
- Modify: `frontend/src/App.tsx` (`/accounts` → `<Navigate to="/all" replace/>`; RootRedirect and DayRedirect send an empty install to `/accounts/new`), `frontend/src/components/Shell.tsx` (drop sidebar "Accounts", switcher "+ New account" → `/accounts/new`, drop "Manage accounts", `MORE_PATHS`), `frontend/src/components/MoreSheet.tsx` (drop Accounts), `frontend/src/pages/Import.tsx` ("Back to settings" → `/a/<id>/settings`), `frontend/src/pages/WealthsimpleImport.tsx` (done and Cancel → `/all`), `frontend/src/pages/StockPage.tsx` ("Create an account" → `/accounts/new`), `CLAUDE.md` (Accounts page gone; All accounts actions; `/accounts/new`)
- Delete: `frontend/src/pages/Accounts.tsx`, `frontend/src/pages/Accounts.test.tsx` (move any behaviour not covered by Tasks 1-2 tests into those files first)
- Test: `App.test.tsx`, `Shell.test.tsx`, `Import.test.tsx`, `WealthsimpleImport.test.tsx`, `StockPage.test.tsx` updated

- [ ] **Step 1:** Update tests to the new links (assert locations), add: `/accounts` redirects to `/all`; no accounts → `/accounts/new`; switcher has "+ New account" to `/accounts/new` and no "Manage accounts"; sidebar and More sheet have no Accounts. Run; changed ones fail.
- [ ] **Step 2:** Implement; delete the Accounts page (grep `pages/Accounts`, `"/accounts"` leftovers in `src/` and `docs/`).
- [ ] **Step 3:** Full suite + build pass.
- [ ] **Step 4:** Commit `feat(ui): remove the Accounts page`.
