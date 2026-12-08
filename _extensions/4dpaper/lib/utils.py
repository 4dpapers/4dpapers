"""Path resolution, output freshness and signing shared by the figure generators."""
from __future__ import annotations

import hashlib
import json
import sys
from functools import lru_cache
from pathlib import Path

# The library should not depend on the server package; document signing is
# due to move out of `dashboard`.
from dashboard.document_signing import sign_html_file_if_configured
from fourdpapers.project import Project, current_project

from ..shortcut_resolver import ShortcutResolver


def sign_output_html(output_path: Path) -> None:
    """Append a signature block when HTML signing is configured."""
    if sign_html_file_if_configured(output_path):
        print(f"Signed HTML: {output_path}", file=sys.stderr)


@lru_cache(maxsize=8)
def _resolver(root: Path, shortcuts_path: Path, stamp: int | None) -> ShortcutResolver:
    return ShortcutResolver(config_path=shortcuts_path, project_root=root)


def shortcut_resolver(project: Project | None = None) -> ShortcutResolver:
    """The `@shortcut` resolver of the current project, reloaded when `_shortcuts.yml` changes."""
    project = project or current_project()
    path = project.shortcuts_path
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    return _resolver(project.root, path, stamp)


def resolve_src_path(src: str, project: Project | None = None) -> Path:
    """Resolve a `src` attribute: `@shortcut/sub/path`, absolute, or project-relative.

    Raises ValueError for an unknown shortcut.
    """
    return shortcut_resolver(project).resolve(src)


def fingerprint(payload: dict) -> str:
    """A stable digest of everything that determines a figure's content."""
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def code_fingerprint() -> str:
    """Digest of the generator code, so figures are rebuilt when it changes."""
    package_dir = Path(__file__).resolve().parent.parent
    digest = hashlib.sha256()
    for path in sorted([*package_dir.glob("lib/*.py"), package_dir / "4dpaper.py"]):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    """A JSON object from disk; {} when the file is missing or is something else."""
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def outputs_fresh(outputs: list[Path], meta_path: Path, expected_fingerprint: str, deps: list[Path]) -> bool:
    """True when every output exists, was built from the same inputs, and is newer than `deps`.

    `deps` are files whose content is not part of the fingerprint (the data
    source, the saved camera); missing ones are ignored.
    """
    if read_json(meta_path).get("fingerprint") != expected_fingerprint:
        return False
    try:
        oldest = min(path.stat().st_mtime_ns for path in outputs)
    except OSError:
        return False
    for dep in deps:
        try:
            if dep.stat().st_mtime_ns >= oldest:
                return False
        except OSError:
            continue
    return True


def write_meta(meta_path: Path, expected_fingerprint: str, shows: dict | None) -> None:
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps({"fingerprint": expected_fingerprint, "shows": shows}, indent=2))
