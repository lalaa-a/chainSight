# One image for the five demo services and the scenario runner. Build context: the repository root,
# because the demo installs the SDK from sdk/python.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app/demo

COPY sdk/python/pyproject.toml sdk/python/README.md /app/sdk/python/
COPY sdk/python/chainsight /app/sdk/python/chainsight
COPY demo/pyproject.toml demo/uv.lock demo/README.md ./
COPY demo/chainsight_demo ./chainsight_demo
RUN uv sync --locked --no-dev

RUN useradd --system --uid 10001 --no-create-home demo
USER demo
ENTRYPOINT ["python", "-m", "chainsight_demo"]
