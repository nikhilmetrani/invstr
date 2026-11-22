# syntax=docker/dockerfile:1
FROM node:22.12.0-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12.8-slim
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    STATIC_DIR=/app/static \
    DB_PATH=/data/invstr.db \
    TZ=America/Toronto
RUN pip install --no-cache-dir uv==0.5.14
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
# Dependencies first (cached layer); the project itself is installed after the source copy.
RUN uv sync --frozen --no-dev --no-install-project
# invstr/, alembic/ and alembic.ini must sit together: invstr/db.py resolves them relative to backend/.
COPY backend/invstr ./invstr
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./alembic.ini
RUN uv sync --frozen --no-dev
COPY --from=frontend /frontend/dist /app/static
ENV PATH="/app/backend/.venv/bin:$PATH"
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)" || exit 1
CMD ["uvicorn", "--factory", "invstr.api.app:default_app", "--host", "0.0.0.0", "--port", "8000"]
