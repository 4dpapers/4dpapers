#!/usr/bin/env python3
"""Quarto pre-render hook: generate the assets of every 4d-* figure.

For each figure shortcode in the documents being rendered this writes the
interactive HTML and the static PNG into `state/figures/`, where the Lua
filter picks them up. A figure whose inputs are unchanged is skipped. A
figure that cannot be generated fails the render.
"""
from __future__ import annotations

import os
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

_here = Path(__file__).resolve()

try:
    import fourdpaper.lib
except ModuleNotFoundError as _exc:
    if _exc.name == "fourdpaper" or (_exc.name or "").startswith("fourdpaper."):
        sys.exit(
            "4dpaper.py: cannot import the 'fourdpaper' package "
            f"({_exc}).\n\n"
            "This pre-render hook requires the project to be installed as a\n"
            "package. From the project root, with the project's virtualenv\n"
            "active, run:\n\n"
            "    pip install -e .\n"
        )
    raise

# The imported package must be the source tree this hook lives in, or figures
# would silently be built from a different copy of the code.
_expected_lib = (_here.parent / "lib").resolve()
_imported_lib = Path(fourdpaper.lib.__file__).resolve().parent
if _imported_lib != _expected_lib:
    print(
        f"ERROR: the fourdpaper package resolves to {_imported_lib}, but this "
        f"hook lives in {_here.parent}. Figures would be built from a different "
        f"copy of the code. Reinstall from this project: pip install -e .",
        file=sys.stderr,
    )
    sys.exit(1)

from fourdpapers.figure_state import FigureState  # noqa: E402
from fourdpapers.project import Project, current_project  # noqa: E402

from fourdpaper.lib.graph import generate_graph_figure  # noqa: E402
from fourdpaper.lib.parser import (  # noqa: E402
    Document, GraphPanelSpec, GraphSpec, ImageSpec, MultiImageSpec, PanelSpec,
    TimeseriesSpec, VideoSpec, parse_document,
)
from fourdpaper.lib.render import (  # noqa: E402
    PanelCell, generate_html_figure, generate_multi_image_html, generate_multi_image_png,
    generate_panel, generate_png_figure, generate_video_figure,
)
from fourdpaper.lib.state import load_styles, resolve_style, select_field_and_time  # noqa: E402
from fourdpaper.lib.timeseries import expand_timeseries_steps, planned_frame_count  # noqa: E402
from fourdpaper.lib.utils import (  # noqa: E402
    code_fingerprint, fingerprint, outputs_fresh, read_json, resolve_src_path, source_signature, write_meta,
)
from fourdpaper.lib.view import close_sessions, open_session, resolve_multi_view, resolve_view  # noqa: E402


def _log(message: str) -> None:
    print(message, file=sys.stderr)


# ── Which documents, which figures ────────────────────────────────────────────


def root_documents(project: Project) -> list[Path]:
    """The .qmd files this render starts from.

    Quarto passes the inputs of the render in QUARTO_PROJECT_INPUT_FILES.
    QUARTO_DOCUMENT_PATH names a single document when the hook is run by
    hand. Without either, every top-level document is a root.
    """
    listed = [line.strip() for line in os.environ.get("QUARTO_PROJECT_INPUT_FILES", "").splitlines()]
    single = os.environ.get("QUARTO_DOCUMENT_PATH", "").strip()
    if any(listed):
        names = [name for name in listed if name]
    elif single:
        names = [single]
    else:
        return sorted(p for p in project.root.glob("*.qmd") if not p.name.startswith("_"))
    return [project.resolve(name) for name in names if name.endswith(".qmd")]


def read_documents(project: Project, roots: list[Path]) -> list[tuple[Path, Document]]:
    """Parse the root documents and everything they `{{< include >}}`, each file once."""
    seen: set[Path] = set()
    parsed: list[tuple[Path, Document]] = []

    def visit(path: Path) -> None:
        path = path.resolve()
        if path in seen or not path.is_file():
            return
        seen.add(path)
        try:
            label = str(path.relative_to(project.root.resolve()))
        except ValueError:
            label = str(path)
        doc = parse_document(path.read_text(encoding="utf-8"), label)
        parsed.append((path, doc))
        for target in doc.includes:
            # Quarto resolves a leading slash against the project root.
            visit(project.root / target.lstrip("/") if target.startswith("/") else path.parent / target)

    for root in roots:
        visit(root)
    return parsed


def unique_figures(documents: list[tuple[Path, Document]]) -> list:
    """Every figure spec once. A graph panel contributes its cells as graphs."""
    specs = []
    for _, doc in documents:
        for spec in doc.figures():
            specs.extend(spec.subfigures if isinstance(spec, GraphPanelSpec) else [spec])

    first_by_id: dict[str, object] = {}
    unique = []
    for spec in specs:
        ids = [spec.id] + [sub.id for sub in getattr(spec, "subfigures", ())]
        clash = next((i for i in ids if i in first_by_id), None)
        if clash is None:
            for i in ids:
                first_by_id[i] = spec
            unique.append(spec)
            continue
        first = first_by_id[clash]
        if replace(first, origin="") != replace(spec, origin=""):
            _log(
                f"WARNING: {spec.origin}: figure id '{clash}' is already used at {first.origin} "
                "with different attributes — this one is skipped; both places will show the first figure."
            )
    return unique


# ── Generating one figure ─────────────────────────────────────────────────────


@dataclass
class Build:
    project: Project
    styles: dict
    code: str

    @property
    def figures_dir(self) -> Path:
        return self.project.figures_dir

    def path(self, fig_id: str, suffix: str) -> Path:
        return self.project.figure_path(fig_id, suffix)

    def source(self, src: str) -> Path:
        return resolve_src_path(src, self.project)

    def run(
        self, fig_id: str, outputs: list[Path], inputs: dict, sources: list[Path], camera_ids: list[str], generate,
    ) -> None:
        """Generate a figure unless its outputs were built from these very inputs.

        The fingerprint covers `inputs`, the generator code, every file behind
        each of `sources` (name, size, modification time) and the saved
        cameras of `camera_ids`.
        """
        meta_path = self.path(fig_id, ".meta.json")
        missing = [src for src in dict.fromkeys(sources) if not src.exists()]
        if missing:
            # A paper is often checked out without its data. The figures it
            # already has are still the figures of that data.
            if meta_path.is_file() and outputs and all(path.is_file() for path in outputs):
                _log(
                    f"WARNING: figure '{fig_id}': source not found: {missing[0]} — keeping the "
                    "figure generated earlier."
                )
                return
            raise FileNotFoundError(f"source not found: {missing[0]}")

        state = FigureState(self.project)
        digest = fingerprint({
            "code": self.code,
            **inputs,
            "sources": [source_signature(src) for src in sources],
            "cameras": [state.load_camera(camera_id) for camera_id in camera_ids],
        })
        if outputs_fresh(outputs, meta_path, digest):
            _log(f"{fig_id}: up to date — skipping.")
            return
        _log(f"{fig_id}: generating …")
        self.figures_dir.mkdir(parents=True, exist_ok=True)
        # Until this build finishes, nothing on disk may pass for its result.
        meta_path.unlink(missing_ok=True)
        write_meta(meta_path, digest, generate())


def _image(spec: ImageSpec, build: Build) -> None:
    src = build.source(spec.src)
    field, time = select_field_and_time(spec.id, spec.field, spec.time, origin=spec.origin, project=build.project)
    style = resolve_style(build.styles, spec.style, field)
    out_html, out_png = build.path(spec.id, ".html"), build.path(spec.id, ".png")

    def generate() -> dict:
        view = resolve_view(
            src, field=field, fields=spec.fields, time_spec=time,
            stride=spec.stride, decimate=spec.decimate, label=spec.id, fallback_field=spec.field,
        )
        generate_html_figure(view, out_html, fig_id=spec.id, **style)
        generate_png_figure(view, out_png, fig_id=spec.id, **style)
        return view.describe()

    build.run(
        spec.id, [out_html, out_png],
        {"spec": asdict(replace(spec, origin="")), "src": str(src), "field": field, "time": time, "style": style},
        [src], [spec.id], generate,
    )


def _video(spec: VideoSpec, build: Build) -> None:
    src = build.source(spec.src)
    outputs = {
        "mp4_path": build.path(f"{spec.id}-video", ".mp4"),
        "frame_path": build.path(f"{spec.id}-frame", ".png"),
        "video_html_path": build.path(f"{spec.id}-video", ".html"),
        "preview_html_path": build.path(f"{spec.id}-preview", ".html"),
    }

    def generate() -> dict:
        view = resolve_view(
            src, field=spec.field, time_spec=spec.time, stride=spec.stride,
            decimate="none", label=spec.id, frame_budget=False,
        )
        generate_video_figure(view, fig_id=spec.id, fps=spec.fps, **outputs)
        return view.describe()

    build.run(
        spec.id, list(outputs.values()),
        {"spec": asdict(replace(spec, origin="")), "src": str(src)},
        [src], [spec.id], generate,
    )


def _panel(spec: PanelSpec, build: Build) -> None:
    cells = []
    for sub in spec.subfigures:
        field, time = select_field_and_time(sub.id, sub.field, sub.time, origin=spec.origin, project=build.project)
        cells.append(PanelCell(
            id=sub.id, src=build.source(sub.src), field=field, fields=sub.fields, time=time,
            stride=sub.stride, decimate=sub.decimate, style=resolve_style(build.styles, sub.style, field),
            fallback_field=sub.field,
        ))
    outputs = [build.path(spec.id, ".manifest.json"), build.path(spec.id, ".png")]
    for cell in cells:
        outputs += [build.path(cell.id, ".html"), build.path(cell.id, ".png")]
    camera_ids = [spec.id] if spec.camera_mode == "sync" else [cell.id for cell in cells]
    build.run(
        spec.id, outputs,
        {"kind": spec.kind, "layout": spec.layout, "height": spec.height,
         "camera_mode": spec.camera_mode, "cells": [asdict(cell) for cell in cells]},
        [cell.src for cell in cells], camera_ids,
        lambda: generate_panel(
            spec.id, cells, build.figures_dir,
            layout=spec.layout, height=spec.height, camera_mode=spec.camera_mode,
        ),
    )


def _timeseries(spec: TimeseriesSpec, build: Build) -> None:
    src = build.source(spec.src)
    # A frame shows the step the shortcode assigns it, whatever was last
    # scrubbed to in the browser; only a saved field choice carries over.
    fields = [
        select_field_and_time(
            f"{spec.id}-{i}", spec.field, "", origin=spec.origin,
            use_saved_time=False, project=build.project,
        )[0]
        for i in range(planned_frame_count(spec.steps, spec.times))
    ]
    styles = [resolve_style(build.styles, spec.style, field) for field in fields]

    def generate() -> dict:
        steps = expand_timeseries_steps(spec.id, spec.steps, spec.times, open_session(src).n_steps)
        cells = [
            PanelCell(
                id=f"{spec.id}-{i}", src=src, field=fields[i], fields=(), time=str(step),
                stride=1, decimate=spec.decimate, style=styles[i], fallback_field=spec.field,
            )
            for i, step in enumerate(steps)
        ]
        return generate_panel(
            spec.id, cells, build.figures_dir, layout=f"{len(cells)}x1", height=spec.height,
            camera_mode="sync", timeseries=True,
        )

    # The frame count depends on the data, so the frames to check for are the
    # ones the last build recorded.
    manifest_path = build.path(spec.id, ".manifest.json")
    outputs = [manifest_path, build.path(spec.id, ".png")]
    for frame_id in read_json(manifest_path).get("subfigures", []):
        outputs += [build.figures_dir / f"{frame_id}.html", build.figures_dir / f"{frame_id}.png"]
    build.run(
        spec.id, outputs,
        {"spec": asdict(replace(spec, origin="")), "src": str(src), "fields": fields, "styles": styles},
        [src], [spec.id], generate,
    )


def _graph(spec: GraphSpec, build: Build) -> None:
    src = build.source(spec.src)
    out_html, out_png = build.path(spec.id, ".html"), build.path(spec.id, ".png")
    build.run(
        spec.id, [out_html, out_png],
        {"kind": spec.kind, "src": str(src)},
        [src], [spec.id],
        lambda: generate_graph_figure(spec.id, src, out_html, out_png),
    )


def _multi_image(spec: MultiImageSpec, build: Build) -> None:
    sources = [{**asdict(source), "src": build.source(source.src)} for source in spec.sources]
    _, time = select_field_and_time(
        spec.id, "", spec.time, origin=spec.origin, use_saved_field=False, project=build.project,
    )
    style = resolve_style(build.styles, spec.style, sources[0]["field"])
    colors = {"background": style["background"], "axis_color": style["axis_color"]}
    out_html, out_png = build.path(spec.id, ".html"), build.path(spec.id, ".png")

    def generate() -> dict:
        multi = resolve_multi_view(sources, time_spec=time, stride=spec.stride, label=spec.id)
        generate_multi_image_html(multi, sources, out_html, fig_id=spec.id, **colors)
        generate_multi_image_png(multi, sources, out_png, fig_id=spec.id, **colors)
        return multi.describe()

    build.run(
        spec.id, [out_html, out_png],
        {"kind": spec.kind, "sources": sources, "time": time, "stride": spec.stride, "colors": colors},
        [source["src"] for source in sources], [spec.id], generate,
    )


_GENERATORS = {
    ImageSpec: _image,
    VideoSpec: _video,
    PanelSpec: _panel,
    TimeseriesSpec: _timeseries,
    GraphSpec: _graph,
    MultiImageSpec: _multi_image,
}


def _describe(spec) -> str:
    srcs = [spec.src] if hasattr(spec, "src") else [sub.src for sub in getattr(spec, "subfigures", ())]
    srcs = srcs or [source.src for source in getattr(spec, "sources", ())]
    return f"figure '{spec.id}' ({spec.kind} at {spec.origin}, src={', '.join(dict.fromkeys(srcs))})"


def main() -> None:
    if os.environ.get("QUARTO_NO_EXECUTE"):
        _log("--no-execute mode: skipping figure generation.")
        return

    project = current_project()
    roots = root_documents(project)
    documents = read_documents(project, roots)
    if not documents:
        _log(f"No .qmd files found in {project.root} — nothing to generate.")
        return
    _log(f"Scanning {len(documents)} .qmd file(s) in {project.root}")

    for _, doc in documents:
        for warning in doc.warnings:
            _log(f"WARNING: {warning}")
    figures = unique_figures(documents)
    if not figures:
        _log("No 4d-* figure shortcodes found.")
        return

    build = Build(project=project, styles=load_styles(project.styles_path), code=code_fingerprint())
    failures = []
    try:
        for spec in figures:
            try:
                _GENERATORS[type(spec)](spec, build)
            # A reader that calls sys.exit() must not end the render without a message.
            except (Exception, SystemExit) as exc:
                failures.append(f"{_describe(spec)} could not be generated: {type(exc).__name__}: {exc}")
                _log(f"ERROR: {failures[-1]}")
    finally:
        # Release the loaded datasets now: left to interpreter shutdown, their
        # destructors fill the render log with tracebacks.
        close_sessions()

    if failures:
        _log(f"\n{len(failures)} of {len(figures)} figure(s) failed:")
        for failure in failures:
            _log(f"  - {failure}")
        sys.exit(1)


if __name__ == "__main__":
    main()
