"""Resolve what to render: the paper and its citation style."""
from __future__ import annotations

from pathlib import Path

from fourdpapers.project import Project

from .errors import InvalidRequest, TargetNotFound

_DEFAULT_PAPERS = ("main.qmd", "analysis_report.qmd")

# Citation-style key -> CSL file shipped with the extension. The default
# author-date style is pandoc's built-in and needs no file.
_CSL_FILES = {"numeric": "numeric.csl"}
_BUILTIN_STYLES = {"", "author-date"}


def find_main_qmd(project: Project) -> Path | None:
    """The default paper: ``main.qmd``, else ``analysis_report.qmd``, else the
    first root-level ``.qmd`` by name. ``None`` when the project has no paper."""
    for name in _DEFAULT_PAPERS:
        candidate = project.root / name
        if candidate.is_file():
            return candidate
    candidates = sorted(path for path in project.root.glob("*.qmd") if path.is_file())
    return candidates[0] if candidates else None


def resolve_target(project: Project, target: str | None) -> Path:
    """The paper named by ``target``, which must be a ``.qmd`` at the project root."""
    name = (target or "").strip()
    if not name:
        main = find_main_qmd(project)
        if main is None:
            raise TargetNotFound("the project has no .qmd file at its root")
        return main
    if Path(name).name != name or not name.endswith(".qmd") or name.startswith("."):
        raise TargetNotFound(f"target must be a .qmd file at the project root, got {name!r}")
    path = project.root / name
    if not path.is_file():
        raise TargetNotFound(f"target not found: {name}")
    return path


def csl_directory() -> Path:
    import fourdpaper.export_templates as anchor

    return Path(anchor.__file__).resolve().parent / "csl"


def resolve_csl(style: str | None) -> Path | None:
    key = (style or "").strip().lower()
    if key in _BUILTIN_STYLES:
        return None
    file_name = _CSL_FILES.get(key)
    if file_name is None:
        known = sorted(_BUILTIN_STYLES - {""} | set(_CSL_FILES))
        raise InvalidRequest(f"unknown citation style {style!r}; expected one of {known}")
    path = csl_directory() / file_name
    if not path.is_file():
        raise InvalidRequest(f"citation style file is missing: {path}")
    return path
