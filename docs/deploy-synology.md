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
- `.env` (copy `.env.example`; fill in `TWS_USERID`, `TWS_PASSWORD`, `VNC_SERVER_PASSWORD`)

## 3. Import the image

Container Manager, Image, Add, Import from file: choose `invstr-image.tar.gz`.

## 4. Create the project

Container Manager, Project, Create. Set the path to `/volume1/docker/invstr`, use the existing `docker-compose.yml`, and start it. The gateway image is pulled from ghcr.io on first start.

## 5. Approve IBKR 2FA

On first start, approve the login prompt in the IBKR Mobile app. Expect to approve again about weekly (the gateway restarts nightly at 11:59 PM without 2FA, and re-prompts when IBKR requires it; `TWOFA_TIMEOUT_ACTION=restart` and `RELOGIN_AFTER_TWOFA_TIMEOUT=yes` make it retry). If login is stuck, connect a VNC client to `<nas-ip>:5900` through an SSH tunnel (the port is bound to 127.0.0.1 on the NAS) with the `VNC_SERVER_PASSWORD`.

## 6. Open the app

`http://<nas-ip>:8080`

## IBKR API clients

The app uses three consecutive API client ids starting at `IB_CLIENT_ID` (default 17): 17 for daily runs, 18 for the gateway health check, 19 for symbol search. IB Gateway must allow multiple API clients, and no other tool may use ids 17-19. The gateway runs with `READ_ONLY_API=yes`; the app never places orders.

## Backups

Back up `/volume1/docker/invstr/data/invstr.db` with Hyper Backup. Add a task for that folder; SQLite WAL files (`invstr.db-*`) live beside it.

## Market data

In the IBKR portal, Settings, Market Data Subscriptions, confirm you have subscriptions for the exchanges you trade (for example US and Canadian equities). Without them the app falls back to Yahoo data.

## Memory (2 GB RAM)

The DS220+ has 2 GB. The app is capped at 512 MB and the gateway Java heap at 768 MB. Avoid running other heavy containers alongside; if the NAS swaps, check Resource Monitor.

## Upgrading

Build a new image, import it (Image, Add, Import), then rebuild the project (Project, Action, Build, or stop and start). The database migrates automatically on start. Back up `invstr.db` first.
