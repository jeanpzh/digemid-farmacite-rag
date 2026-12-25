# Instala dependencias con uv
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS builder-base

ARG UV_EXTRA_ARGS=""

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app/backend

# Cachea dependencias por separado del código (clave para builds rápidos)
COPY apps/backend/pyproject.toml apps/backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev $UV_EXTRA_ARGS

# Ahora copia el código y sincroniza el proyecto en sí
COPY apps/backend/app ./app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev $UV_EXTRA_ARGS

FROM builder-base AS builder-indexer

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra indexing --extra scraper $UV_EXTRA_ARGS

FROM python:3.14-slim-bookworm AS runtime-base

WORKDIR /app/backend

RUN useradd -m -u 1000 appuser \
    && mkdir -p /app/backend/data \
    && chown appuser:appuser /app/backend/data

ENV PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER appuser

EXPOSE 8000
VOLUME ["/app/backend/data"]

HEALTHCHECK --interval=10s --timeout=10s --start-period=30s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=5)"]

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]

FROM runtime-base AS indexer
COPY --chown=appuser:appuser --from=builder-indexer /app/backend/.venv ./.venv
COPY --chown=appuser:appuser --from=builder-indexer /app/backend/app ./app

FROM runtime-base AS api
COPY --chown=appuser:appuser --from=builder-base /app/backend/.venv ./.venv
COPY --chown=appuser:appuser --from=builder-base /app/backend/app ./app
