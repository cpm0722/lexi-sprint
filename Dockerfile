# Multi-stage Dockerfile: builds React/Vite SPA and bundles with Python 3.12 FastAPI + ADK 2.0

FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    APP_ENV=production

WORKDIR /app

# Install uv for fast, reproducible dependency installation
RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md agents-cli-manifest.yaml ./
COPY agents/ ./agents/
COPY backend/ ./backend/
COPY evals/ ./evals/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN uv sync --no-dev

EXPOSE 8080
CMD ["uv", "run", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]
