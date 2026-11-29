# invstr: short selling

Mockups: `2026-11-28-invstr-shorting-mockups.html` (same folder). The owner approved them as drawn.

## Intent

The owner wants strategies that find weak stocks and short them automatically. This should work in both INVESTING accounts (daily runs) and DAY accounts (minute engine). The owner can also short by hand, just like buying. It's paper trading, so the point is realistic results: a short strategy's return should mean roughly what it would at a broker. That means the margin it ties up and the borrow fees it pays.

## Goals

- **Direction on every position.** A position, order, trade and signal is long or short. Shorting works everywhere buying does: the order ticket, the stock page Buy/Sell bar, signals, auto trading, the day engine, investment and day replays, and Claude's order tool.
- **Short strategies.** A strategy has a direction, LONG or SHORT. A SHORT strategy opens shorts from "Short when all of" rules and covers from "Cover when any of" rules. Its stop sits above the entry. This works for both investing and day strategies.
- **Realistic costs, done simply:**
  - collateral (sale proceeds locked, plus extra margin)
  - a flat yearly borrow fee per account
  - forced cover (margin call) when a loss uses up the extra margin
- **Every value, P&L, chart, stat and view is correct for shorts.** That covers Home, All accounts, Trades, Activity, Compare, the scorecard and replays.

## Non-goals (v1)

- Hard-to-borrow lists, locate checks, per-stock or variable borrow rates. Every stock can be shorted at the account's flat rate.
- Separate dividend payments on shorts. Prices are dividend-adjusted, so shorts already bear dividends through price. This is consistent with longs, which get no separate dividends either.
- Holding the same stock long and short in one account at once.
- A single strategy that goes both ways (long strong stocks, short weak ones). Each strategy is one direction; the owner runs a long and a short strategy side by side.
- Holding plans for short positions. Plans stay long only. The Plan entry is hidden for shorts, and a plan's `exit_price` applies only to long positions.
- Importing short holdings (IBKR, CSV, Wealthsimple). Imports stay long only. An import into an account with open shorts or pending SHORT/COVER orders is refused (409, "Cover your shorts first"); the Wealthsimple multi-account import applies the same rule per linked account (my call).

## Anti-goals

- Short sale proceeds must never become spendable or withdrawable cash. A short that looks like free money is the failure this design exists to prevent.
- The app never places real orders. The gateway stays `READ_ONLY_API=yes`; nothing here talks to a broker.
- No float for money or shares. The usual `Decimal`, `cash()` / `px()` / `qty()` / `whole()` rules apply.

## Decisions

### Model

- **`Position.direction`** is `LONG` | `SHORT`. Existing rows are LONG (new Alembic migration, 0018). `shares` stays **positive**: negative shares would be silently zeroed by `whole()`, `_held_on` and others.
- **Sides.** Order, trade, day order and signal sides become `BUY` | `SELL` | `SHORT` | `COVER`:
  - BUY opens or adds to a long; SELL reduces it.
  - SHORT opens or adds to a short; COVER reduces it.
  - Existing BUY/SELL data keeps its meaning.
- **Strategy definitions.** Both `StrategyDef` and `DayStrategyDef` gain `direction: "LONG" | "SHORT"`, default `"LONG"`. Definitions are JSON, so no migration is needed. Direction is part of the rules, so it locks with them once the strategy has traded.
- **New account settings** (both kinds, in the same migration):
  - `short_enabled`, default off
  - `short_margin_pct`, default 50
  - `borrow_fee_pct`, yearly, default 3.0
  - `short_stop_pct`, default 10. This is the stop for manual shorts, mirroring how the account stop % serves manual buys.
  - `max_short_pct`, the cap on total short value as % of account value, default 30, nullable = no cap
- **One direction per stock per account.**
  - SHORT is refused while the account has an OPEN long or a pending BUY in that stock.
  - BUY is refused while it has an OPEN short or a pending SHORT.
  - The ticket greys out the side that doesn't apply and says why ("Cover first, then buy").
  - Signals for the other direction on a held stock are hidden for that account, like held BUYs are now.

### Cash and collateral

- **Opening a short:**
  - The sale proceeds are booked to the stock's currency balance.
  - Collateral is locked: proceeds + `short_margin_pct` × proceeds, fixed at the fill.
  - Spendable cash = balance − locked collateral − existing reservations. So proceeds are never spendable, and the extra margin comes out of the owner's own cash.
  - A USD short whose margin exceeds USD cash auto-converts from CAD, with the FX fee, exactly like `book_buy_cash`.
- **Pending limit SHORTs** reserve their margin, like pending limit buys reserve cash.
- **A SHORT is cut** to what the spendable cash can margin, like a buy is cut when cash is short. It is also cut to stay within `max_short_pct`.
- **COVER:**
  - Pays the buy-back from the balance and releases collateral pro rata to the shares covered.
  - Is never refused or cut for cash; spendable cash may go negative after a bad cover.
  - Commission is booked as usual.
- **Account value** = cash balances (including locked collateral) + long values − the cost to buy back the shorts (shares × last close × FX). TWR, snapshots, `today_change_cad`, since-start, the overview and sparks all use this.
- **Value strip.** "Cash" on the strip is the balance minus locked collateral only. Pending-order reservations are not subtracted, so long-only accounts look exactly as they do today (my call). "Shorts" (negative) and "Collateral held" appear only when the account has shorts (mockup 2).

### Borrow fee

- Charged in the daily run for each SHORT position open at that run day's close.
- Amount: value × `borrow_fee_pct` / 365 × the nights until the stock's next session. This is booked as a `BORROW_FEE` cash entry in the stock's currency, so a Friday charge covers the weekend, and a short covered at the next open has still paid for the night it was held.
- A short opened and covered within one session pays no fee. Day shorts flattened at the close pay nothing; one held overnight pays.
- DAY accounts aren't in the daily run, so the day engine charges their fees itself. In `close_session`, after any flatten, each short still open is charged at the last minute close; day replays do the same. This is my call: it keeps DAY accounts under `DAY_LOCK` only.
- A fee is never refused for cash.
- The entry must be traceable to its position, so the Trades view and the cover ticket can show fees per position (how is left to the builder).
- Activity shows each fee row but groups a week's fees per stock into one row.

### Stops, margin calls, fills

- **Investing fills mirror long fills:**

  | Order | Fills when | At |
  |---|---|---|
  | MARKET SHORT / COVER | next bar | open |
  | Limit SHORT | `high >= limit` | `max(open, limit)` |
  | Limit COVER | `low <= limit` | `min(open, limit)` |

  Fill order in the run: sells and covers first, then buys and shorts in placement order.
- **Merging.** A SHORT merges into the account's OPEN short of the same strategy and stock, using a weighted average and the new ticket's stop, as buys do. It never merges into a long.
- **Short stops** trigger when `high >= stop` and cover the whole position at `max(open, stop)`. A gap up fills at the open. A PRICE stop at or below the fill price is ignored, mirroring longs. `set_stop` refuses a short stop at or below the last close.
- **Sizing** uses `risk_per_share = stop − price` for shorts. Concentration and risk % apply as for buys, and `max_short_pct` applies on top.
- **Margin call:**
  - After stops in the daily run, a short whose loss at the close (`(close − avg_cost) × shares`) has reached its extra margin gets a MARKET DAY COVER for the whole position. It fills at the next open.
  - Its other pending orders are cancelled.
  - The cover has reason `MARGIN_CALL`. It appears in the run message, in Activity ("Margin call"), and as a notification with key `margin:<d>:<ticker>`.
  - It never makes the run PARTIAL.
  - This is my call: covering at the next open matches the mockup and keeps fills on bars.
- **Day accounts** apply the same margin call check each minute and cover at the next minute's open.

### Signals and auto trading

- **Signal generation.** For a SHORT strategy, `buy_all` produces SHORT signals and `sell_any` produces COVER signals for its open shorts. The same buy-all/sell-any fields keep their names in JSON; only the UI headings change.
- **Ranking.** Strength ranks by the first entry rule, as for buys.
- **Auto trading:**
  - First, sells and covers of strategy-owned positions.
  - Then fundable entries (buys and shorts together), strongest first, as MARKET DAY orders.
  - A short is fundable if its margin fits spendable cash and the short cap.
  - A refused order is noted in the run message, as today.
- **Pausing or archiving** a short strategy stops new shorts, but covers of positions it owns continue, mirroring longs.
- **Library.** Add three investing short strategies, added once per install like the existing library:
  - **Death cross 50/200:** SMA 50 crosses below SMA 200.
  - **Breakdown below 20-day low:** the mirror of the 20-day breakout.
  - **RSI 2 overbought fade:** RSI 2 above 95 while close is below SMA 200.

  Add two day short strategies:
  - an opening-range breakdown
  - a VWAP rejection

  The builder sets exact rules and stop/target defaults by mirroring the long versions.

### Day engine

- **Short brackets.** `BracketRequest` gains a side, BUY or SHORT. For a short the stop sits above the entry and the target below:

  | | Long | Short |
  |---|---|---|
  | Stop levels | `or_low`, `vwap`, `day_low` | `or_high`, `vwap`, `day_high` |
  | Target levels | `vwap`, `day_high`, `or_high` | `vwap`, `day_low`, `or_low` |
  | Target by R | price + r × (price − stop) | price − r × (stop − price) |
  | Target by PCT | price × (1 + pct) | price × (1 − pct) |

- **Exits mirrored:**
  - The stop hits when `high >= stop`, at `max(open, stop)`.
  - The target hits when `low <= target`, at `min(open, target)`.
  - The stop wins if both happen in one bar.
- **Slippage** works against the trader: a short fills lower, a cover fills higher. Day shorts never merge, as day buys don't.
- **Day settings.** "Sell at close" flattens shorts too; the UI label becomes "Flatten at close" and the field names stay. "No new buys after" also blocks new shorts; the label becomes "No new entries after". The loss limit, daily loss and size % count shorts with their own P&L. "Sell now" becomes "Cover now" on a short.

### Morning scan: losers

The owner chose to add losers to the scan, so short strategies see falling stocks.

- **What's fetched.** The scan also fetches the day's biggest decliners per market:
  - IBKR: `TOP_PERC_LOSE` next to `TOP_PERC_GAIN` / `HOT_BY_VOLUME`.
  - The Yahoo stand-in: its decliners list.
  - Replays: the picks rebuilt from past prices also rank the lowest % change.
- **Storage.** Losers are stored with the day's `DayScan` picks, marked with which list they came from (gainers, volume or losers).
- **Which strategy sees what** (my call):
  - LONG strategies keep today's picks (gainers + volume).
  - SHORT strategies get losers + volume.
  - `scan_top_n` applies to each set separately.
  - An account with no SHORT strategy assigned behaves exactly as today. It still stores losers, but doesn't use them.
- **Showing it.** The scan views (Home strip, picks drawer, Activity "Morning scans") show losers as their own group, "Falling", tagged like the other picks. The investing morning scan works the same way for accounts with `scan_on`.

### P&L and views

- **One shared helper** gives a position's market value (negative for shorts) and unrealized P&L (`(avg_cost − last) × shares` for shorts). Every place that computes `(last − avg) × shares` or `last × shares` today uses it:
  - `position_view`, dashboard, `day/live`, `day/limits`, scorecard, overview, research, stock page, `plans`
  - the signed-holdings code in `day_chart` and `replays/sides`
- **Realized P&L** on a COVER = `(avg_cost − price) × shares` − allocated commissions. Borrow fees stay separate cash entries, like FX fees; the Trades view adds them into each position's result.
- **Trade stats and Activity %** use the entry value as the base for both directions.
- **Trades view** (`account_positions`, `TradesView`) handles positions that start with a SHORT. Columns become Entry/Exit instead of Bought/Sold, and shorts carry a Short tag. The Summary and Timeline wording follow.
- **UI per mockups 1-5:**
  - Order ticket Seg: Buy / Sell / Short / Cover.
  - Holdings rows: Short tag, "to buy back", stop ↑, row action Cover, and "Covers when" checks mirroring "Sells when".
  - DayPositions: the stop→target bar always runs cheaper→dearer, so a short has its target on the left.
  - BracketTicket: a Buy/Short Seg.
  - Strategy editor: a Direction Seg, with headings "Short when all of" / "Cover when any of" and "Stop above entry".
  - Strategy cards: a Long/Short tag.
  - Account panel: a Shorting section, used by both kinds.
  - Stock page fixed bar: Short when the account allows it.
  - Short and Cover are hidden everywhere when `short_enabled` is off. When shorting is turned off with shorts open, those shorts can still be covered and keep paying fees.
- **Replays.** Investment and day replays run SHORT strategies. A replay copies the short settings from its "settings from" account. Without one, shorting is on with the defaults whenever a chosen strategy is SHORT. Buy-and-hold stays long. Compare and the replay stats need no special case beyond correct P&L.
- **Claude (MCP).** `place_paper_order` accepts SHORT and COVER under the same two-step confirm as today; COVER needs `position_id`. This is my call, following "just like buying". Strategy tools accept `direction`, and the scorecard counts shorts with the shared P&L helper.

## Left to the builder

- How locked collateral is stored. It could be a column on the position, or derived from its SHORT fills and covers; either way it must survive partial covers and merges.
- How borrow fee entries point at their position.
- The exact library rules and defaults (mirror the long ones).
- Test layout. The fill, stop, margin call and fee rules each need tests for gaps and partial covers.
- Wording beyond what the mockups show, following the Ledger rules in CLAUDE.md.
