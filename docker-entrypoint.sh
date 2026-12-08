#!/bin/bash
set -euo pipefail

# 4Dpapers container entrypoint: prepare the mounted workspace, then start the server.

APP_ROOT="${FOURD_APP_ROOT:-/app}"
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

# Link an application file or directory into the workspace.
# An existing symlink is refreshed. Anything else already at the destination
# is the user's and is left alone: `ln -sfn` into a real directory would nest
# the link inside it, and `ln -sf` over a real file would delete the file.
link_into_workspace() {
    local source="$1" destination="$2"
    if [ -L "$destination" ]; then
        ln -sfn "$source" "$destination"
    elif [ -e "$destination" ]; then
        warn "$destination exists and is not a link to $source; using the workspace's own copy"
    else
        ln -s "$source" "$destination"
    fi
}

write_quarto_project() {
    cat > "$PROJECT_ROOT/_quarto.yml" << 'EOF'
project:
  title: "4Dpapers Project"
  output-dir: _output
  pre-render:
    - _extensions/4dpaper/4dpaper.py
  post-render:
    - _extensions/4dpaper/inject_figures.py
    - _extensions/4dpaper/cache_bust_assets.py
filters:
  - _extensions/4dpaper/breakable-code.lua
EOF
}

write_starter_paper() {
    mkdir -p "$PROJECT_ROOT/sections" "$PROJECT_ROOT/data" "$PROJECT_ROOT/media"
    cat > "$PROJECT_ROOT/main.qmd" << 'EOF'
---
title: "4Dpapers Scientific Analysis"
subtitle: "Powered by Quarto + vtk.js"
author:
  - name: "Your Name"
    affiliation: "Your Institution"
date: today
abstract: |
  This is a 4Dpapers project. Use the dashboard to:
  - Edit QMD files
  - Insert interactive 3D figures
  - Compile to HTML or PDF
format:
  html:
    code-fold: true
    toc: true
  pdf:
    keep-tex: false
jupyter: python3
---

# Introduction

Replace this with your content.

{{< include sections/01_introduction.qmd >}}
EOF
    cat > "$PROJECT_ROOT/sections/01_introduction.qmd" << 'EOF'
## Introduction

Add your introduction here.
EOF
    cat > "$PROJECT_ROOT/references.bib" << 'EOF'
@article{example2024,
  title={Example Citation},
  author={Example, Author},
  year={2024}
}
EOF
}

write_gitignore() {
    cat > "$PROJECT_ROOT/.gitignore" << 'EOF'
# Build artifacts
_output/
_freeze/
.quarto/

# State files (runtime)
state/figures/
state/*.json
state/upload_tmp/

# Configuration (machine-specific)
_shortcuts.yml

# Python
__pycache__/
*.py[cod]
.venv/
venv/

# IDE
.vscode/
.cursor/
*.swp
.DS_Store
EOF
}

mkdir -p "$PROJECT_ROOT"
info "Workspace: $PROJECT_ROOT"

if compgen -G "$PROJECT_ROOT/*.qmd" > /dev/null || [ -f "$PROJECT_ROOT/_quarto.yml" ]; then
    info "Existing project detected"
elif [ "$SKIP_INIT" = false ]; then
    info "Empty workspace: creating a starter paper"
    write_starter_paper
fi

[ -f "$PROJECT_ROOT/_quarto.yml" ] || write_quarto_project
[ -f "$PROJECT_ROOT/.gitignore" ] || write_gitignore
mkdir -p "$PROJECT_ROOT/state/figures" "$PROJECT_ROOT/_output"

# Quarto resolves the extension and render profiles relative to the project.
if [ -d "$PROJECT_ROOT/_extensions" ] && [ ! -L "$PROJECT_ROOT/_extensions" ]; then
    # The project has extensions of its own: add ours beside them.
    link_into_workspace "$APP_ROOT/_extensions/4dpaper" "$PROJECT_ROOT/_extensions/4dpaper"
else
    link_into_workspace "$APP_ROOT/_extensions" "$PROJECT_ROOT/_extensions"
fi
for profile in _quarto-apphtml.yml _quarto-paperview.yml; do
    link_into_workspace "$APP_ROOT/$profile" "$PROJECT_ROOT/$profile"
done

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

cd "$APP_ROOT"
if [ "$FOURD_DROP_PRIVILEGES" = "1" ]; then
    info "Dropping privileges to ${RUNTIME_USER}:${RUNTIME_GROUP}"
    exec gosu "${RUNTIME_USER}:${RUNTIME_GROUP}" python serve.py --port "$PORT"
fi
exec python serve.py --port "$PORT"
