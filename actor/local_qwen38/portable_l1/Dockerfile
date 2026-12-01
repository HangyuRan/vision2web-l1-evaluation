# Build this image on the same CPU architecture as the target compute nodes.
# The base image supports amd64 and arm64; no ARM-only image archive is reused.
FROM docker.io/library/node:22.23.4-bookworm-slim@sha256:5ec23b7c622b00547753bc6ffd78085dd868a68aeb41c8e0a1418f033e13d96d
ENV DEBIAN_FRONTEND=noninteractive TZ=UTC PIP_BREAK_SYSTEM_PACKAGES=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash curl wget git vim nano unzip jq ripgrep ca-certificates \
    build-essential pkg-config libssl-dev libffi-dev \
    python3 python3-pip python3-venv python3-dev \
    postgresql postgresql-client libpq-dev redis-server sqlite3 \
    libsqlite3-dev nginx tmux sudo locales chromium \
    && ln -s /usr/bin/python3 /usr/local/bin/python \
    && mkdir -p /opt/google/chrome \
    && ln -s /usr/bin/chromium /opt/google/chrome/chrome \
    && rm -rf /var/lib/apt/lists/*
RUN npm install -g pnpm@12.18.0 typescript@7.0.2 ts-node@10.9.2 \
    @playwright/cli@0.1.24 @anthropic-ai/claude-code@2.1.221
RUN python -m pip install --no-cache-dir --ignore-installed \
    flask==3.1.3 fastapi==0.162.2 'uvicorn[standard]==0.54.0' django==5.2.19 \
    requests==2.34.2 httpx==0.28.1 aiohttp==3.14.5 sqlalchemy==2.1.8 \
    psycopg2-binary==2.9.13 redis==8.1.0 pymongo==4.19.0 celery==5.7.0 \
    pytest==9.2.0 black==26.10.1 ruff==0.17.4 playwright==1.65.0 \
    Pillow==13.0.0 numpy==2.4.6
RUN playwright install --with-deps chromium \
    && playwright-cli install --skills claude --global \
    && playwright-cli install --skills agents --global
ENV PLAYWRIGHT_MCP_SANDBOX=false
RUN mkdir -p /workspace
WORKDIR /workspace
CMD ["/bin/bash"]
