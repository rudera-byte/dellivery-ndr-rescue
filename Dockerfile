# Stage 1: Build React SPA
FROM node:22-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Python 3.12 runtime (single-worker enforced for exact per-tenant 30 RPM token bucket)
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    PORT=7860

COPY pyproject.toml ./
COPY backend/ ./backend/
COPY pilot/ ./pilot/
COPY eval/ ./eval/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir fastapi "uvicorn[standard]" httpx "sqlalchemy[asyncio]" aiosqlite asyncpg cryptography pydantic pydantic-settings python-dotenv python-multipart && \
    mkdir -p /app/data && chmod 777 /app/data

EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
