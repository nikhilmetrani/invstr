# Deploying to a Synology DS220+ (Container Manager)

The DS220+ is Intel x86-64, so the image is built for `linux/amd64`. The stack is two containers: `app` (invstr) and `ib-gateway` (IBKR Gateway, read-only API).

## 1. Build the image (on your Mac)

```
scripts/build-image.sh        # writes dist/invstr-image.tar.gz
```

## 2. Prepare the NAS folder

Create `/volume1/docker/invstr/` with:

- `data/` (empty; holds `invstr.db`)
- `docker-compose.yml` (from this repo)
- `.env` (copy `.env.example`; fill in `TWS_USERID`, `TWS_PASSWORD`, `VNC_SERVER_PASSWORD`). `.env` holds your IBKR password: restrict it (`chmod 600 .env` over SSH) or keep the folder private to the admin user.

## 3. Import the image

Container Manager, Image, Add, Import from file: choose `invstr-image.tar.gz`.

## 4. Create the project

Container Manager, Project, Create. Set the path to `/volume1/docker/invstr`, use the existing `docker-compose.yml`, and start it. The gateway image is pulled from ghcr.io on first start.

## 5. Approve IBKR 2FA

On first start, approve the login prompt in the IBKR Mobile app. Expect to approve again about weekly (the gateway restarts nightly at 11:59 PM without 2FA, and re-prompts when IBKR requires it; `TWOFA_TIMEOUT_ACTION=restart` and `RELOGIN_AFTER_TWOFA_TIMEOUT=yes` make it retry). If login is stuck, use VNC. The port is bound to 127.0.0.1 on the NAS, so enable SSH in DSM (Control Panel, Terminal & SNMP) and tunnel it:

```
ssh -L 5900:127.0.0.1:5900 <user>@<nas-ip>
```

Then point a VNC client at `localhost:5900` with the `VNC_SERVER_PASSWORD`.

### Startup order

`depends_on` only waits for the gateway container to start, not for login and 2FA. The app therefore starts before the gateway is logged in. That is safe: IBKR connection failures are treated as the source being unavailable and runs fall back to Yahoo data. A run that happens before you approve 2FA may use Yahoo data; the dashboard's Last run card lists the data sources each run used. Until its first health check (within a few seconds of start, then every 5 minutes) the dashboard shows the gateway as "not checked yet"; after that it shows it as disconnected until login completes.

### Live mode, read-only

`TRADING_MODE=live` makes the gateway log into your live IBKR account, read-only (your market data subscriptions live there). The app never trades. If you log in with a paper-only account instead, set `TRADING_MODE=paper` and `IB_PORT=4004`.

### Running as root

The app container runs as root; changing that is fragile with Synology bind-mount ownership, so it is left alone.

## 6. Open the app

`http://<nas-ip>:8080`

## IBKR API clients

The app uses six consecutive API client ids starting at `IB_CLIENT_ID` (default 17): 17 for daily runs, 18 for the gateway health check, 19 for symbol search, 20 for portfolio import, 21 for the intraday feed and scan, 22 for replay history. IB Gateway must allow client ids 17-22 (multiple API clients), and no other tool may use them. The gateway runs with `READ_ONLY_API=yes`; the app never places orders.

## Day trading data check

Day trading needs intraday bars and scanner rows from the gateway. Run this once on the NAS to see what your account can fetch (use your app container's name; the image has `python` on its PATH):

```
docker exec <app container> python -m invstr.day.check
```

It prints one line per test: 1-minute bars for AAPL and RY (TSX) for today or the last session, marked `delayed` or `live`, and whether the US and Canadian scanner locations return rows. `OK` means that part works. `FAILED (...)` names the problem (gateway unreachable, client id in use). "no bars" or "no rows" usually means a missing market data subscription, or the market is closed for scanners. Where IBKR can't serve, the app uses Yahoo (1-minute bars for about 7 days, 5-minute for about 60; US scan only) and says so. The check is read-only and always exits 0. Which IBKR market data subscriptions make this work, and what happens without them, is in [`docs/ibkr-market-data.md`](ibkr-market-data.md). Intraday data uses two more client ids: `IB_CLIENT_ID`+4 (live feed and morning scan) and +5 (replay), so the gateway must allow 17-22.

## Backups

Back up `/volume1/docker/invstr/data/invstr.db` with Hyper Backup. SQLite runs in WAL mode, so a copy taken while the app is writing can be inconsistent. Stop the `app` container briefly before the backup runs, or schedule the backup at a quiet time such as 03:00 (daily runs happen after the close, not overnight).

Restore: stop the app container, replace `data/invstr.db`, delete any `invstr.db-wal` and `invstr.db-shm` files, then start the app.

## Market data

In the IBKR portal, Settings, Market Data Subscriptions, confirm you have subscriptions for the exchanges you trade (for example US and Canadian equities). Without them the app falls back to Yahoo data.

## Memory (2 GB RAM)

The DS220+ has 2 GB. Realistic budget: the gateway is capped at 1200 MB (768 MB Java heap plus overhead) and the app at 512 MB (typically much less), which leaves little for DSM itself. It works but is tight; if the NAS swaps (check Resource Monitor), upgrade the RAM (the DS220+ takes one SO-DIMM, up to 6 GB total) and avoid other heavy containers.

## Known limitations

- The Wealthsimple CSV format is not supported yet. The template CSV (`ticker,exchange,currency,shares,avg_cost`) or typed rows work today.
- Dividends are not credited to paper positions; the paper account receives cash only from deposits and sells.
- Stock splits adjust open positions (shares, average cost, stop) only when the split ratio is clean (p/q with q up to 10). Any other unexplained change in price history is flagged on the dashboard as "price history changed for X — check position", and that symbol's stop is not processed that day.

## Upgrading

**Back up the database (the data volume) before upgrading.** Migration 0002 (accounts, orders and per-account settings) is one-way: you cannot downgrade past it. Migration 0003 can be downgraded, but only back to 0002. Pending orders from before the upgrade are cancelled, so re-place them from the order ticket. Your existing data moves into account 1, "Paper account".

Back up `invstr.db` first. Then: stop the project, import the new image (Image, Add, Import), clean/rebuild the project so the container is recreated (Project, Action, Clean, then Build), and start it. The database migrates automatically on start.
