# Drop the Accounts page; a new account is a page

Mockups: `2026-11-29-invstr-new-account-page-mockups.html` (approved 2026-11-29 with "go"). Builds on the account settings page (`2026-11-29-invstr-account-settings-page-design.md`).

## Why

The Accounts page repeats All accounts (accounts grouped by kind with values). Its two jobs move: managing an account goes to the All accounts rows and the account's settings page; creating one becomes a page that looks like the settings page and asks only for the essentials, copying the rest from an existing account.

## Goals

### All accounts takes over
- Header: "Import from Wealthsimple" (secondary, `/import/wealthsimple`) and "New account" (primary, `/accounts/new`) next to the existing Show accounts filter.
- Each account row keeps its link to Home, status, values and spark, and gains: the setup line under the name (from `GET /api/summary` rows' `setup` and the watchlist names, via `setupLine` in `accountSetup.ts`, as the Accounts page showed, with "auto trading on" in `up`), the platform tag, the `ByClaude` tag for Claude-created accounts, and row actions: a "Settings" button (`/a/<id>/settings`) and a ⋯ `OverflowMenu` with "Import holdings" (INVESTING only, `/accounts/<id>/import`) and "Delete…" (danger, `/a/<id>/settings#delete`). Under 640px the Settings button hides and Settings is the first ⋯ item.

### Accounts page removed
- `/accounts` redirects to `/all`. The sidebar's "Accounts" item, the phone More sheet's "Accounts" and the switcher's "Manage accounts" are removed; the switcher's "+ New account" goes to `/accounts/new`.
- With no accounts, `/` (and `/day`) go to `/accounts/new`.
- Import holdings' "Back to accounts" becomes "Back to settings" (`/a/<id>/settings`); the Wealthsimple import goes to `/all` when done and on Cancel; the stock page's "No account yet" notice links "Create an account" to `/accounts/new`.

### New account page (`/accounts/new`)
- Header: back link "‹ All accounts" (`/all`), title "New account", subline "Paper money only. You can change everything later in its settings."
- Kind: two radio cards (a `radiogroup`): **Investing** — "Daily signals and orders that fill at the next open. Hold for days to months. Import your real holdings any time." **Day trading** — "Bracket orders on 1-minute bars during the session, closed by the end of the day. Cash in CAD and USD." Default Investing.
- "The basics" card: Name (required), Platform (optional, placeholder "Wealthsimple" / "Paper"), Starting cash: investing one CAD field (empty = the default from Settings, help "Empty for the default from Settings"); day two fields CAD and USD (default 25000 each, both must be above 0, help "US stocks trade in USD with no conversion fee per trade.").
- "Everything else" card, description "From the defaults or an account you already have. Change any of it now or later.":
  - "Settings from": `SinglePick` with "Defaults" first (detail "What a new account starts with"), then the accounts of the chosen kind (REPLAY never). It starts on Defaults, also after switching kind; with no account of that kind (including first run) it offers only Defaults. Defaults' values come from `GET /api/accounts/defaults?kind=INVESTING|DAY` (`{settings, day_settings}`, built by `accounts.new_account_defaults`, which `create_account` also uses).
  - One line per group, in the settings page's order for the kind (Stocks, Strategies, Sizing | Day limits, Fees, Shorting) with the group's current value (`navValue`) and "Change". Change opens that group's settings-page section card in place (the same components), with "Done" to close; a group that differs from the source keeps a warn dot.
  - When anything differs from the source (day limits included), the closed picker shows a "Custom" tag and a quiet "Reset to <source>" button under it restores the source's values and closes the groups. Choosing another option (Defaults included) loads it and discards the changes.
- First run (no accounts at all): a welcome above the cards — "Welcome to invstr" / "Start with a paper account. It trades with pretend money on real prices, and nothing is ever sent to a broker." — and an "Import from Wealthsimple instead" secondary button in the footer.
- Footer: "Changed from <source>: <group titles>" (<source> is "Defaults" for the defaults) when something changed, else "Opens the new account's Home when it's ready."; Cancel (back to `/all`, or nowhere on first run) and "Create account" (primary).
- Create: validate (name; day cash; field errors of the open groups via `fieldErrors`/`validateLimits`, shown under fields as on the settings page). `POST /api/accounts` with name, platform, kind, starting cash and (day) `day_settings` from the form; then, unless the source is Defaults with nothing changed but day limits, `PATCH /api/accounts/<newId>` with the copied/changed settings (stocks, strategies, sizing, fees, auto trade, shorting — not name/platform). Then invalidate `accounts`, `summary`, `overview` and go to `/a/<newId>`. If the PATCH fails, show "The account was created, but its settings could not be saved: <message>" with a link to its settings page.

## Non-goals

No backend change beyond `GET /api/accounts/defaults`. No leave guard on this page. Plans, imports and cash beyond the starting deposit are not part of creating.

## Constraints

Ledger UI rules in CLAUDE.md. Reuse the settings page's section components and `settingsForm.ts`. Browser-check at 1440px and 400px.
