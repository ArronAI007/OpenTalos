# syntax=docker/dockerfile:1
FROM node:24-slim AS web-build
WORKDIR /app/apps/web
RUN corepack enable
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
COPY apps/web/patches ./patches
RUN pnpm install --frozen-lockfile
COPY apps/web/ ./
ARG NEXT_PUBLIC_API_URL=http://localhost:8400
ARG NEXT_PUBLIC_GATEWAY_URL=http://127.0.0.1:3421
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL} \
    NEXT_PUBLIC_GATEWAY_URL=${NEXT_PUBLIC_GATEWAY_URL} \
    NEXT_TELEMETRY_DISABLED=1
RUN pnpm build

FROM node:24-slim AS node-runtime

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=ghcr.io/astral-sh/uv:0.9.2 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY apps ./apps
COPY packages ./packages
COPY skills ./skills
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
