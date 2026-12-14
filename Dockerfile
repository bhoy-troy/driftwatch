# Stage 1: Build Vue frontend
FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npx vite build

# Stage 2: Python backend
FROM python:3.14-slim
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir .

COPY backend/ ./backend/
COPY scripts/ ./scripts/
# ELN allow-list for prune + live-fetch; report JSON is seeded via DRIFTWATCH_REPORT_CACHE_URL
COPY data/packages.txt data/ignore.txt ./data/
COPY --from=frontend /static ./static/

# Railway (and similar) inject PORT; default 8000 for local/compose.
EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
