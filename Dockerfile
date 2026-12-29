# VoxQuery: one container with the FastAPI backend and the built React screen.
#
#   docker build -t voxquery .
#   docker run --rm -p 8000:8080 --env-file .env -v "%APPDATA%\gcloud:/home/app/.config/gcloud:ro" voxquery
#
# No secrets are baked in: .env and credentials are excluded by .dockerignore and given at run time.
# Inside a container the app always runs with Sign in with Google (AUTH_MODE=google): it listens on
# 0.0.0.0, and local mode refuses to do that.

# ---- 1. build the review screen
FROM node:20-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. the app
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# run as a normal user, never root
RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend/app backend/app
COPY backend/catalog backend/catalog
COPY --from=frontend /build/dist frontend/dist
RUN mkdir -p /app/data && chown app:app /app/data

USER app
WORKDIR /app/backend
# Cloud Run sets PORT itself; 8080 is its default. The audit log lives in /app/data (mount a volume to keep it).
ENV HOST=0.0.0.0 \
    PORT=8080 \
    AUTH_MODE=google \
    DB_PATH=/app/data/voxquery.db
EXPOSE 8080

# Docker's own health check (Cloud Run ignores it): the public sign-in settings route answers without BigQuery.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8080\")}/api/auth/config', headers={'Host': 'localhost'}), timeout=4)"

CMD ["python", "-m", "app"]
