FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QUIK_CLIP_HOME=/data \
    QUIK_CLIP_CACHE=/data/cache \
    QUIK_CLIP_TRANSPORT=streamable-http \
    QUIK_CLIP_HOST=0.0.0.0 \
    QUIK_CLIP_PORT=8000

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE config.example.json ./
COPY src ./src

RUN uv sync --frozen --no-dev \
    && mkdir -p /data/cache

VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

ENTRYPOINT ["uv", "run", "--no-sync", "quik-clip-mcp"]
