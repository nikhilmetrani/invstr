# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Backend (uv is not installed globally; it lives in `backend/.uv`, separate from the project venv `backend/.venv`, which is pinned to Python 3.12 by `.python-version`):

```
cd backend && python3 -m venv .uv && .uv/bin/pip install uv   # one-time; uv lives in its own venv because uv sync removes anything not in the lockfile from .venv
.uv/bin/uv sync
.uv/bin/uv run pytest -q
.uv/bin/uv run pytest tests/paper/test_stops.py::test_gap_down_fills_at_open -q   # single test
.uv/bin/uv run ruff check .
DB_PATH=./dev.db DATA_SOURCES='["yahoo"]' .uv/bin/uv run uvicorn --factory invstr.api.app:default_app --port 8000
```

Frontend (`cd frontend`): `npm ci`, `npm run dev`, `npm test -- --run`, `npm run build` (output `frontend/dist`).

Image for the NAS (linux/amd64): `scripts/build-image.sh` writes `dist/invstr-image.tar.gz`.

Config is env-only, no prefix (`backend/invstr/config.py`): `DB_PATH`, `IB_HOST`, `IB_PORT`, `IB_CLIENT_ID`, `DATA_SOURCES`, `STATIC_DIR`, `TZ`.

## Architecture

FastAPI + SQLite backend with a React SPA (served from `STATIC_DIR` in production). Daily stock signals and CAD/USD paper trading.

- **Daily run pipeline**, in order: ensure_fx, ensure_bars, fill pending orders (sells first, then buys by rank), stops, signals, snapshot. It runs inside `catch_up` under `RunLock`, one transaction per day, with bounded PARTIAL retries.
- **Money** is `Decimal`, stored as TEXT in SQLite, quantized with `cash()` / `px()`. Never use float for money.
- **Transactions**: engine functions `flush`; callers `commit`.
- **Positions are owned by strategies** (`strategy_id`); exits and sizing are per strategy.
- **Data sources**: IBKR first, Yahoo fallback, with integrity rules for adjusted close. Without `ibkr` in `DATA_SOURCES` (local dev) the app never contacts IB Gateway: no gateway checks, and symbol search uses Yahoo.
- **The app never places real orders.** The gateway runs with `READ_ONLY_API=yes`. Do not add order placement.
- **IBKR client ids**: three consecutive ids from `IB_CLIENT_ID` (default 17): +0 daily runs, +1 gateway health check, +2 symbol search.
- Migrations are Alembic (`backend/alembic`), applied by `init_db` on start; it finds `alembic/` and `alembic.ini` relative to the backend directory.

Design and plans: `docs/superpowers/specs/` and `docs/superpowers/plans/`. Deployment: `docs/deploy-synology.md`.
