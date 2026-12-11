# API and worker image (one image, two commands). Build context: server/.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencies first, so code changes reuse this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY chainsight_server ./chainsight_server
RUN uv sync --locked --no-dev

RUN useradd --system --uid 10001 --no-create-home chainsight
USER chainsight
EXPOSE 8000

# One replica runs migrations before serving (deployment §4). The app reads X-Forwarded-For itself,
# only from CHAINSIGHT_TRUSTED_PROXY_IPS, so uvicorn must not rewrite the peer address.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn chainsight_server.main:app --host 0.0.0.0 --port 8000 --no-proxy-headers"]
