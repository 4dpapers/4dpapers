"""Path resolution, output freshness and signing shared by the figure generators."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

from fourdpapers.project import Project, current_project
from fourdpapers.signing import sign_html_file_if_configured

from .shortcuts import ShortcutResolver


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
    """Digest of everything that turns data into a figure, so figures are
    rebuilt when any of it changes: this package, the readers, and the
    versions of the libraries that draw."""
    import pyvista
    import vtk

    package_dir = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    digest.update(f"pyvista {pyvista.__version__} vtk {vtk.vtkVersion.GetVTKVersion()}".encode())
    sources = [*package_dir.glob("*.py"), *package_dir.glob("assets/*"), *(package_dir.parent / "readers").glob("*.py")]
    for path in sorted(sources):
        digest.update(str(path.relative_to(package_dir.parent)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    """A JSON object from disk; {} when the file is missing or is something else."""
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def outputs_fresh(outputs: list[Path], meta_path: Path, expected_fingerprint: str) -> bool:
    """True when every output exists and was built from the same inputs."""
    if read_json(meta_path).get("fingerprint") != expected_fingerprint:
        return False
    return all(path.is_file() for path in outputs)


_HEAVY_DATA = re.compile(r"""[^\s<>"':]+\.(?:h5|hdf5|hdf|bin|raw)""", re.IGNORECASE)


def source_files(src: Path) -> list[Path]:
    """Every file a data source is read from.

    A source is often an index naming other files (a `.series` or `.pvd`), a
    marker in a case directory (`.foam`), or a description of data stored
    beside it (`.xdmf`, EnSight `.case`). The figure depends on all of them.
    """
    src = Path(src)
    if src.is_dir():
        return sorted(path for path in src.rglob("*") if path.is_file())
    name = src.name.lower()
    try:
        if name.endswith((".foam", ".openfoam")):
            return sorted(path for path in src.parent.rglob("*") if path.is_file())
        if name.endswith(".case"):
            return sorted(path for path in src.parent.iterdir() if path.is_file())
        members: list[str] = []
        if name.endswith(".series"):
            index = json.loads(src.read_text(encoding="utf-8"))
            members = [entry["name"] for entry in index.get("files", []) if isinstance(entry.get("name"), str)]
        elif name.endswith(".pvd"):
            from xml.etree import ElementTree

            members = [el.get("file") for el in ElementTree.parse(src).iter() if el.get("file")]
        elif name.endswith((".xdmf", ".xmf")):
            members = _HEAVY_DATA.findall(src.read_text(encoding="utf-8", errors="replace"))
        return [src, *sorted({src.parent / member for member in members})]
    except Exception:
        # An index that cannot be read is the reader's to report; the figure
        # then depends on the index alone.
        return [src]


def source_signature(src: Path) -> list:
    """Name, size and modification time of every file behind a data source."""
    base = src if src.is_dir() else src.parent
    signature = []
    for path in source_files(src):
        try:
            stat = path.stat()
        except OSError:
            signature.append([os.path.relpath(path, base), None, None])
            continue
        signature.append([os.path.relpath(path, base), stat.st_size, stat.st_mtime_ns])
    return signature


def write_meta(meta_path: Path, expected_fingerprint: str, shows: dict | None) -> None:
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps({"fingerprint": expected_fingerprint, "shows": shows}, indent=2))
