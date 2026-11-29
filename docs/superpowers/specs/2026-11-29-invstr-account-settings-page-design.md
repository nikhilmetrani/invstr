# Account settings page

Mockups: `2026-11-29-invstr-account-settings-page-mockups.html` (approved 2026-11-29; the owner skipped questions and asked for a proposal).

## Why

An account's settings grew to eight groups (name, stocks, strategies, sizing, fees, auto trade, shorting, day limits) plus cash and delete, all in one long drawer column. They move to a full page that is easier to scan, explains what the numbers mean, and can be linked to.

## Goals

- A page per account at `/a/:accountId/settings` (both kinds), titled "Account settings", with a back link "‹ <account name>" to `/a/<id>` and the subline "<Investing account | Day-trading account> · <platform>" (platform left out when empty). Investing accounts keep "Import holdings" (secondary button, `/accounts/<id>/import`) in the header.
- Sections, in this order, each a card with an id (the hash target), an h3 title and a one-line description:
  | id | title | description |
  |---|---|---|
  | `general` | General | The name shows in the account switcher. The platform is only a reminder of where the real account lives. |
  | `stocks` | Stocks it can buy | (existing `StocksSetting`, its own heading hidden; description: Strategies on this account only buy stocks from these sources. Selling and the stocks you hold aren't limited.) |
  | `strategies` | Strategies | Signals from these strategies show on Home. With automatic trading on, the daily run places their orders itself. (day: Only day-trading strategies can run here. With automatic trading on, they place their own orders.) |
  | `sizing` (investing) | Sizing | How big each new position is. The smaller of the two limits wins. |
  | `limits` (day) | Day limits | Guard rails for each session. When one is hit, no new entries are made that day. |
  | `fees` | Fees | Charged on every paper trade and currency conversion, to match the real platform. |
  | `shorting` | Shorting | (no description; the switch's help line says it) |
  | `cash` | Cash | Takes effect straight away and shows in Activity. Not part of Save. |
  | `delete` | Delete account | Removes its cash, holdings, orders, trades and value history for good. Signals and watchlists stay. |
- A section list beside the cards (sticky, at 700px and wider) with each section's current value (see Nav values) and a dot on sections with unsaved changes; it marks the section in view. Under 700px it is a row of pills that scrolls sideways. Clicking an item scrolls to its card and sets the hash. Opening the page with a hash scrolls to that card and flashes it (existing `.flash`).
- Strategies section: a list of the assigned strategies (name, `Short` tag for SHORT ones, the rules in words, a Remove button), "Add strategies" (`MultiPick`, button trigger) and the "Trade signals automatically" switch (help: "Each daily run sells, then buys and shorts, as market orders for the next open." / day: "Strategies place their own bracket orders during the session."). A SHORT strategy on an account with shorting off gets a warning tag "Shorting is off" that links to `#shorting`. Assigned archived strategies stay in `strategy_ids` and are not listed (as today).
- Sizing fields: "Risk per trade" (%, help "Loss if the stop is hit"), "Most in one stock" (%, help "Concentration"), "Stop" (% below, help "For buys without a strategy stop"). Example line under them (needs the account value from the dashboard; hidden until it loads): "With this account's C$52,418: at most C$786 lost per trade and C$5,242 in one stock. A C$100 stock with an 8% stop buys 52 shares, limited by the per-stock cap." (`risk` instead of `the per-stock cap` when risk is the smaller).
- Day limits: today's `DayLimitsFields`, grouped under three small headings: Loss, Size, Timing and fills (the New account drawer gets the headings too). Example: "With C$24,880: at most C$6,220 per position and 3 at once. The day stops opening trades after a C$500 loss or 10 trades." (`a 2% loss` when the loss is a percent).
- Shorting: the switch ("Allow short selling"; help off: "Off. Short and Cover stay hidden on this account, and short strategies don't trade here."; on: "You can short by hand, and short strategies trade here."), then when on the four fields "Extra margin" (% of short value), "Borrow fee" (% a year), "Short stop" (% above), "Most in shorts" (% of value, empty = no cap) and the example: "Shorting C$10,000 of a stock locks C$15,000 (C$5,000 of it your own cash) and costs about C$0.82 a night to borrow. If its loss reaches C$5,000, the daily run buys it back at the next open." (day: "…, it is bought back at the next minute's open.").
- Fees: commission per trade (CAD) and the FX fee (Seg Percent / Fixed amount + value), as today.
- Cash: the CAD and USD balances and buying power ("Free to spend", CAD) from the dashboard, then Deposit (CAD) and Convert (direction + amount) forms that act immediately (today's `CashForms` behaviour and messages).
- Delete: today's two-step delete; after deleting, go to `/`.
- Save: one Save for General, Stocks, Strategies, Sizing / Day limits, Fees and Shorting. A bar sticks to the bottom of the page only while something differs from what was loaded: "<n> unsaved change(s) · <section titles>", Discard (restores the loaded values) and "Save changes" (primary). After a save the bar shows "Saved." for 4 seconds, then hides. Errors show under the field they belong to (day-limit errors at the top of the Day limits card); Save with errors scrolls to the first.
- Leaving the page (any in-app navigation to another path) with unsaved changes opens a dialog "Save your changes?" "You changed <section titles> on <name>." with "Leave without saving" and "Save and leave" (Escape stays). Closing or reloading the tab uses the browser's own `beforeunload` prompt. Hash changes on the same page never ask.
- Entry points: Home's Settings button (both kinds) and the Accounts row's Settings button go to the page; the Accounts ⋯ "Delete…" goes to `#delete`; the scan strip's Turn on / Settings go to `#stocks`. Creating an account (drawer stays) then opens the new account's settings page. The desktop sidebar's "This account" group gets "Account settings" (icon `settings`) after Activity; the phone tab bar is unchanged.
- The drawer version (`AccountPanel`) is removed.

## Nav values

general: platform (empty: nothing) · stocks: "All lists" / "<n> lists" / "No lists", then " · no scan" or " · scan <US|CA|US, CA> <top n>" · strategies: assigned count (listed ones), plus " · auto" when auto trade is on · sizing: "<risk>% · <concentration>% · <stop>%" · limits: "−C$<v>" or "−<v>%", then " · <trades>" · fees: "C$<commission> · <fx>%" (fixed: "C$<commission> · C$<fx>") · shorting: "Off" / "On · <margin>%" · cash: CAD cash, whole dollars.

## Non-goals

No backend change (the page uses the existing settings, day-settings, dashboard, deposit, convert and delete endpoints). No autosave. No conversion-fee preview. The global Settings page is unchanged.

## Constraints

Ledger UI rules from CLAUDE.md: tokens only, `Seg`/`SinglePick`/`MultiPick`, one primary action per view (Save changes), tabular numbers. Browser-check at 1440px and 400px.
