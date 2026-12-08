"""Where a paper project's files live.

Every component (pre-render hook, post-render hooks, dashboard server, CLI)
asks this module for paths instead of rebuilding them from environment
variables. Nothing here is resolved at import time: call ``current_project()``
when a path is needed, so a process whose environment changes (tests, the
server spawning Quarto) never works from a stale root.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
EXTENSION_NAME = "4dpaper"

FIG_ID_PATTERN = r"[A-Za-z0-9_-]+"
_FIG_ID_RE = re.compile(FIG_ID_PATTERN)


def is_valid_fig_id(fig_id: object) -> bool:
    """True when ``fig_id`` is safe to embed in a file name or URL path."""
    return isinstance(fig_id, str) and _FIG_ID_RE.fullmatch(fig_id) is not None


def require_fig_id(fig_id: object) -> str:
    if not is_valid_fig_id(fig_id):
        raise ValueError(f"invalid figure id: {fig_id!r} (allowed: {FIG_ID_PATTERN})")
    return fig_id  # type: ignore[return-value]


@dataclass(frozen=True)
class Project:
    """A paper workspace: the directory holding ``_quarto.yml`` and the ``.qmd`` files."""

    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", Path(self.root))

    # Directories

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def figures_dir(self) -> Path:
        return self.state_dir / "figures"

    @property
    def output_dir(self) -> Path:
        return self.root / "_output"

    @property
    def cache_dir(self) -> Path:
        return self.root / ".cache"

    # Project-level config files

    @property
    def styles_path(self) -> Path:
        return self.root / "_4dpaper_styles.yml"

    @property
    def shortcuts_path(self) -> Path:
        return self.root / "_shortcuts.yml"

    # Per-figure state written by the browser and read by the renderer

    def camera_path(self, fig_id: str) -> Path:
        return self.state_dir / f"camera_{require_fig_id(fig_id)}.json"

    def camera_lock_path(self, fig_id: str) -> Path:
        return self.state_dir / f"camera_{require_fig_id(fig_id)}_lock.json"

    def field_path(self, fig_id: str) -> Path:
        return self.state_dir / f"field_{require_fig_id(fig_id)}.json"

    # Generated figure assets

    def figure_path(self, fig_id: str, suffix: str) -> Path:
        """``state/figures/<fig_id><suffix>``; suffix includes the dot, e.g. ``.html``."""
        return self.figures_dir / f"{require_fig_id(fig_id)}{suffix}"

    def resolve(self, relative: str | os.PathLike[str]) -> Path:
        """Resolve a project-relative path; absolute paths are returned unchanged."""
        path = Path(relative)
        return path if path.is_absolute() else self.root / path


def project_root_from_env(default: str | os.PathLike[str] | None = None) -> Path:
    """The project root for this process.

    Precedence: ``QUARTO_PROJECT_DIR`` (set by Quarto for its hooks), then
    ``PROJECT_ROOT`` (set by the server and the Docker entrypoint), then
    ``default``, then the current directory.
    """
    for name in ("QUARTO_PROJECT_DIR", "PROJECT_ROOT"):
        value = os.environ.get(name, "").strip()
        if value:
            return Path(value)
    return Path(default) if default is not None else Path.cwd()


def current_project(default: str | os.PathLike[str] | None = None) -> Project:
    return Project(project_root_from_env(default))


def extension_dir() -> Path:
    """The Quarto extension that belongs to this installation of the library:
    the Lua filter, its assets and the hook scripts a paper's ``_quarto.yml``
    names. A workspace links to it (``fourdpapers init``)."""
    return APP_ROOT / "_extensions" / EXTENSION_NAME
