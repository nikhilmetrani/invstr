# Connecting Claude Desktop to invstr

invstr can serve an MCP server (Model Context Protocol) at `/mcp`, in the same process and port as the web app. Claude Desktop then reads your paper accounts, strategies, signals, plans and stored prices, and (in `write` mode) can propose changes that you approve.

Everything stays on your home network. There is no extra login: whoever can open invstr's web page can use the tools. Everything is paper money; the app never places real orders.

## 0. Update the app first

The MCP server ships in the invstr image, so the NAS needs the new image before the setting does anything. Build it on your Mac with `scripts/build-image.sh`, import `dist/invstr-image.tar.gz` on the NAS (Container Manager > Image > Add > Import), and Clean and Build the project as in "Upgrading" in `docs/deploy-synology.md` (back up `invstr.db` first). Changing an environment variable later (step 1) also needs the container recreated (Project > Action > Clean, then Build), not just restarted: a restart keeps the old environment.

## 1. Turn it on

The `MCP` setting has three values:

| `MCP` | What Claude can do |
|-------|--------------------|
| `off` (default) | Nothing: `/mcp` does not exist. |
| `read` | Read tools only. |
| `write` | Read tools and the change tools. |

Set it for the invstr container, then recreate it. In `docker-compose.yml`, under `app` > `environment` (there is a commented example line there):

```yaml
      MCP: write
```

On the Synology NAS, edit the project in Container Manager (Project > invstr > Action > Stop, edit `docker-compose.yml`, then Action > Clean and Build). For local development: `MCP=write DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' .uv/bin/uv run uvicorn --factory invstr.api.app:default_app --port 8000`.

## 2. Connect Claude Desktop

Claude Desktop's "add connector by URL" goes through Anthropic's servers, which cannot reach a NAS that is only on your home network. Use a small local bridge, `mcp-remote`, that runs on your computer (it needs Node.js, which provides `npx`).

Find the full path of `npx` in a terminal: `which npx` (for example `/opt/homebrew/bin/npx`, or `~/.nvm/versions/node/<version>/bin/npx` written out in full). Claude Desktop, when opened from Finder or the Dock, does not get the PATH that nvm or Homebrew set up in your shell, so a bare `npx` is not found.

Open Claude Desktop > Settings > Developer > Edit Config, and add this to `claude_desktop_config.json` (keep any other servers you already have):

```json
{
  "mcpServers": {
    "invstr": {
      "command": "/opt/homebrew/bin/npx",
      "args": ["-y", "mcp-remote@0.16.7", "http://<nas-ip>:8080/mcp", "--allow-http"]
    }
  }
}
```

Replace the `command` with your own `which npx` path (in the `args`, `mcp-remote` is pinned to a version so a later release cannot change what runs on your computer), and replace `<nas-ip>:8080` with the address you use for the invstr web page (compose maps the app to port 8080; a local dev server is `localhost:8000`). `--allow-http` is needed because the connection is plain HTTP on your home network. Quit Claude Desktop completely and open it again.

## 3. Check that it works

- In Claude Desktop, the tools icon in the chat box lists "invstr" with its tools. In `read` mode there are thirteen, such as `list_accounts`, `get_account` and `get_signals`.
- Ask: "What is the status of invstr, and how are my accounts doing?" Claude should call `get_status` (the run status plus the same notifications the app shows: missed or failed days, missing prices, stuck stocks, FX and history gaps, late runs, minus the ones you dismissed) and `list_accounts`.
- From a terminal on your network, this should print a reply that mentions `serverInfo` (the web page or a `404` means `MCP` is still `off`):

  ```
  curl -s -X POST http://<nas-ip>:8080/mcp -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'
  ```
- If Claude Desktop's MCP log says `spawn npx ENOENT`, the `command` is not the full path of `npx`: use the output of `which npx`.
- If the tools do not appear, look at Claude Desktop's MCP log (Settings > Developer), and check the NAS address and that the container was recreated (Clean and Build, not only restarted) with `MCP` set.

## 4. Turn it off

Set `MCP: "off"` (quoted: unquoted, YAML reads `off` as false) or remove the line, then recreate the container (Clean and Build). `/mcp` then disappears. To disconnect Claude Desktop only, delete the `invstr` entry from `claude_desktop_config.json` and restart Claude Desktop.

## What Claude can change and how you approve it

In `write` mode Claude can place and cancel paper orders (BUY, SELL, SHORT or COVER; investing accounts only), create, edit, duplicate, pause and archive strategies, start strategy tests, create and edit day-trading strategies, start replays of them, save holding plans, manage watchlists and save or delete research notes. It cannot do anything outside invstr, and it never places real orders. Each change takes two calls:

1. **Preview.** Claude calls the tool without a `token`. Nothing is saved. invstr returns a one-line `summary` of what would happen, with the numbers (shares, estimated cost, stop, warnings), and a `token` valid for 10 minutes. Claude should show you this line.
2. **Confirm.** Claude calls the tool again with the same arguments plus that `token` and the `summary`. Claude Desktop shows you this call, summary included, and asks you to approve it. Approve change tools each time; never choose "Always allow" for them, or Claude can apply changes without you reading them.

If the numbers moved between the two steps (a new price, say), the result says `changed: true`, nothing is applied, and a new preview with a new summary and token comes back; Claude must show it and confirm again.

Every applied change is logged. Look under Activity > "Actions by Claude" (on an account's Activity page it shows the changes to that account and those not tied to an account) for what changed, when, and the reason Claude gave. Orders, strategies and plan changes Claude made also carry a "by Claude" tag in the app. Change tools are marked as write tools to Claude Desktop (not read-only, may change data); read tools are marked read-only.

## What Claude can read

Accounts (value, cash, return, settings), holdings with stops and plan links, pending orders, trades, value history, strategies (rules in plain words, stats, open value), the comparison of test accounts, signals with whether each account acted, skipped or could not fund them, holding plans, stored prices with the indicator values the rules use (60 sessions by default, up to 400), the run status and notifications (`get_status`), Claude's own scorecard (`claude_scorecard`: the holdings and strategies Claude created next to your manual ones, since Claude's first order) and the log of what Claude changed (`claude_actions`, shown in the app on the Activity page as "Actions by Claude"). History tools return the last 90 days and 100 rows by default and page with `limit` / `offset`.

### Short selling

`place_paper_order` takes `side` BUY, SELL, SHORT or COVER, two-step like every change. A SHORT needs shorting switched on for the account (Account settings > Shorting) and opens its own holding with a stop above the entry (`stop_pct`, default the account's short stop %); the preview shows the estimated cost and warns about the short cap. A COVER buys a short back and needs the holding's `position_id` (see `get_account`). A stock is held one way only: no short beside a long, no buy beside a short. A strategy's `definition` may carry `direction` (`LONG` or `SHORT`; a short strategy shorts on `buy_all` and covers on `sell_any`), for investing and day strategies; the scorecard counts shorts with the same profit and loss as the app. Claude cannot change an account's short settings.

### Day trading

Claude can read day-trading accounts and results, and write day strategies, but it **cannot place, cancel or sell day orders**: there is no tool for that, and `place_paper_order` refuses a day-trading account. Day orders are yours to place on the Day page; auto trading accounts place them from their strategies.

- Read: `get_day_live(account_id)` (pnl, limits used, positions, trades, scan, events), `get_day_scans(date)` (the morning picks), `list_replays` and `get_replay(replay_id, day, month, positions)` (results of day and investment replays, with the returns by CAD and USD side once finished (`sides`, headline figures only: no daily lines) and, with `positions` true, each position with its sells; replay accounts are hidden everywhere else), `get_intraday(ticker_or_symbol_id, date, bar_minutes)` (one session of stored 1- or 5-minute bars with VWAP, the 5-minute opening range and 14-day relative volume), and `list_strategies` / `compare_strategies` with `kind` `DAY` or `INVESTING`. `list_accounts` and `get_account` show each account's `kind`.
- Write (two-step as above): `create_strategy` with `kind: "DAY"`, `update_strategy`, `duplicate_strategy`, `set_strategy_active` and `archive_strategy` work for day strategies. `start_strategy_test` on a day strategy opens a day account with C$25,000 + US$25,000 and says in the preview which limits apply and whether a paused strategy will be activated. `start_replay(strategy_id, reason, days, months, watchlists_all, watchlist_ids, scan_on, scan_markets, scan_top_n, broader, cash_cad, cash_usd, account_id)` runs a day strategy over its last `days` sessions, or an investing strategy over the last `months` months in the background (one replay at a time); the preview says how many of the requested days can be replayed (Yahoo keeps about 7 days of 1-minute prices) and which stocks are used. The stock fields left out come from `account_id`'s choice, else all watchlists with the scan off (investing) or on in the strategy's markets (day); `scan_on` or `broader` makes getting prices take longer. Strategies no longer have watchlists, so `create_strategy` and `update_strategy` have no `watchlist_ids`; `list_accounts` and `get_account` show each account's stock setting (watchlists, scan, markets, picks a day), which Claude can suggest changing but only you change, in the app.

Replays and day tests are estimates; see `docs/day-trading.md` for how they are computed.

### Watchlists

- Read: `list_watchlists` gives every watchlist's id, name and stocks, and the accounts that buy from it (chosen by name, or through "all watchlists").
- Write (two-step): `create_watchlist(name, reason)` makes an empty list (accounts set to all watchlists buy from it at once; others only once you tick it in the app). `add_to_watchlist(watchlist_id, stocks, reason)` adds 1 to 50 stocks, each `{ticker, currency}`: a stock invstr already tracks is used as is, a new one must match exactly one listing in the app's stock search; stocks that can't be added (no or several listings, already on the list) are named in the preview's warnings and left out, and the call is refused only if none can be added. `remove_from_watchlist(watchlist_id, ticker_or_symbol_id, reason)` takes one stock off. `delete_watchlist(watchlist_id, reason)` deletes a list; its stocks, prices, holdings and research stay, accounts that chose it stop buying from it, and the preview warns when that leaves an account with only the morning scan or nothing to buy. Which watchlists an account uses is still yours to change, in the app.

## Research

Claude can research the stocks you follow and save what it finds, so it shows up in invstr next to the stock. invstr itself never goes on the internet: Claude Desktop does the searching, invstr only holds the notes.

**How to start.** In Claude Desktop, click the "+" in the message box and pick one of invstr's three requests (they work in `read` and `write` mode, for investing accounts only; the optional account field takes an account name or number, and blank means your first investing account; a partial name works when it fits one account):

- **Morning research**: today's scan picks, buy signals and holdings of the account.
- **Research a stock**: one stock in depth (give the ticker; your holding and plan of it are included). If the ticker has several listings, the request names them and Claude asks which you mean. A ticker invstr does not track is refused with a hint to add it first (with write access Claude can use `add_to_watchlist`); an exchange suffix such as `.TO` is dropped before the lookup.
- **Review my holdings**: whether the case for each holding still holds and what could go wrong.

Each request is filled with live invstr data. You can also ask in your own words, or use "Copy research request" in the app (below) and paste it into Claude Desktop.

**Saving.** Claude reads earlier notes with `get_research` (read-only, any mode). Saving needs `MCP=write`: `save_research` takes 1 to 20 notes per call, each with a stance (bullish, neutral or bearish), a summary (up to 1,200 characters), up to 10 key dates, 10 risks and 10 sources (http or https links only) and a short context (up to 80 characters). It is two-step like Claude's other changes: Claude shows a preview line ("Save 3 research notes: ..."), then Claude Desktop asks you to approve the confirm call; approve it each time, never "Always allow". Only stocks invstr tracks are accepted, and a ticker with several listings needs its exchange or currency. New notes keep the older ones. `delete_research_note(note_id, reason)` deletes one note (ids come from `get_research`). Saved and deleted notes are logged under Activity > "Actions by Claude". In `read` mode Claude can still research and read notes, but it can only tell you the result; nothing is saved.

**Where notes show in the app.**

- A "Research" badge (stance, and how many days old) on holdings, signals and scan picks; click it for the note panel: summary, key dates, risks, sources, earlier notes and a delete button.
- The same badge and the first sentence of the note in the order ticket.
- "Copy research request" copies the request text for a stock, to paste into Claude Desktop.
- A note older than 14 days is shown in grey: ask again.

Notes are advice to read, not instructions: they never place orders or change plans. The data sits in the `research_notes` table (migration 0016); the REST paths are `GET /api/research/latest?symbol_ids=1,2`, `GET /api/research/request?symbol_id=&account_id=`, `GET /api/symbols/{id}/research` and `DELETE /api/research/{note_id}`.
