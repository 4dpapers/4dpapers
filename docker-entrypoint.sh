#!/bin/bash
set -euo pipefail

# 4Dpapers container entrypoint: prepare the mounted workspace, then start the server.

PROJECT_ROOT="${PROJECT_ROOT:-/workspace}"
PORT="${PORT:-5006}"
SKIP_INIT="${SKIP_INIT:-false}"
FOURD_DROP_PRIVILEGES="${FOURD_DROP_PRIVILEGES:-0}"
FOURD_CHOWN_WORKSPACE="${FOURD_CHOWN_WORKSPACE:-0}"
RUNTIME_USER="${FOURD_RUNTIME_USER:-fourd}"
RUNTIME_GROUP="${FOURD_RUNTIME_GROUP:-fourd}"
RUNTIME_HOME="${FOURD_RUNTIME_HOME:-/home/fourd}"

info() { echo "[4dpapers] $*"; }
warn() { echo "[4dpapers] WARNING: $*" >&2; }

mkdir -p "$PROJECT_ROOT"
info "Workspace: $PROJECT_ROOT"

# `fourdpapers init` creates what a workspace is missing (project file, state
# and output directories, a starter paper in an empty directory) and links the
# Quarto extension and render profiles of this image into it. It never
# overwrites the author's files, so it runs on every start.
if [ "$SKIP_INIT" = false ]; then
    python -m fourdpapers init "$PROJECT_ROOT" > /dev/null
else
    python -m fourdpapers init "$PROJECT_ROOT" --no-starter > /dev/null
fi

export PYTHONUNBUFFERED=1
export PROJECT_ROOT
export PORT
# Inside the container the server must listen on every interface to be
# reachable through the published port. Who can reach that port is decided by
# how it is published (docker-compose.yml publishes on 127.0.0.1 by default).
export FOURD_BIND_ADDRESS="${FOURD_BIND_ADDRESS:-0.0.0.0}"
export DISPLAY=""
export PYVISTA_OFF_SCREEN=true
export VTK_DEFAULT_RENDER_WINDOW_OFFSCREEN=1
export HOME="${HOME:-$RUNTIME_HOME}"
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
mkdir -p "$HOME" "$XDG_CACHE_HOME" "$XDG_CONFIG_HOME"

if [ "$FOURD_CHOWN_WORKSPACE" = "1" ]; then
    info "Applying workspace ownership to ${RUNTIME_USER}:${RUNTIME_GROUP}"
    chown -R "${RUNTIME_USER}:${RUNTIME_GROUP}" "$PROJECT_ROOT"
fi
if [ "$(id -u)" = "0" ]; then
    chown -R "${RUNTIME_USER}:${RUNTIME_GROUP}" "$HOME"
fi

if [ "$FOURD_DROP_PRIVILEGES" = "1" ]; then
    info "Dropping privileges to ${RUNTIME_USER}:${RUNTIME_GROUP}"
    exec gosu "${RUNTIME_USER}:${RUNTIME_GROUP}" python -m fourdpapers serve --port "$PORT"
fi
exec python -m fourdpapers serve --port "$PORT"
