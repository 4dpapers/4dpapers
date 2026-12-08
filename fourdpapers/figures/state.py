"""Saved per-figure state the renderer consumes: styles, cameras, UI selections."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fourdpapers.figure_state import FigureState
from fourdpapers.project import Project, current_project

IGNORE_UI_STATE_ENV = "FOURD_IGNORE_UI_STATE"

_STYLE_DEFAULTS = {"background": "white", "axis_color": "black", "cmap": "coolwarm"}


def load_styles(path: Path) -> dict:
    """Load `_4dpaper_styles.yml`; a missing or unusable file means no styles."""
    if not path.exists():
        return {}
    try:
        import yaml

        with path.open() as handle:
            data = yaml.safe_load(handle)
    except Exception as exc:
        print(f"WARNING: could not load {path}: {exc} — ignoring styles.", file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        print(f"WARNING: {path} is not a YAML mapping — ignoring styles.", file=sys.stderr)
        return {}
    return data


def resolve_style(styles_config: dict, style_name: str, field_name: str) -> dict:
    """Resolve `background`, `axis_color` and `cmap` for one figure."""
    defaults = (styles_config or {}).get("defaults") or {}
    styles = (styles_config or {}).get("styles") or {}

    resolved = {key: defaults.get(key, fallback) for key, fallback in _STYLE_DEFAULTS.items()}
    if style_name:
        if style_name not in styles:
            print(
                f"WARNING: style '{style_name}' not found in styles config — using defaults.",
                file=sys.stderr,
            )
        else:
            template = styles[style_name] or {}
            for key in _STYLE_DEFAULTS:
                if key in template:
                    resolved[key] = template[key]
            field_cmaps = template.get("fields") or {}
            if field_name and field_name in field_cmaps:
                resolved["cmap"] = field_cmaps[field_name]

    # The static export has no page behind the figure to show through.
    if resolved["background"] == "transparent":
        resolved["background"] = "white"
    return resolved


def load_camera(fig_id: str | None, project: Project | None = None) -> dict | None:
    """The saved camera for a figure, or None (isometric view)."""
    if not fig_id:
        return None
    project = project or current_project()
    camera = FigureState(project).load_camera(fig_id)
    if camera is None and project.camera_path(fig_id).exists():
        print(
            f"WARNING: {project.camera_path(fig_id)} is not a valid camera — using the isometric view.",
            file=sys.stderr,
        )
    return camera


VIEW_PRESETS = ("iso", "xy", "xz", "yz", "-xy", "-xz", "-yz")


def apply_camera(pl, camera: dict | str | None) -> None:
    """Point a plotter's camera at a saved view, a named preset (`VIEW_PRESETS`:
    the plane faced, `-` for its far side), or the isometric default."""
    if camera is None or camera == "iso":
        pl.isometric_view()
        return
    if isinstance(camera, str):
        if camera not in VIEW_PRESETS:
            raise ValueError(f"unknown view {camera!r}; expected one of {', '.join(VIEW_PRESETS)}")
        getattr(pl, f"view_{camera.lstrip('-')}")(negative=camera.startswith("-"))
        return
    pl.camera.position = camera["position"]
    pl.camera.focal_point = camera["focal_point"]
    pl.camera.up = camera["view_up"]
    if camera.get("parallel_scale") is not None:
        pl.camera.parallel_scale = float(camera["parallel_scale"])
    pl.camera.parallel_projection = camera.get("parallel_projection", 0) == 1


def camera_of(pl) -> dict:
    """A plotter's camera in the saved-camera schema."""
    camera = pl.camera
    return {
        "position": [float(v) for v in camera.position],
        "focal_point": [float(v) for v in camera.focal_point],
        "view_up": [float(v) for v in camera.up],
        "parallel_scale": float(camera.parallel_scale),
        "parallel_projection": int(bool(camera.parallel_projection)),
    }


def ui_state_ignored() -> bool:
    return os.environ.get(IGNORE_UI_STATE_ENV, "").strip().lower() in ("1", "true", "yes")


def select_field_and_time(
    fig_id: str,
    field: str,
    time_spec: str,
    *,
    origin: str = "",
    use_saved_field: bool = True,
    use_saved_time: bool = True,
    project: Project | None = None,
) -> tuple[str, str]:
    """The field and timestep a figure renders with.

    A selection saved from the browser (`state/field_<id>.json`) wins over the
    shortcode attributes: that is how a field chosen in the live figure
    reaches the PDF. Each override is announced on stderr, and
    `FOURD_IGNORE_UI_STATE=1` turns the saved selections off.
    """
    if ui_state_ignored():
        return field, time_spec
    project = project or current_project()
    saved = FigureState(project).load_field(fig_id)

    changes = []
    next_field, next_time = field, time_spec
    if use_saved_field and "field" in saved and saved["field"] != field:
        next_field = saved["field"]
        changes.append(f'field="{field}" → "{next_field}"')
    if use_saved_time and "time" in saved and saved["time"] != str(time_spec):
        next_time = saved["time"]
        changes.append(f'time="{time_spec}" → "{next_time}"')
    if changes:
        where = f" ({origin})" if origin else ""
        state_file = project.field_path(fig_id)
        print(
            f"WARNING: figure '{fig_id}'{where}: the selection saved from the browser overrides "
            f"the shortcode: {', '.join(changes)}. Delete {state_file} or set "
            f"{IGNORE_UI_STATE_ENV}=1 to render the shortcode values.",
            file=sys.stderr,
        )
    return next_field, next_time
