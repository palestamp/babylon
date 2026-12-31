# syntax=docker/dockerfile:1
FROM python:3.15-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

# Herodotus's page; the output is the same for every platform, so it is built once, on the builder's own
FROM --platform=$BUILDPLATFORM node:26-slim AS client
WORKDIR /src/clients/herodotus
COPY clients/herodotus/package.json clients/herodotus/package-lock.json ./
RUN npm ci
COPY clients/herodotus .
RUN npm run build

FROM python:3.15-slim-bookworm
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY ./webapp .
COPY --from=client /src/webapp/herodotus/static ./herodotus/static
COPY docker/entrypoint.sh ./docker-entrypoint.sh

# Hashed and compressed static files for WhiteNoise; the key is a build-time placeholder only.
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput

RUN useradd --system --uid 10001 --home-dir /app babylon \
    && mkdir -p /var/opt/babylon \
    && chown babylon /var/opt/babylon

# The version the admin shows; copied last, as every release changes it.
COPY pyproject.toml .

VOLUME /var/opt/babylon
# Starts as root only to chown a bind-mounted data directory; the entrypoint then drops to `babylon`.

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]

ENTRYPOINT ["./docker-entrypoint.sh"]
