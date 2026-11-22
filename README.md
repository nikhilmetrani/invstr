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

## Deployment

See [docs/deploy-synology.md](docs/deploy-synology.md).
