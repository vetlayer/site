# syntax=docker/dockerfile:1
# Builder: has git (the `vetlayer` dependency is a pinned GitHub commit) and uv. Neither is
# copied to the final image.
FROM python:3.12-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-editable --no-install-project
COPY vetlayer_site ./vetlayer_site
RUN uv sync --frozen --no-dev --no-editable

# Final image: Python, the virtual environment, the content and the entrypoint. No git, no uv,
# no build tools.
FROM python:3.12-slim-bookworm
RUN groupadd --gid 10001 site \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin site
COPY --from=builder /app/.venv /app/.venv
COPY content /app/content
COPY entrypoint.sh /entrypoint.sh
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VETLAYER_SITE_CONTENT_DIR=/app/content \
    VETLAYER_SITE_DATA_DIR=/data
WORKDIR /app
EXPOSE 8080
# Starts as root only to own /data (a new Fly volume belongs to root), then drops privileges.
ENTRYPOINT ["/entrypoint.sh"]
# One worker: the rate limiter lives in this process's memory.
CMD ["uvicorn", "vetlayer_site.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log", "--no-server-header", "--no-proxy-headers"]
