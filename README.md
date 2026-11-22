# invstr

Self-hosted app for daily stock signals and CAD/USD paper trading. FastAPI backend, React frontend, SQLite. It reads market data from IB Gateway (falling back to Yahoo) and never places real orders. Runs on a Synology NAS via Container Manager.

## Local development

```
cd backend && python3 -m venv .uv && .uv/bin/pip install uv   # one-time; uv lives in its own venv because uv sync removes anything not in the lockfile from .venv
.uv/bin/uv sync
.uv/bin/uv run pytest -q
.uv/bin/uv run ruff check .
DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' .uv/bin/uv run uvicorn --factory invstr.api.app:default_app --port 8000

cd ../frontend && npm ci && npm run dev
npm test -- --run
```

Build the NAS image with `scripts/build-image.sh`.

## Accounts and importing

Each account is its own paper portfolio with its own cash, holdings, risk settings and FX fee (a percentage, or a fixed CAD amount per conversion). Create accounts from the account switcher; "All accounts" shows the combined value, read-only. Every trade goes through the order ticket (market or limit, Day or GTC, shares, stop).

To start an account from real holdings, use Import: read them from IB Gateway (read-only), upload the template CSV (`ticker,exchange,currency,shares,avg_cost`), or type rows. Fractional shares are rounded down. Imported holdings have no stop until you add one. Importing USD holdings needs at least one daily run first, for a USD/CAD rate. Re-importing replaces the account's holdings and cash, and cancels its pending orders. The Wealthsimple CSV format is not supported yet. The theme (light, dark or auto) is in Settings.

## Deployment

See [docs/deploy-synology.md](docs/deploy-synology.md).
