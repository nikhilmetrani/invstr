# Unified account home (tabs under the chart)

Mockups: https://claude.ai/artifact/8L5DT5bc5xUirKp8YYZxdg (Option C, "Every tab", "On a phone").

## Why

The investing and day-trading homes share a frame (value, chart, stats strip, morning scan, a middle band, Trades)
but the middle band differs. Two columns of different heights look uneven, and Holdings / Open positions repeat
what Trades' "Still open" already lists. The owner chose one layout for both kinds: the chart, then one row of tabs.

## Layout (both kinds)

Header → value and range → chart → stats strip → a notice line when needed → one tab row → the chosen tab, full
width. The two-column middle band and the standalone scan strip go away.

| Tab | Investing | Day trading |
|---|---|---|
| **Open** (count) | `HoldingsList` without its own heading: sell checks, stop edit, plan, research, Sell | `DayPositions` without its heading: stop → target bar, Sell now |
| **Next up** (count) | Plans card (exits, ready steps, reviews), Signals (with the auto-trade line), Open orders | Pending bracket orders with Cancel; a line for each daily limit that is used up or nearly so |
| **Activity** | Last daily run (date, status, message) and the last 7 days with ledger rows (trades, cash, imports), at most 15 lines; "Full activity" link | Today's log (`DayLog`); "Full activity" link |
| **Trades** | `AccountTrades` with its ranges; Summary / Table / Timeline as a `Seg` switch, not a second tab row | same, day ranges |
| **Scan** (picks count, or a warning mark) | `ScanStrip` (status, chips, See all picks, Try again, Turn on) | same |

- Tabs use the shared `Tabs` component (the pill look shared with `Seg`, since 2026-11-28). When the row does not fit it scrolls sideways.
- The Scan label shows a warning mark when the scan failed, didn't run, is late, or a market failed / is late
  (`scanNeedsLook`), so it is visible from other tabs. The label count is the picks when it ran.
- **Which tab opens** (implementer's call, the owner did not choose): the last tab used on that account
  (`localStorage` `invstr.homeTab.<accountId>`); on a first visit Next up when it has items, else Open. A
  `#holding-<id>` link always opens Open and flashes the row as before.
- Trades has no count in the label (it would need its own fetch per range).

## Unchanged

- Replays and account homes render the same `TradesView` (one `Tabs` row; account homes add the period on the right via `tools`).
- Order ticket, plan editor, research drawers, scan picks drawer, account settings drawer.
- Backend: no API change. The day Next up uses the existing `DELETE /api/day/accounts/{id}/orders/{order_id}`
  (a `cancelDayOrder` client call is added) and the dashboard's `pending_orders`.

## Builder's calls

- The two home files stay (`InvestingHome`, `DayHome`) and share `components/home/HomeTabs.tsx` and the tab parts;
  merging them into one component is left for later.
- Investing Activity is built in the browser from `GET …/ledger?limit=50` and the dashboard's `last_run`.
