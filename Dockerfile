# 4Dpapers - Containerized Scientific Paper Authoring
FROM python:3.11-slim

# Version baked in at build time (passed by CI from the VERSION file)
ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="4Dpapers" \
      org.opencontainers.image.description="Browser-based IDE for interactive scientific papers" \
      org.opencontainers.image.version="$APP_VERSION" \
      org.opencontainers.image.source="https://github.com/4dpapers/4dpapers"

# Install system dependencies (Quarto, git, etc.)
# Acquire::Retries: a single dropped connection to the mirror must not fail
# a build that downloads several hundred packages.
RUN apt-get -o Acquire::Retries=5 update && apt-get -o Acquire::Retries=5 install -y \
    curl \
    git \
    gosu \
    ca-certificates \
    libgl1-mesa-dev \
    libegl1-mesa-dev \
    libgles2-mesa-dev \
    libosmesa6-dev \
    libglfw3-dev \
    xvfb \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libfontconfig1 \
    latexmk \
    lmodern \
    texlive-fonts-recommended \
    texlive-latex-base \
    texlive-latex-extra \
    texlive-latex-recommended \
    texlive-luatex \
    && rm -rf /var/lib/apt/lists/*

# Install Quarto at a pinned version (architecture-aware). CI must test with
# the same version.
ARG QUARTO_VERSION=1.8.27
RUN ARCH=$(dpkg --print-architecture) && \
    curl -fsSL "https://github.com/quarto-dev/quarto-cli/releases/download/v${QUARTO_VERSION}/quarto-${QUARTO_VERSION}-linux-${ARCH}.deb" -o quarto.deb && \
    dpkg -i quarto.deb && \
    rm quarto.deb

# Create app directory (contains the 4Dpapers application code)
WORKDIR /app

# Create a dedicated unprivileged runtime user. The entrypoint may still start
# as root so it can initialize/chown a bind-mounted workspace before dropping.
RUN groupadd --system --gid 10001 fourd && \
    useradd --system --uid 10001 --gid 10001 --create-home --home-dir /home/fourd --shell /usr/sbin/nologin fourd

# Install Python dependencies first (cached unless requirements.txt changes)
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copy application code (changes more frequently — after pip for cache efficiency)
COPY fourdpapers /app/fourdpapers
COPY dashboard /app/dashboard
COPY development/quick-export /app/development/quick-export
COPY _extensions /app/_extensions
COPY scripts /app/scripts
COPY serve.py /app/serve.py
COPY VERSION /app/VERSION
COPY pyproject.toml /app/pyproject.toml
COPY _quarto-apphtml.yml /app/_quarto-apphtml.yml
COPY _quarto-paperview.yml /app/_quarto-paperview.yml
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

# Install the project itself as an editable package so `fourdpapers` and
# `dashboard` are importable from the server, the Quarto hooks and executable
# cells alike. Editable, because the library finds the Quarto extension
# (/app/_extensions/4dpaper) next to its own source.
RUN pip install --no-cache-dir -e /app

# Create project volume mount point
WORKDIR /workspace

# Default port; set PORT at run time to change it
EXPOSE 5006

HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -fsS "http://localhost:${PORT:-5006}/api/health" || exit 1

# Entry point: initialize project structure and start server
ENTRYPOINT ["/app/docker-entrypoint.sh"]
