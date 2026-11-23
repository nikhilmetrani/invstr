# Connecting Claude Desktop to invstr

invstr can serve an MCP server (Model Context Protocol) at `/mcp`, in the same process and port as the web app. Claude Desktop then reads your paper accounts, strategies, signals, plans and stored prices, and (in `write` mode) can propose changes that you approve.

Everything stays on your home network. There is no extra login: whoever can open invstr's web page can use the tools. Everything is paper money; the app never places real orders.

## 1. Turn it on

The `MCP` setting has three values:

| `MCP` | What Claude can do |
|-------|--------------------|
| `off` (default) | Nothing: `/mcp` does not exist. |
| `read` | Read tools only. |
| `write` | Read tools and the change tools. |

Set it for the invstr container, then restart the project. In `docker-compose.yml`, under `app` > `environment`:

```yaml
      MCP: write
```

On the Synology NAS, edit the project in Container Manager (Project > invstr > Action > Stop, edit `docker-compose.yml`, Build / Start). For local development: `MCP=write DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' .uv/bin/uv run uvicorn --factory invstr.api.app:default_app --port 8000`.

## 2. Connect Claude Desktop

Claude Desktop's "add connector by URL" goes through Anthropic's servers, which cannot reach a NAS that is only on your home network. Use a small local bridge, `mcp-remote`, that runs on your computer (it needs Node.js, which provides `npx`).

Open Claude Desktop > Settings > Developer > Edit Config, and add this to `claude_desktop_config.json` (keep any other servers you already have):

```json
{
  "mcpServers": {
    "invstr": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://<nas-ip>:8080/mcp", "--allow-http"]
    }
  }
}
```

Replace `<nas-ip>:8080` with the address you use for the invstr web page (compose maps the app to port 8080; a local dev server is `localhost:8000`). `--allow-http` is needed because the connection is plain HTTP on your home network. Quit Claude Desktop completely and open it again.

## 3. Check that it works

- In Claude Desktop, the tools icon in the chat box lists "invstr" with its tools. In `read` mode there are thirteen, such as `list_accounts`, `get_account` and `get_signals`.
- Ask: "What is the status of invstr, and how are my accounts doing?" Claude should call `get_status` and `list_accounts`.
- From a terminal on your network, this should print a reply that mentions `serverInfo` (the web page or a `404` means `MCP` is still `off`):

  ```
  curl -s -X POST http://<nas-ip>:8080/mcp -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'
  ```
- If the tools do not appear, look at Claude Desktop's MCP log (Settings > Developer), and check the NAS address and that the container restarted with `MCP` set.

## 4. Turn it off

Set `MCP: off` (or remove the line) and restart the container. `/mcp` then disappears. To disconnect Claude Desktop only, delete the `invstr` entry from `claude_desktop_config.json` and restart Claude Desktop.

## What Claude can read

Accounts (value, cash, return, settings), holdings with stops and plan links, pending orders, trades, value history, strategies (rules in plain words, stats, open value), the comparison of test accounts, signals with whether each account acted, skipped or could not fund them, holding plans, stored prices with the indicator values the rules use (60 sessions by default, up to 400), the run status, Claude's own scorecard (`claude_scorecard`: the holdings and strategies Claude created next to your manual ones, since Claude's first order) and the log of what Claude changed (`claude_actions`, shown in the app on the Activity page as "Actions by Claude"). History tools return the last 90 days and 100 rows by default and page with `limit` / `offset`.
