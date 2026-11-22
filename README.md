# invstr

Self-hosted app for daily stock signals and CAD/USD paper trading. FastAPI backend, React frontend, SQLite. It reads market data from IB Gateway (falling back to Yahoo) and never places real orders. Runs on a Synology NAS via Container Manager.

## Local development

```
cd backend && python3 -m venv .venv && .venv/bin/pip install uv   # one-time
.venv/bin/uv sync
.venv/bin/uv run pytest -q
.venv/bin/uv run ruff check .
DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' .venv/bin/uv run uvicorn --factory invstr.api.app:default_app --port 8000

cd ../frontend && npm ci && npm run dev
npm test -- --run
```

Build the NAS image with `scripts/build-image.sh`.

## Deployment

See [docs/deploy-synology.md](docs/deploy-synology.md).
