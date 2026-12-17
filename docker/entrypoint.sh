#!/bin/sh
set -eu

export OPENDIRECTOR_CONTAINER="${OPENDIRECTOR_CONTAINER:-1}"
export OPENDIRECTOR_ROOT="${OPENDIRECTOR_ROOT:-/data}"
export OPENDIRECTOR_PORT="${OPENDIRECTOR_PORT:-8000}"

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

exec opendirector serve \
    --host 0.0.0.0 \
    --port "$OPENDIRECTOR_PORT" \
    --log-level "${OPENDIRECTOR_LOG_LEVEL:-info}"
