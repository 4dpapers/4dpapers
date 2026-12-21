"""`fourdpapers`: the command line an agent (or a person) drives 4Dpapers with.

    fourdpapers inspect  DATA                     what a dataset contains
    fourdpapers snapshot DATA -o x.png            one picture of it, no paper needed
    fourdpapers init     DIR                      make a directory a paper workspace
    fourdpapers validate PAPER.qmd                check a paper before rendering it
    fourdpapers render   PAPER.qmd --to html|pdf  build the paper
    fourdpapers state    show|list|set-camera|set-field|clear ...
    fourdpapers doctor                            is everything the tool needs installed?
    fourdpapers serve    --workspace DIR          the browser dashboard

Every command but `serve` prints exactly one JSON object on stdout and keeps
progress and library chatter on stderr. The object always has `"ok"`; when it
is false there is an `"error"` and the exit status is 1. A malformed command
line exits 2 with a usage message on stderr.

`--format text` (before or after the command) prints a short plain summary a
person can read instead; JSON stays the default, also on a terminal.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .project import Project, is_valid_fig_id
from .publish import find_quarto


class CommandError(Exception):
    """A command could not do what was asked. `details` joins the JSON output."""

    def __init__(self, message: str, **details) -> None:
        super().__init__(message)
        self.details = details


# ── inspect ───────────────────────────────────────────────────────────────────


def _array_summary(mesh, name: str, association: str) -> dict:
    data = mesh.point_data if association == "point" else mesh.cell_data
    array = data[name]
    components = 1 if array.ndim == 1 else int(array.shape[1])
    return {"association": association, "components": components, "dtype": str(array.dtype)}


def inspect(args) -> dict:
    from .readers import ReaderError, open_dataset
    from .readers._registry import _detect

    path = Path(args.data).expanduser()
    try:
        dataset = open_dataset(path)
    except (FileNotFoundError, ReaderError) as exc:
        raise CommandError(str(exc)) from exc
    with dataset:
        if dataset.n_steps == 0:
            raise CommandError(f"{path} has no time steps (for a solver case: has it been run?)")
        step = _step_index(args.step, dataset.n_steps)
        try:
            mesh = dataset.mesh(step)
            names = dataset.fields() if args.all_steps else dataset.fields(step)
        except ReaderError as exc:
            raise CommandError(str(exc)) from exc

        fields = {}
        for association in ("point", "cell"):
            for name in getattr(names, association):
                # Point data wins where a name exists as both, as it does when a figure is drawn.
                if name in fields:
                    continue
                at_step = mesh.point_data if association == "point" else mesh.cell_data
                summary = (
                    _array_summary(mesh, name, association) if name in at_step
                    else {"association": association, "components": None, "dtype": None}
                )
                if not args.no_ranges:
                    try:
                        low, high = dataset.field_range(name, None if args.all_steps else [step])
                        summary["range"] = [low, high]
                    except (KeyError, ReaderError):
                        summary["range"] = None
                fields[name] = summary

        return {
            "path": str(dataset.path),
            "format": _detect(dataset.path).name,
            "n_steps": dataset.n_steps,
            "time_steps": list(dataset.time_steps),
            "step": step,
            "mesh": {
                "type": type(mesh).__name__,
                "n_points": int(mesh.n_points),
                "n_cells": int(mesh.n_cells),
                "bounds": [float(v) for v in mesh.bounds],
            },
            "fields": fields,
            "ranges_cover": None if args.no_ranges else ("all steps" if args.all_steps else f"step {step}"),
        }


def _step_index(spec: str, n_steps: int) -> int:
    from .figures.view import resolve_time_index

    text = str(spec).strip().lower()
    if text not in ("first", "mid", "last"):
        try:
            index = int(text)
        except ValueError:
            raise CommandError(f"time must be first, mid, last or a step index, got {spec!r}") from None
        if not 0 <= index < n_steps:
            raise CommandError(f"step {index} is out of range: the data has steps 0 to {n_steps - 1}")
    return resolve_time_index(text, n_steps)


# ── snapshot ──────────────────────────────────────────────────────────────────


def _camera_argument(value: str | None):
    """A camera from the command line: a view preset, JSON, or `@file.json`."""
    from .figure_state import InvalidState, normalize_camera
    from .figures.state import VIEW_PRESETS

    if value is None:
        return None
    if value in VIEW_PRESETS:
        return value
    text = value
    if value.startswith("@"):
        try:
            text = Path(value[1:]).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise CommandError(f"cannot read camera file: {exc}") from exc
    try:
        return normalize_camera(json.loads(text))
    except json.JSONDecodeError:
        raise CommandError(
            f"camera must be one of {', '.join(VIEW_PRESETS)}, a JSON object with position, "
            "focal_point and view_up, or @path to a file holding one"
        ) from None
    except InvalidState as exc:
        raise CommandError(f"invalid camera: {exc}") from exc


def snapshot(args) -> dict:
    from .figures import view as figure_view
    from .figures.render import generate_html_figure, generate_png_figure
    from .readers import ReaderError

    source = Path(args.data).expanduser().resolve()
    if not source.exists():
        raise CommandError(f"No such file or directory: {source}")
    camera = _camera_argument(args.camera)
    output = Path(args.output).expanduser().resolve()
    html_output = Path(args.html).expanduser().resolve() if args.html else None

    # Nothing but the requested files is written: no project state is read, and
    # no cache is left in the directory the command happens to run in.
    with figure_view.decimation_cache(None):
        try:
            session = figure_view.open_session(source)
            if session.n_steps == 0:
                raise CommandError(f"{source} has no time steps (for a solver case: has it been run?)")
            step = _step_index(args.time, session.n_steps)
            available = session.field_names_at(step)
            field_name = args.field or ""
            if field_name and field_name not in available:
                raise CommandError(
                    f"field {field_name!r} is not in the data at step {step}", available_fields=available
                )
            view = figure_view.resolve_view(
                source, field=field_name, time_spec=str(step), decimate=args.decimate, label="snapshot",
            )
            style = {"cmap": args.cmap, "background": args.background}
            used = generate_png_figure(
                view, output, fig_id="snapshot", camera=camera or "iso", vector_twin=False, **style,
            )
            if html_output is not None:
                generate_html_figure(view, html_output, fig_id="snapshot", camera=used, **style)
            return {
                "output": str(output),
                "html": None if html_output is None else str(html_output),
                "source": str(source),
                "field": field_name or None,
                "available_fields": available,
                "step": step,
                "time": session.time_steps[step] if step < len(session.time_steps) else None,
                "n_steps": session.n_steps,
                "range": view.clim(),
                "camera": used,
                "size": [900, 600],
            }
        except (ReaderError, RuntimeError, ValueError, SystemExit) as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from exc
        finally:
            figure_view.close_sessions()


# ── init ──────────────────────────────────────────────────────────────────────


def init(args) -> dict:
    from .scaffold import init_workspace

    try:
        report = init_workspace(args.directory, starter=not args.no_starter)
    except OSError as exc:
        raise CommandError(f"cannot prepare {args.directory}: {exc}") from exc
    for warning in report.warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    return report.as_dict()


# ── validate ──────────────────────────────────────────────────────────────────


def _paper(argument: str) -> tuple[Project, Path]:
    """The project and the root paper named by a path to a .qmd or to a project directory."""
    from .publish import find_main_qmd

    path = Path(argument).expanduser().resolve()
    if path.is_dir():
        project = Project(path)
        paper = find_main_qmd(project)
        if paper is None:
            raise CommandError(f"{path} has no .qmd file at its root")
        return project, paper
    if not path.is_file() or path.suffix != ".qmd":
        raise CommandError(f"not a .qmd file or a project directory: {path}")
    return Project(path.parent), path


def _issue(code: str, message: str, origin: str = "", figure: str | None = None) -> dict:
    file_name, _, line = origin.rpartition(":")
    issue: dict = {"code": code, "message": message}
    if file_name and line.isdigit():
        issue.update(file=file_name, line=int(line))
    elif origin:
        issue["file"] = origin
    if figure:
        issue["figure"] = figure
    return issue


def _parser_warning(text: str) -> dict:
    """A parser warning is `file:line: message`."""
    head, _, message = text.partition(": ")
    file_name, _, line = head.rpartition(":")
    if file_name and line.isdigit():
        return {"code": "shortcode", "message": message, "file": file_name, "line": int(line)}
    return {"code": "shortcode", "message": text}


def _figure_sources(spec) -> list[tuple[str, str, tuple[str, ...], str]]:
    """(source, field, extra fields, time) of everything a figure draws."""
    if hasattr(spec, "sources"):
        return [(s.src, s.field, s.fields, spec.time) for s in spec.sources]
    if hasattr(spec, "subfigures"):
        return [(s.src, getattr(s, "field", ""), getattr(s, "fields", ()), getattr(s, "time", "")) for s in spec.subfigures]
    return [(spec.src, getattr(spec, "field", ""), getattr(spec, "fields", ()), getattr(spec, "time", ""))]


def _check_project(project: Project) -> list[dict]:
    from .project import extension_dir

    problems = []
    quarto_yml = project.root / "_quarto.yml"
    if not quarto_yml.is_file():
        problems.append(_issue("project", "no _quarto.yml: run `fourdpapers init` on this directory", "_quarto.yml"))
    else:
        text = quarto_yml.read_text(encoding="utf-8", errors="replace")
        if "_extensions/4dpaper/4dpaper.py" not in text:
            problems.append(_issue(
                "project", "_quarto.yml does not list the pre-render hook _extensions/4dpaper/4dpaper.py: "
                "figures will not be generated", "_quarto.yml"))
        if "output-dir: _output" not in text:
            problems.append(_issue("project", "_quarto.yml must set `output-dir: _output`", "_quarto.yml"))
    hook = project.root / "_extensions" / "4dpaper" / "4dpaper.py"
    if not hook.is_file():
        problems.append(_issue(
            "project", "the 4dpaper extension is not linked into this project: run `fourdpapers init`", "_extensions"))
    elif hook.resolve().parent != extension_dir().resolve():
        problems.append(_issue(
            "project", f"_extensions/4dpaper is {hook.resolve().parent}, not this installation's "
            f"{extension_dir().resolve()}: run `fourdpapers init`", "_extensions"))
    return problems


def validate(args) -> dict:
    from .figures.build import read_documents
    from .figures.parser import GraphPanelSpec, GraphSpec
    from .figures.utils import resolve_src_path

    project, paper = _paper(args.paper)
    documents = read_documents(project, [paper])
    errors = _check_project(project)
    warnings = [_parser_warning(text) for _, doc in documents for text in doc.warnings]

    figures, seen = [], {}
    datasets: dict[Path, object] = {}
    try:
        for _, doc in documents:
            for spec in doc.figures():
                ids = [spec.id, *(sub.id for sub in getattr(spec, "subfigures", ()))]
                for fig_id in ids:
                    if fig_id in seen and seen[fig_id] != spec.origin:
                        errors.append(_issue(
                            "duplicate-id", f"figure id '{fig_id}' is already used at {seen[fig_id]}",
                            spec.origin, fig_id))
                    seen.setdefault(fig_id, spec.origin)
                entry = {"id": spec.id, "kind": spec.kind, "origin": spec.origin, "sources": []}
                figures.append(entry)
                is_graph = isinstance(spec, (GraphSpec, GraphPanelSpec))
                for src, field_name, extra, time_spec in _figure_sources(spec):
                    try:
                        resolved = resolve_src_path(src, project)
                    except ValueError as exc:
                        errors.append(_issue("unknown-shortcut", str(exc), spec.origin, spec.id))
                        continue
                    entry["sources"].append(str(resolved))
                    if not resolved.exists():
                        errors.append(_issue(
                            "missing-source", f"source not found: {resolved} (src=\"{src}\")", spec.origin, spec.id))
                        continue
                    if args.no_data:
                        continue
                    if is_graph:
                        errors.extend(_check_graph(resolved, spec))
                        continue
                    errors.extend(_check_data(datasets, resolved, spec, field_name, extra, time_spec, warnings))
    finally:
        for dataset in datasets.values():
            dataset.close()  # type: ignore[attr-defined]

    def relative(path: Path) -> str:
        try:
            return str(path.resolve().relative_to(project.root.resolve()))
        except ValueError:
            return str(path)

    result = {
        "project": str(project.root),
        "paper": paper.name,
        "documents": [relative(path) for path, _ in documents],
        "figures": figures,
        "errors": errors,
        "warnings": warnings,
        "data_checked": not args.no_data,
    }
    if errors:
        raise CommandError(f"{len(errors)} problem(s) found in {paper.name}", **result)
    return result


def _check_graph(path: Path, spec) -> list[dict]:
    try:
        figure = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue("unreadable-source", f"{path.name} is not valid JSON: {exc}", spec.origin, spec.id)]
    if not isinstance(figure, dict) or not isinstance(figure.get("data"), list):
        return [_issue(
            "unreadable-source", f"{path.name} is not a Plotly figure (a JSON object with a 'data' list)",
            spec.origin, spec.id)]
    return []


def _check_data(datasets, path, spec, field_name, extra, time_spec, warnings) -> list[dict]:
    from .readers import ReaderError, open_dataset

    problems = []
    try:
        if path not in datasets:
            datasets[path] = open_dataset(path)
        dataset = datasets[path]
        n_steps = dataset.n_steps
        if n_steps == 0:
            return [_issue("unreadable-source", f"{path.name} has no time steps", spec.origin, spec.id)]
        text = str(time_spec).strip().lower()
        if text.lstrip("-").isdigit() and not 0 <= int(text) < n_steps:
            warnings.append(_issue(
                "time-out-of-range", f"time=\"{time_spec}\" is outside steps 0 to {n_steps - 1} of {path.name}; "
                "the nearest step is shown", spec.origin, spec.id))
        names = dataset.fields()
        known = {*names.point, *names.cell}
        for name in dict.fromkeys(n for n in (field_name, *extra) if n):
            if name not in known:
                problems.append(_issue(
                    "unknown-field", f"field '{name}' is not in {path.name} (available: "
                    f"{', '.join(sorted(known)) or 'none'})", spec.origin, spec.id))
    except (ReaderError, OSError) as exc:
        problems.append(_issue("unreadable-source", f"{path.name}: {exc}", spec.origin, spec.id))
    return problems


# ── render ────────────────────────────────────────────────────────────────────

_RENDER_FORMATS = {"html": "html", "pdf": "pdf", "preview": "preview", "paperview": "paperview"}


def render(args) -> dict:
    from .publish import PublishError, publish

    project, paper = _paper(args.paper)
    if args.ignore_ui_state:
        os.environ["FOURD_IGNORE_UI_STATE"] = "1"
    log: list[str] = []
    started = time.monotonic()

    def tail() -> list[str]:
        return log[-args.log_lines:] if args.log_lines else []

    try:
        result = publish(project, paper.name, _RENDER_FORMATS[args.to], args.csl, log, allow_remote=args.allow_remote)
    except PublishError as exc:
        raise CommandError(
            str(exc), paper=paper.name, format=args.to,
            exit_code=getattr(exc, "exit_code", None), log=tail(),
        ) from exc
    output = result.path
    if args.output:
        destination = Path(args.output).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(output, destination)
        output = destination
    return {
        "output": str(output),
        "format": args.to,
        "paper": paper.name,
        "project": str(project.root),
        "bytes": output.stat().st_size,
        "signed": result.signed,
        "seconds": round(time.monotonic() - started, 1),
        "warnings": [line for line in log if line.startswith("WARNING")],
        "log": tail(),
    }


# ── state ─────────────────────────────────────────────────────────────────────


def _state_project(args) -> Project:
    root = Path(args.project).expanduser().resolve()
    if not root.is_dir():
        raise CommandError(f"project directory not found: {root}")
    return Project(root)


def _require_fig_id(fig_id: str) -> str:
    if not is_valid_fig_id(fig_id):
        raise CommandError(f"invalid figure id {fig_id!r}: use letters, digits, '_' and '-'")
    return fig_id


def _figure_state(project: Project, fig_id: str) -> dict:
    from .figure_state import FigureState
    from .figures.utils import read_json

    state = FigureState(project)
    meta = read_json(project.figure_path(fig_id, ".meta.json"))
    return {
        "fig_id": fig_id,
        "camera": state.load_camera(fig_id),
        "locked": state.is_locked(fig_id),
        "selection": state.load_field(fig_id),
        "generated": sorted(
            path.name for path in project.figures_dir.glob(f"{fig_id}.*")
        ) if project.figures_dir.is_dir() else [],
        "shows": meta.get("shows"),
    }


def state(args) -> dict:
    from .figure_state import FigureState, InvalidState

    project = _state_project(args)
    store = FigureState(project)
    if args.action == "list":
        ids = set()
        if project.state_dir.is_dir():
            for path in project.state_dir.glob("*.json"):
                stem = path.stem
                for prefix, suffix in (("camera_", "_lock"), ("camera_", ""), ("field_", "")):
                    if stem.startswith(prefix) and stem.endswith(suffix) and len(stem) > len(prefix) + len(suffix):
                        ids.add(stem[len(prefix):len(stem) - len(suffix)])
                        break
        if project.figures_dir.is_dir():
            ids.update(path.name[: -len(".meta.json")] for path in project.figures_dir.glob("*.meta.json"))
        return {"project": str(project.root), "figures": [_figure_state(project, i) for i in sorted(ids) if is_valid_fig_id(i)]}

    fig_id = _require_fig_id(args.fig_id)
    try:
        if args.action == "set-camera":
            camera = _camera_argument(args.camera)
            if not isinstance(camera, dict):
                raise CommandError("set-camera needs a camera as JSON or @file, not a view preset")
            changed = store.save_camera(fig_id, camera)
            return {"project": str(project.root), "changed": bool(changed), **_figure_state(project, fig_id)}
        if args.action == "set-field":
            payload = {key: value for key, value in (("field", args.field), ("time", args.time)) if value is not None}
            if not payload:
                raise CommandError("set-field needs --field and/or --time")
            store.update_field(fig_id, payload)
            return {"project": str(project.root), "changed": True, **_figure_state(project, fig_id)}
        if args.action == "clear":
            removed = store.clear(fig_id)
            return {
                "project": str(project.root), "removed": [path.name for path in removed],
                **_figure_state(project, fig_id),
            }
    except InvalidState as exc:
        raise CommandError(str(exc)) from exc
    return {"project": str(project.root), **_figure_state(project, fig_id)}


# ── doctor ────────────────────────────────────────────────────────────────────

PINNED_QUARTO = "1.8.27"
MINIMUM_PYTHON = (3, 11)

_OFFSCREEN_PROBE = (
    "import pyvista as pv\n"
    "p = pv.Plotter(off_screen=True, window_size=(32, 32))\n"
    "p.add_mesh(pv.Sphere())\n"
    "assert p.screenshot(return_img=True).size\n"
    "p.close()\n"
)


def _check(name: str, status: str, detail: str, fix: str | None = None) -> dict:
    check = {"name": name, "status": status, "detail": detail}
    if status != "ok":
        check["fix"] = fix or ""
    return check


def _check_python() -> dict:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MINIMUM_PYTHON:
        return _check("python", "ok", f"{version} ({sys.executable})")
    return _check(
        "python", "error", f"{version}, but 4Dpapers needs {'.'.join(map(str, MINIMUM_PYTHON))} or newer",
        f"Create the virtual environment with Python {'.'.join(map(str, MINIMUM_PYTHON))} or newer and reinstall.")


def _check_quarto() -> dict:
    path = find_quarto()
    fix = f"Install Quarto {PINNED_QUARTO} from https://quarto.org/docs/download/ and put it on PATH."
    if path is None:
        return _check("quarto", "error", "not found on PATH (needed to render papers)", fix)
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30)
        version = out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else ""
    except (OSError, subprocess.SubprocessError):
        version = ""
    if not version:
        return _check("quarto", "error", f"{path} does not run", fix)
    if version != PINNED_QUARTO:
        return _check(
            "quarto", "warning", f"{version} at {path}; the version tested and pinned is {PINNED_QUARTO}",
            f"Install Quarto {PINNED_QUARTO} if a render misbehaves; other versions are untested.")
    return _check("quarto", "ok", f"{version} at {path}")


def _check_tool(name: str, role: str, status_if_missing: str, fix: str) -> dict:
    path = shutil.which(name)
    if path is not None:
        return _check(name, "ok", f"found at {path} ({role})")
    if status_if_missing == "ok":
        return _check(name, "ok", f"not found ({role})")
    return _check(name, status_if_missing, f"not found on PATH ({role})", fix)


def _check_module(name: str, fix: str) -> dict:
    import importlib
    from importlib import metadata

    try:
        importlib.import_module(name)
    except Exception as exc:  # a broken install can fail in any way
        return _check(name, "error", f"cannot import {name}: {type(exc).__name__}: {exc}", fix)
    try:
        version = metadata.version(name)
    except metadata.PackageNotFoundError:
        version = "unknown version"
    return _check(name, "ok", version)


def _check_offscreen(importable: bool) -> dict:
    fix = (
        "On a machine without a display install OSMesa/EGL libraries or run under xvfb-run; "
        "set PYVISTA_OFF_SCREEN=true."
    )
    if not importable:
        return _check("offscreen", "error", "not tried: pyvista or vtk cannot be imported", fix)
    # A broken GL stack can kill the interpreter, so the probe runs in a child.
    env = {**os.environ, "PYVISTA_OFF_SCREEN": "true"}
    try:
        out = subprocess.run(
            [sys.executable, "-c", _OFFSCREEN_PROBE], capture_output=True, text=True, timeout=120, env=env)
    except subprocess.TimeoutExpired:
        return _check("offscreen", "error", "off-screen rendering did not finish within 120 s", fix)
    if out.returncode != 0:
        lines = [line for line in out.stderr.strip().splitlines() if line.strip()]
        return _check("offscreen", "error", f"off-screen rendering failed: {lines[-1] if lines else out.returncode}", fix)
    return _check("offscreen", "ok", "a test scene rendered without a display")


def _check_wiring(directory: str) -> dict:
    root = Path(directory).expanduser().resolve()
    fix = f"Run `fourdpapers init {directory}`."
    if not root.is_dir():
        return _check("project", "error", f"{root} is not a directory", f"Create it with `fourdpapers init {directory}`.")
    problems = _check_project(Project(root))
    if problems:
        return _check("project", "error", "; ".join(problem["message"] for problem in problems), fix)
    return _check("project", "ok", f"{root} is wired to this installation's extension")


def doctor(args) -> dict:
    checks = [
        _check_python(),
        _check_quarto(),
        _check_tool("lualatex", "needed for PDF output only", "warning",
                    "Install a TeX distribution with LuaLaTeX (for example TeX Live or MacTeX) to render PDFs."),
        _check_tool("node", "needed to run the tests only", "ok", ""),
        _check_module("pyvista", "Reinstall with `pip install -e .` in the virtual environment."),
        _check_module("vtk", "Reinstall with `pip install -e .` in the virtual environment."),
    ]
    imported = all(check["status"] == "ok" for check in checks if check["name"] in ("pyvista", "vtk"))
    checks.append(_check_offscreen(imported))
    if args.project:
        checks.append(_check_wiring(args.project))
    failed = [check["name"] for check in checks if check["status"] == "error"]
    result = {"checks": checks, "summary": {
        status: sum(1 for check in checks if check["status"] == status) for status in ("ok", "warning", "error")}}
    if failed:
        raise CommandError(f"{len(failed)} check(s) failed: {', '.join(failed)}", **result)
    return result


# ── Text output ───────────────────────────────────────────────────────────────

def _issue_line(issue: dict) -> str:
    where = issue.get("file", "")
    if where and "line" in issue:
        where = f"{where}:{issue['line']}"
    return f"{where}: {issue['message']}" if where else issue["message"]


def _table(rows: list[list[str]]) -> list[str]:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return [("  ".join(cell.ljust(width) for cell, width in zip(row, widths))).rstrip() for row in rows]


def _number(value) -> str:
    return f"{value:.6g}" if isinstance(value, (int, float)) else str(value)


def _text_inspect(r: dict) -> list[str]:
    n, shown = r["n_steps"], r["time_steps"]
    times = f"{_number(shown[0])} to {_number(shown[-1])}" if n > 1 else _number(shown[0]) if shown else "-"
    mesh = r["mesh"]
    lines = [
        f"{r['path']} ({r['format']})",
        f"{n} step{'s' if n != 1 else ''}, times {times}; described at step {r['step']}",
        f"mesh: {mesh['type']}, {mesh['n_points']} points, {mesh['n_cells']} cells",
        "bounds: " + ", ".join(_number(v) for v in mesh["bounds"]),
    ]
    if r["fields"]:
        covers = f" (ranges over {r['ranges_cover']})" if r.get("ranges_cover") else ""
        rows = [["FIELD", "ASSOCIATION", "COMPONENTS", "RANGE"]]
        for name, info in r["fields"].items():
            low_high = info.get("range")
            rows.append([
                name, info["association"], "-" if info["components"] is None else str(info["components"]),
                f"{_number(low_high[0])} to {_number(low_high[1])}" if low_high else "-"])
        lines += ["", f"fields{covers}:", *_table(rows)]
    else:
        lines += ["", "no fields"]
    return lines


def _text_snapshot(r: dict) -> list[str]:
    what = f"field {r['field']}" if r["field"] else "geometry only"
    lines = [f"wrote {r['output']} ({what}, step {r['step']} of {r['n_steps']})"]
    if r.get("range"):
        lines.append(f"colour range: {_number(r['range'][0])} to {_number(r['range'][1])}")
    if r.get("html"):
        lines.append(f"interactive figure: {r['html']}")
    lines.append("camera: " + json.dumps(r["camera"]))
    return lines


def _text_init(r: dict) -> list[str]:
    lines = [f"workspace ready: {r['project']}"]
    for key in ("created", "linked", "kept"):
        if r.get(key):
            lines.append(f"{key}: {', '.join(r[key])}")
    return lines


def _text_validate(r: dict) -> list[str]:
    lines = [f"{_issue_line(issue)} [{issue['code']}]" for issue in r["errors"]]
    lines += [f"{_issue_line(issue)} [warning: {issue['code']}]" for issue in r["warnings"]]
    count = len(r["figures"])
    if not r["errors"]:
        lines.append(f"{r['paper']}: no problems found, {count} figure{'s' if count != 1 else ''}"
                     f"{'' if r['data_checked'] else ' (data not opened)'}")
    return lines


def _text_render(r: dict) -> list[str]:
    lines = [f"wrote {r['output']} ({r['format']}, {r['bytes']:,} bytes, {r['seconds']} s)"]
    lines += r["warnings"]
    return lines


def _text_state_one(r: dict) -> list[str]:
    camera = "saved" if r.get("camera") else "none"
    selection = json.dumps(r["selection"]) if r.get("selection") else "none"
    lines = [f"{r['fig_id']}: camera {camera}{' (locked)' if r.get('locked') else ''}, selection {selection}"]
    shows = r.get("shows")
    if shows:
        lines.append("  shows: " + ", ".join(f"{k} {_number(v) if not isinstance(v, (dict, list)) else json.dumps(v)}"
                                              for k, v in shows.items() if v is not None))
    return lines


def _text_state(r: dict) -> list[str]:
    if "figures" in r:
        lines = [f"{len(r['figures'])} figure(s) in {r['project']}"]
        for figure in r["figures"]:
            lines += _text_state_one(figure)
        return lines
    lines = _text_state_one(r)
    if r.get("removed"):
        lines.append("removed: " + ", ".join(r["removed"]))
    return lines


def _text_doctor(r: dict) -> list[str]:
    lines = []
    for check in r["checks"]:
        lines.append(f"{check['status']:<7} {check['name']}: {check['detail']}")
        if check.get("fix"):
            lines.append(f"        fix: {check['fix']}")
    return lines


_TEXT = {
    "inspect": _text_inspect, "snapshot": _text_snapshot, "init": _text_init, "validate": _text_validate,
    "render": _text_render, "state": _text_state, "doctor": _text_doctor,
}


def format_text(command: str, payload: dict) -> tuple[str, str]:
    """(stdout, stderr) for a result: what a person reads, with the same exit status."""
    ok = payload["ok"]
    body = {key: value for key, value in payload.items() if key not in ("ok", "error")}
    try:
        lines = _TEXT[command](body)
    except (KeyError, IndexError, TypeError):
        lines = [] if not ok else [f"{key}: {value}" for key, value in body.items()]
    out = "\n".join(lines) + "\n" if lines else ""
    err = "" if ok else f"error: {payload['error']}\n"
    return out, err


# ── Command line ──────────────────────────────────────────────────────────────


def _examples_of(*commands: str) -> str:
    return "Examples:\n" + "\n".join(f"  {command}" for command in commands)


_EXAMPLES = {
    "inspect": _examples_of(
        "fourdpapers inspect examples/niederer/data/niederer/niederer.vtk.series --all-steps",
        "fourdpapers inspect case.foam --step first --format text"),
    "snapshot": _examples_of(
        "fourdpapers snapshot examples/niederer/data/niederer/niederer.vtk.series --field Vm --time last -o /tmp/vm.png",
        "fourdpapers snapshot data.vtu --camera xy -o top.png"),
    "init": _examples_of("fourdpapers init my-paper", "fourdpapers init existing-project --no-starter"),
    "validate": _examples_of("fourdpapers validate my-paper/main.qmd", "fourdpapers validate my-paper --format text"),
    "render": _examples_of(
        "fourdpapers render my-paper/main.qmd --to html", "fourdpapers render my-paper/main.qmd --to pdf -o paper.pdf"),
    "state": _examples_of(
        "fourdpapers state show niederer-slab --project my-paper",
        "fourdpapers state set-camera niederer-slab --project my-paper --camera @camera.json"),
    "doctor": _examples_of("fourdpapers doctor --format text", "fourdpapers doctor --project my-paper"),
    "serve": _examples_of("fourdpapers serve --workspace my-paper --port 5006"),
}


def build_parser() -> argparse.ArgumentParser:
    # Every command accepts --format too, so `fourdpapers doctor --format text` works
    # as well as `fourdpapers --format text doctor`. SUPPRESS keeps a value given
    # before the command from being overwritten by the subparser's default.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--format", choices=("json", "text"), default=argparse.SUPPRESS,
                        help="json (default): one JSON object; text: a short summary for people")
    parser = argparse.ArgumentParser(
        prog="fourdpapers",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Scientific papers with live 3D/4D figures: inspect data, take snapshots, "
                    "validate and render papers. Every command prints one JSON object on stdout "
                    "unless --format text is given.",
        epilog=_examples_of("fourdpapers doctor --format text", "fourdpapers init my-paper"),
    )
    parser.add_argument("--format", choices=("json", "text"), default="json",
                        help="json (default): one JSON object on stdout; text: a short summary for people")
    parser.add_argument("--version", action="version", version=f"fourdpapers {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def _kw(name: str) -> dict:
        return {"parents": [shared], "formatter_class": argparse.RawDescriptionHelpFormatter,
                "epilog": _EXAMPLES[name]}

    p = commands.add_parser("inspect", **_kw("inspect"), help="what a dataset contains: steps, times, fields and their ranges")
    p.add_argument("data", help="a data file, case marker (.foam), index (.series, .pvd) or directory of meshes")
    p.add_argument("--step", default="last", help="step whose mesh and fields are described: first, mid, last or an index (default: last)")
    p.add_argument("--all-steps", action="store_true", help="list fields found at any step and take ranges over every step (reads all of them)")
    p.add_argument("--no-ranges", action="store_true", help="skip the value ranges")
    p.set_defaults(run=inspect)

    p = commands.add_parser("snapshot", **_kw("snapshot"), help="render one PNG of a dataset, no paper needed")
    p.add_argument("data")
    p.add_argument("-o", "--output", required=True, help="PNG file to write")
    p.add_argument("--field", help="field to colour by (default: geometry only)")
    p.add_argument("--time", default="last", help="first, mid, last or a step index (default: last)")
    p.add_argument("--camera", help="view preset (iso, xy, xz, yz, -xy, -xz, -yz), camera JSON, or @file.json (default: iso)")
    p.add_argument("--decimate", default="auto", help="auto, none, or the fraction of faces to remove")
    p.add_argument("--cmap", default="coolwarm", help="matplotlib colour map (default: coolwarm)")
    p.add_argument("--background", default="white")
    p.add_argument("--html", help="also write the interactive figure to this HTML file")
    p.set_defaults(run=snapshot)

    p = commands.add_parser("init", **_kw("init"), help="make a directory a paper workspace (safe to repeat)")
    p.add_argument("directory")
    p.add_argument("--no-starter", action="store_true", help="do not add a starter paper to an empty directory")
    p.set_defaults(run=init)

    p = commands.add_parser("validate", **_kw("validate"), help="check a paper's figures against its data without rendering")
    p.add_argument("paper", help="a root-level .qmd, or a project directory (its main paper)")
    p.add_argument("--no-data", action="store_true", help="check shortcodes and paths only; do not open the data")
    p.set_defaults(run=validate)

    p = commands.add_parser("render", **_kw("render"), help="build a paper to a file under _output/")
    p.add_argument("paper", help="a root-level .qmd, or a project directory (its main paper)")
    p.add_argument("--to", choices=sorted(_RENDER_FORMATS), default="html",
                   help="html: one self-contained interactive file; pdf: LaTeX PDF with static figures; "
                        "preview, paperview: what the dashboard shows (default: html)")
    p.add_argument("-o", "--output", help="copy the result to this path")
    p.add_argument("--csl", help="citation style: author-date (default) or numeric")
    p.add_argument("--ignore-ui-state", action="store_true",
                   help="render the field and time written in the paper, not selections saved from the browser")
    p.add_argument("--allow-remote", action="store_true", help="allow remote images in a PDF")
    p.add_argument("--log-lines", type=int, default=20, help="lines of build log in the result (default: 20)")
    p.set_defaults(run=render)

    p = commands.add_parser("state", **_kw("state"), help="saved cameras and field/time selections of a project's figures")
    actions = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    for name, text in (("show", "one figure's saved state and what its last build shows"),
                       ("list", "every figure with saved state or generated output"),
                       ("set-camera", "save the camera a figure is rendered with"),
                       ("set-field", "save the field and/or time a figure opens on"),
                       ("clear", "delete a figure's saved state")):
        action = actions.add_parser(name, help=text)
        if name != "list":
            action.add_argument("fig_id")
        action.add_argument("--project", default=".", help="project directory (default: current directory)")
        if name == "set-camera":
            action.add_argument("--camera", required=True, help="camera JSON or @file.json")
        if name == "set-field":
            action.add_argument("--field")
            action.add_argument("--time")
    p.set_defaults(run=state)

    p = commands.add_parser("doctor", **_kw("doctor"), help="check that everything 4Dpapers needs is installed and works")
    p.add_argument("--project", metavar="DIR", help="also check that this directory is wired to this installation")
    p.set_defaults(run=doctor)

    commands.add_parser(
        "serve", help="start the browser dashboard: fourdpapers serve --workspace DIR [--port N]", add_help=False,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["serve"]:
        if argv[1:2] in (["-h"], ["--help"]):
            print(f"usage: fourdpapers serve [options]\n\n{_EXAMPLES['serve']}\n\nThe server's options:\n")
            sys.stdout.flush()
        # The server has its own options; they are passed through untouched.
        from dashboard.server import main as serve

        return serve(argv[1:])
    args = build_parser().parse_args(argv)

    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    # stdout carries the result and nothing else; the libraries print progress.
    stdout = sys.stdout
    try:
        with contextlib.redirect_stdout(sys.stderr):
            payload = {"ok": True, **args.run(args)}
        code = 0
    except CommandError as exc:
        payload = {"ok": False, "error": str(exc), **exc.details}
        code = 1
    if args.format == "text":
        out, err = format_text(args.command, payload)
        stdout.write(out)
        sys.stderr.write(err)
        return code
    json.dump(payload, stdout, indent=2, default=str)
    stdout.write("\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
