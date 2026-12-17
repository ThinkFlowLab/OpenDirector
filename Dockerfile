# syntax=docker/dockerfile:1

FROM node:24.22.1-bookworm-slim AS build
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && test "$(uname -m)" = "x86_64"

WORKDIR /src
COPY package.json package-lock.json .nvmrc ./
RUN npm ci
COPY . .
RUN python3 -m venv /build-venv \
    && /build-venv/bin/python -m pip install --upgrade pip setuptools wheel \
    && OPENDIRECTOR_RELEASE_WHEEL=1 /build-venv/bin/python -m pip wheel . --no-deps --no-build-isolation --wheel-dir /wheels

FROM python:3.12-slim-bookworm AS runtime
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        ffmpeg \
        fonts-dejavu-core \
        fonts-noto-cjk \
        git \
        tar \
    && rm -rf /var/lib/apt/lists/* \
    && ffmpeg -hide_banner -encoders 2>&1 | grep -q libx264 \
    && command -v ffprobe >/dev/null

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp \
    OPENDIRECTOR_ROOT=/data \
    OPENDIRECTOR_CONTAINER=1 \
    OPENDIRECTOR_PORT=8000

COPY --from=build /wheels /wheels
RUN python -m pip install --no-cache-dir /wheels/*.whl \
    && rm -rf /wheels \
    && groupadd --gid 10001 opendirector \
    && useradd --uid 10001 --gid 10001 --home-dir /tmp --shell /usr/sbin/nologin opendirector \
    && mkdir -p /data \
    && chown 10001:10001 /data \
    && chmod 0700 /data

COPY docker/entrypoint.sh /usr/local/bin/opendirector-entrypoint
COPY docker/healthcheck.py /usr/local/bin/opendirector-healthcheck
RUN chmod 0755 /usr/local/bin/opendirector-entrypoint /usr/local/bin/opendirector-healthcheck

USER 10001:10001
EXPOSE 8000
# opendirector-healthcheck requests /api/health with X-OpenDirector-Request: 1.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["/usr/local/bin/opendirector-healthcheck"]
ENTRYPOINT ["/usr/local/bin/opendirector-entrypoint"]
