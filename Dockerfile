# syntax=docker/dockerfile:1
FROM node:24-slim AS web-build
WORKDIR /app/apps/web
ARG NPM_REGISTRY=https://registry.npmjs.org
ENV NPM_CONFIG_REGISTRY=${NPM_REGISTRY} \
    COREPACK_NPM_REGISTRY=${NPM_REGISTRY}
RUN corepack enable
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
COPY apps/web/patches ./patches
RUN pnpm config set registry ${NPM_REGISTRY} && pnpm install --frozen-lockfile
COPY apps/web/ ./
COPY tests/fixtures/model_naming_cases.json /app/tests/fixtures/model_naming_cases.json
ARG NEXT_PUBLIC_API_URL=http://localhost:8400
ARG NEXT_PUBLIC_GATEWAY_URL=http://127.0.0.1:3421
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL} \
    NEXT_PUBLIC_GATEWAY_URL=${NEXT_PUBLIC_GATEWAY_URL} \
    NEXT_TELEMETRY_DISABLED=1
RUN pnpm build

FROM node:24-slim AS node-runtime

FROM python:3.12-slim AS python-build
ARG UV_DEFAULT_INDEX=https://pypi.org/simple
ENV UV_LINK_MODE=copy \
    UV_DEFAULT_INDEX=${UV_DEFAULT_INDEX}
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        pkg-config \
        python3-dev \
        libcairo2-dev \
        libglib2.0-dev \
        libgirepository1.0-dev \
        libgirepository-2.0-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.2 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        libstdc++6 \
        libcairo2 \
        libglib2.0-0 \
        libgirepository-2.0-0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY --from=python-build /app/.venv ./.venv
COPY apps ./apps
COPY packages ./packages
COPY skills ./skills
COPY tests/fixtures/magpie_parity/agent-catalog.json ./tests/fixtures/magpie_parity/agent-catalog.json
COPY --from=web-build /app/apps/web/.next/standalone ./web
COPY --from=web-build /app/apps/web/.next/static ./web/apps/web/.next/static
COPY --from=web-build /app/apps/web/public ./web/apps/web/public
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH="/app/packages:/app" \
    OPENTALOS_DATA_DIR=/data \
    OPENTALOS_DB_PATH=/data/chat.db
VOLUME ["/data"]
EXPOSE 8400 3421 3010
CMD ["uvicorn", "main:app", "--app-dir", "apps/api", "--host", "0.0.0.0", "--port", "8400"]
