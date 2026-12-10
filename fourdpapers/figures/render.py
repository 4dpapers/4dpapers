"""Figure generators: interactive vtk.js HTML, static PNG/PDF, panels and video.

Every generator renders a view resolved by `lib.view`; none of them decides
on its own which timestep or colour range to show.
"""
from __future__ import annotations

import base64
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .frontend import controls_strip_snippet, multi_actor_extension_snippet, video_html_document
from .mesh import add_surface
from .state import apply_camera, camera_of, load_camera
from .utils import sign_output_html
from .view import FigureView, MultiView, resolve_view

WINDOW_SIZE = (900, 600)

_OVERLAY_CMAPS = ["coolwarm", "plasma", "viridis", "RdBu"]
_OVERLAY_COLORBAR_POSITIONS = [
    {"position_x": 0.85, "position_y": 0.05, "width": 0.10, "height": 0.22},
    {"position_x": 0.85, "position_y": 0.29, "width": 0.10, "height": 0.22},
    {"position_x": 0.85, "position_y": 0.53, "width": 0.10, "height": 0.22},
    {"position_x": 0.85, "position_y": 0.77, "width": 0.10, "height": 0.22},
]

_VIDEO_BACKGROUND = "#1a1a2e"
_VIDEO_CMAP = "coolwarm"


def _log(message: str) -> None:
    print(message, file=sys.stderr)


def _b64(values) -> str:
    return base64.b64encode(values.astype("<f4", copy=False).tobytes()).decode("ascii")


def _new_plotter(background: str):
    import pyvista as pv

    pl = pv.Plotter(off_screen=True, window_size=WINDOW_SIZE)
    pl.background_color = background if background != "transparent" else "white"
    return pl


def _add_view(
    pl,
    view: FigureView,
    *,
    step: int | None = None,
    cmap: str,
    axis_color: str,
    show_colorbar: bool,
    scalar_bar_args: dict | None = None,
    line_width: float = 2.0,
    opacity: float = 1.0,
):
    values = view.values(step=step)
    bar_args = {"title": view.field, "color": axis_color, **(scalar_bar_args or {})}
    return add_surface(
        pl, view.reference,
        field=view.field, values=values, clim=view.clim(), cmap=cmap,
        show_colorbar=show_colorbar and values is not None, scalar_bar_args=bar_args,
        line_width=line_width, opacity=opacity,
    )


def _export_html(pl) -> str:
    """The plotter's scene as a standalone vtk.js page, sized for inline embedding."""
    html = pl.export_html(None).read()
    # The viewer bundle sizes its canvas to the viewport. Only the bundle is
    # patched: the scene payload that follows is base64 and must stay intact.
    payload_at = html.rfind("<script>")
    if payload_at < 0:
        payload_at = len(html)
    return html[:payload_at].replace("100vw", "900px").replace("100vh", "600px") + html[payload_at:]


def _write_figure_html(html: str, injected: str, output_path: Path) -> None:
    body_end = html.rfind("</body>")
    if body_end < 0:
        raise RuntimeError("the exported scene has no </body>; cannot add the figure controls")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html[:body_end] + injected + "\n" + html[body_end:], encoding="utf-8")
    sign_output_html(output_path)


def _timeline_payload(view: FigureView) -> tuple[list[str], dict[str, list[str]], list[str]]:
    """Time labels; per field, one base64 frame for every timeline step; and,
    when the mesh moves, its point positions at every step."""
    if not view.has_timeline:
        return [], {}, []
    labels = [view.session.time_label(step) for step in view.steps]
    frames: dict[str, list[str]] = {name: [] for name in view.fields if name in view.ranges}
    for step in view.steps:
        for name, encoded in frames.items():
            values = view.values(name, step)
            encoded.append("" if values is None else _b64(values))
    positions: list[str] = []
    if view.moving:
        for step in view.steps:
            at_step = view.positions(step)
            positions.append("" if at_step is None else _b64(np.asarray(at_step).reshape(-1)))
        if not any(positions):
            positions = []
        elif not all(positions):
            _log(f"WARNING: the mesh of {view.session.src.name} changes its number of points between steps; "
                 "the live figure moves only through the steps that keep it.")
    return labels, frames, positions


def _controls(view: FigureView, fig_id: str, *, show_lock_btn: bool, show_orientation: bool) -> str:
    switchable = [name for name in view.fields if name in view.ranges]
    field_data = {}
    for name in switchable:
        values = view.values(name)
        if values is not None:
            field_data[name] = _b64(values)
    ranges = {name: list(view.ranges[name]) for name in switchable}
    labels, frames, positions = _timeline_payload(view)
    if frames:
        moving = " and the moving mesh" if positions else ""
        _log(f"{fig_id}: embedded {len(view.steps)} timesteps × {len(frames)} field(s){moving}.")
    return controls_strip_snippet(
        fig_id,
        show_lock_btn=show_lock_btn,
        show_orientation=show_orientation,
        fields=switchable,
        active_field=view.field,
        field_data_b64=field_data,
        field_ranges=ranges,
        time_indices=view.steps if frames else (),
        time_labels=labels,
        time_data_b64=frames,
        time_ranges=ranges if frames else {},
        time_idx=view.frame,
        time_points_b64=positions if frames else [],
        design_aspect=WINDOW_SIZE[0] / WINDOW_SIZE[1],
    )


def generate_html_figure(
    view: FigureView,
    output_path: Path,
    *,
    fig_id: str,
    camera_fig_id: str | None = None,
    camera: dict | str | None = None,
    camera_only: bool = False,
    background: str = "white",
    axis_color: str = "black",
    cmap: str = "coolwarm",
    show_colorbar: bool = True,
    show_lock_btn: bool = True,
    show_orientation: bool = True,
) -> None:
    """Write a self-contained interactive figure.

    `camera_only` leaves out the field switcher and timeline (the camera
    setup preview of a video).
    """
    pl = _new_plotter(background)
    try:
        _add_view(pl, view, cmap=cmap, axis_color=axis_color, show_colorbar=show_colorbar)
        apply_camera(pl, camera if camera is not None else load_camera(camera_fig_id or fig_id))
        html = _export_html(pl)
    finally:
        pl.close()

    if camera_only:
        injected = controls_strip_snippet(
            fig_id, show_lock_btn=show_lock_btn, show_orientation=show_orientation,
            design_aspect=WINDOW_SIZE[0] / WINDOW_SIZE[1],
        )
    else:
        injected = _controls(view, fig_id, show_lock_btn=show_lock_btn, show_orientation=show_orientation)
    _write_figure_html(html, injected, output_path)
    _log(f"Generated: {output_path}")


def _save_static(pl, output_path: Path, *, vector_twin: bool = True) -> None:
    pl.add_axes(interactive=False, line_width=3)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if vector_twin:
        # The vector twin is what the LaTeX output includes when it exists.
        pl.save_graphic(str(output_path.with_suffix(".pdf")))
    pl.screenshot(str(output_path))


def generate_png_figure(
    view: FigureView,
    output_path: Path,
    *,
    fig_id: str,
    camera_fig_id: str | None = None,
    camera: dict | str | None = None,
    vector_twin: bool = True,
    background: str = "white",
    axis_color: str = "black",
    cmap: str = "coolwarm",
    show_colorbar: bool = True,
) -> dict:
    """Write the static twin of a figure: `<name>.png` and a vector `<name>.pdf`.

    `camera` (a camera dict or a view preset) is used instead of the camera
    saved for the figure. Returns the camera the image was taken with.
    """
    pl = _new_plotter(background)
    try:
        _add_view(pl, view, cmap=cmap, axis_color=axis_color, show_colorbar=show_colorbar)
        apply_camera(pl, camera if camera is not None else load_camera(camera_fig_id or fig_id))
        used = camera_of(pl)
        _save_static(pl, output_path, vector_twin=vector_twin)
    finally:
        pl.close()
    _log(f"Generated (PNG): {output_path}")
    return used


# ── Multi-source scenes ───────────────────────────────────────────────────────


def _add_multi_view(pl, multi: MultiView, sources: list[dict], *, axis_color: str, show_colorbar: bool) -> None:
    views = [multi.primary, *multi.overlays]
    for index, (view, source) in enumerate(zip(views, sources)):
        if view is None:
            continue
        bar_position = {} if index == 0 else _OVERLAY_COLORBAR_POSITIONS[(index - 1) % len(_OVERLAY_COLORBAR_POSITIONS)]
        _add_view(
            pl, view,
            cmap=source.get("cmap") or _OVERLAY_CMAPS[index % len(_OVERLAY_CMAPS)],
            axis_color=axis_color,
            show_colorbar=show_colorbar and bool(source.get("colorbar", index == 0)),
            scalar_bar_args=bar_position,
            line_width=float(source.get("line_width", 2.0)),
            opacity=float(source.get("opacity", 1.0)),
        )


def generate_multi_image_html(
    multi: MultiView,
    sources: list[dict],
    output_path: Path,
    *,
    fig_id: str,
    background: str = "white",
    axis_color: str = "black",
    show_colorbar: bool = True,
    show_lock_btn: bool = True,
    show_orientation: bool = True,
) -> None:
    """Write an interactive figure with several sources in one scene.

    `sources[i]` styles source i (cmap, colorbar, line_width, opacity). The
    first source drives the timeline; the others show their nearest step.
    """
    pl = _new_plotter(background)
    try:
        _add_multi_view(pl, multi, sources, axis_color=axis_color, show_colorbar=show_colorbar)
        apply_camera(pl, load_camera(fig_id))
        html = _export_html(pl)
    finally:
        pl.close()

    injected = _controls(multi.primary, fig_id, show_lock_btn=show_lock_btn, show_orientation=show_orientation)
    if multi.primary.has_timeline:
        # Only overlays that made it into the scene have an actor to recolour.
        present = [(view, steps) for view, steps in zip(multi.overlays, multi.overlay_steps) if view is not None]
        overlay_frames = []
        for view, steps in present:
            frames = []
            for step in steps:
                values = view.values(step=step) if view.field else None
                frames.append("" if values is None else _b64(values))
            overlay_frames.append(frames)
        # Ahead of the controls: their first frame must already find the overlay hook.
        injected = multi_actor_extension_snippet(
            fig_id,
            [view.field if view.clim() is not None else "" for view, _ in present],
            overlay_frames,
            [view.clim() or [0.0, 1.0] for view, _ in present],
        ) + "\n" + injected
    _write_figure_html(html, injected, output_path)
    _log(f"Generated (multi-image): {output_path}")


def generate_multi_image_png(
    multi: MultiView,
    sources: list[dict],
    output_path: Path,
    *,
    fig_id: str,
    background: str = "white",
    axis_color: str = "black",
    show_colorbar: bool = True,
) -> None:
    """Write the static twin of a multi-source figure."""
    pl = _new_plotter(background)
    try:
        _add_multi_view(pl, multi, sources, axis_color=axis_color, show_colorbar=show_colorbar)
        apply_camera(pl, load_camera(fig_id))
        _save_static(pl, output_path)
    finally:
        pl.close()
    _log(f"Generated (multi-image PNG): {output_path}")


# ── Panels ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PanelCell:
    """One sub-figure of a panel, with everything already resolved but the data."""

    id: str
    src: Path
    field: str
    fields: tuple[str, ...]
    time: str
    stride: int
    decimate: str
    style: dict
    # Shown instead of `field` when the data does not have it (see resolve_view).
    fallback_field: str = ""


def parse_layout(layout: str) -> tuple[int, int]:
    """(columns, rows) of a `COLSxROWS` layout attribute."""
    try:
        cols_text, rows_text = layout.split("x")
        cols, rows = int(cols_text), int(rows_text)
    except (ValueError, AttributeError):
        raise ValueError(f"layout must be 'COLSxROWS' (e.g. '2x2', '3x1'), got: '{layout}'") from None
    if cols < 1 or rows < 1:
        raise ValueError(f"layout dimensions must be positive, got: '{layout}'")
    return cols, rows


def compose_panel_png(cell_pngs: list[Path], cols: int, rows: int, output_path: Path) -> None:
    """Paste the sub-figure PNGs into one row-major grid image."""
    from PIL import Image

    with Image.open(cell_pngs[0]) as first:
        cell_w, cell_h = first.size
    canvas = Image.new("RGB", (cell_w * cols, cell_h * max(rows, -(-len(cell_pngs) // cols))), color="white")
    for index, path in enumerate(cell_pngs):
        row, col = divmod(index, cols)
        with Image.open(path) as img:
            img = img.convert("RGB")
            if img.size != (cell_w, cell_h):
                img = img.resize((cell_w, cell_h), Image.LANCZOS)
            canvas.paste(img, (col * cell_w, row * cell_h))
    canvas.save(str(output_path))


def generate_panel(
    panel_id: str,
    cells: list[PanelCell],
    figures_dir: Path,
    *,
    layout: str,
    height: str,
    camera_mode: str,
    timeseries: bool = False,
) -> dict:
    """Generate every sub-figure of a panel (HTML, PNG, PDF), the composite PNG and the manifest.

    The Lua filter embeds the sub-figures directly and reads the manifest for
    their ids and the grid; `<panel>.png` is its fallback for static output.
    In a time series only the first frame carries the colour bar and
    orientation widget, and the panel toolbar owns the camera lock.
    """
    cols, rows = parse_layout(layout)
    synced = camera_mode == "sync"
    shows = {}
    for index, cell in enumerate(cells):
        view = resolve_view(
            cell.src, field=cell.field, fields=cell.fields, time_spec=cell.time,
            stride=cell.stride, decimate=cell.decimate, label=cell.id,
            fallback_field=cell.fallback_field,
        )
        first = index == 0
        common = dict(
            fig_id=cell.id,
            camera_fig_id=panel_id if synced else cell.id,
            background=cell.style["background"],
            axis_color=cell.style["axis_color"],
            cmap=cell.style["cmap"],
            show_colorbar=first or not timeseries,
        )
        generate_html_figure(
            view, figures_dir / f"{cell.id}.html",
            show_lock_btn=not timeseries and not synced,
            show_orientation=first or not timeseries,
            **common,
        )
        generate_png_figure(view, figures_dir / f"{cell.id}.png", **common)
        shows[cell.id] = view.describe()

    compose_panel_png([figures_dir / f"{cell.id}.png" for cell in cells], cols, rows, figures_dir / f"{panel_id}.png")

    manifest = {
        "subfigures": [cell.id for cell in cells],
        "layout": layout,
        "height": height,
        "camera_mode": camera_mode,
    }
    if timeseries:
        manifest["time_indices"] = [shows[cell.id]["step"] for cell in cells]
    (figures_dir / f"{panel_id}.manifest.json").write_text(json.dumps(manifest))
    _log(f"Generated panel: {panel_id} ({len(cells)} sub-figures)")
    return {"subfigures": shows}


# ── Video ─────────────────────────────────────────────────────────────────────


def _video_frame_plotter(view: FigureView, step: int, camera: dict | None):
    """One video frame: the surface of `step` itself, so a mesh that moves or
    is remeshed between steps is drawn as it is at that step."""
    at_step = view.session.fields_at(step)
    values = at_step.get(view.field)
    pl = _new_plotter(_VIDEO_BACKGROUND)
    add_surface(
        pl, at_step.surface,
        field=view.field, values=values, clim=view.clim(), cmap=_VIDEO_CMAP,
        show_colorbar=values is not None, scalar_bar_args={"title": view.field, "color": "white"},
    )
    apply_camera(pl, camera)
    return pl


def generate_video_figure(
    view: FigureView,
    *,
    fig_id: str,
    fps: int,
    mp4_path: Path,
    frame_path: Path,
    video_html_path: Path,
    preview_html_path: Path,
) -> None:
    """Write the four files of a `4d-video`.

    The MP4 plays every step of the view's timeline on one colour scale; the
    still frame (static export) and the interactive camera preview show the
    view's step on that same scale.
    """
    import imageio.v3 as iio

    camera = load_camera(fig_id)
    steps = view.steps or (view.step,)

    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    _log(f"{fig_id}: rendering {len(steps)} frames at {fps} fps …")
    with iio.imopen(str(mp4_path), "w", plugin="pyav") as writer:
        writer.init_video_stream("libx264", fps=fps, pixel_format="yuv420p")
        for step in steps:
            if view.session.fields_at(step) is None:
                continue
            pl = _video_frame_plotter(view, step, camera)
            try:
                frame = pl.screenshot(return_img=True)
            finally:
                pl.close()
            # yuv420p needs even dimensions.
            height, width = frame.shape[0] // 2 * 2, frame.shape[1] // 2 * 2
            writer.write_frame(frame[:height, :width, :3])
    _log(f"Generated (MP4): {mp4_path}")

    pl = _video_frame_plotter(view, view.step, camera)
    try:
        frame_path.parent.mkdir(parents=True, exist_ok=True)
        pl.screenshot(str(frame_path))
    finally:
        pl.close()
    _log(f"Generated (frame PNG): {frame_path}")

    generate_html_figure(view, preview_html_path, fig_id=fig_id, camera_only=True)

    video_html_path.parent.mkdir(parents=True, exist_ok=True)
    video_html_path.write_text(
        video_html_document(base64.b64encode(mp4_path.read_bytes()).decode("ascii")),
        encoding="utf-8",
    )
    sign_output_html(video_html_path)
    _log(f"Generated (video HTML): {video_html_path}")
