"""Plotly graph figures (`4d-graph`, `4d-graph-panel` cells)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .frontend import plotly_camera_sync_snippet
from .mesh import rdp_simplify_xy
from .state import load_camera
from .utils import sign_output_html

_PLOTLY_3D_TRACE_TYPES = {
    "scatter3d", "surface", "mesh3d", "cone", "streamtube", "volume", "isosurface",
}

_RESPONSIVE_CSS = (
    '<style id="fourd-plotly-responsive">'
    "html,body{margin:0;width:100%;height:100%;overflow:hidden;}"
    ".plotly-graph-div{width:100%!important;height:100%!important;}"
    "</style>"
)


def plotly_scene_keys(fig) -> list[str]:
    """The layout keys of a figure's 3D scenes (`scene`, `scene2`, …)."""
    layout = fig.to_plotly_json().get("layout", {})
    keys = [key for key in layout if re.fullmatch(r"scene\d*", key)]
    if keys:
        return keys
    trace_types = {getattr(trace, "type", "") for trace in fig.data}
    return ["scene"] if trace_types & _PLOTLY_3D_TRACE_TYPES else []


def plotly_camera_from_saved_state(camera: dict | None) -> dict | None:
    """Convert a saved camera (position / focal_point / view_up) to Plotly's form."""
    if not isinstance(camera, dict):
        return None
    position = camera.get("position")
    view_up = camera.get("view_up")
    focal_point = camera.get("focal_point")
    if not (isinstance(position, list) and len(position) >= 3):
        return None
    if not (isinstance(view_up, list) and len(view_up) >= 3):
        return None
    if not (isinstance(focal_point, list) and len(focal_point) >= 3):
        focal_point = [0.0, 0.0, 0.0]
    xyz = lambda v: {"x": float(v[0]), "y": float(v[1]), "z": float(v[2])}  # noqa: E731
    return {
        "eye": xyz(position),
        "center": xyz(focal_point),
        "up": xyz(view_up),
        "projection": {
            "type": "orthographic" if camera.get("parallel_projection", 0) == 1 else "perspective"
        },
    }


def apply_saved_plotly_camera(fig, fig_id: str) -> bool:
    """Apply the figure's saved camera to every 3D scene. False when there is nothing to apply."""
    plotly_camera = plotly_camera_from_saved_state(load_camera(fig_id))
    scene_keys = plotly_scene_keys(fig)
    if plotly_camera is None or not scene_keys:
        return False
    fig.update_layout({key: {"camera": plotly_camera} for key in scene_keys})
    return True


_PER_POINT_KEYS = ("z", "text", "hovertext", "customdata", "ids", "error_x", "error_y")


# Below this many points Plotly draws markers on a trace with no `mode`, and
# there is no page weight to save.
_MIN_POINTS_TO_SIMPLIFY = 1000


def _is_plain_polyline(trace: dict, layout: dict) -> bool:
    """True for a 2-D straight-segment line, on linear axes, whose points carry
    nothing but their position.

    Only such a trace can lose points without changing what it says: markers,
    bars, 3-D traces, per-point labels, step and spline shapes are data, not
    line detail, and distances on a log axis are not what the simplifier measures.
    """
    if trace.get("type", "scatter") not in ("scatter", "scattergl"):
        return False
    if set(str(trace.get("mode", "lines")).split("+")) != {"lines"}:
        return False
    if (trace.get("line") or {}).get("shape", "linear") != "linear":
        return False
    for key in ("xaxis", "yaxis"):
        axis = str(trace.get(key, key[0]))
        if (layout.get(f"{axis[0]}axis{axis[1:]}") or {}).get("type") not in (None, "linear", "-"):
            return False
    return not any(key in trace for key in _PER_POINT_KEYS)


def _simplify_traces(fig_dict: dict, fig_id: str) -> None:
    """Thin dense polylines (RDP, 0.1% of the plotted extent); they dominate the page weight."""
    layout = fig_dict.get("layout") or {}
    for trace in fig_dict.get("data", []):
        xs = trace.get("x")
        ys = trace.get("y")
        if not (isinstance(xs, list) and isinstance(ys, list) and len(xs) == len(ys)):
            continue
        if len(xs) < _MIN_POINTS_TO_SIMPLIFY or not _is_plain_polyline(trace, layout):
            continue
        simplified_x, simplified_y = rdp_simplify_xy(xs, ys)
        if len(simplified_x) < len(xs):
            trace["x"], trace["y"] = simplified_x, simplified_y
            name = f" ({trace['name']})" if trace.get("name") else ""
            print(f"{fig_id}{name}: simplified {len(xs):,} → {len(simplified_x):,} points", file=sys.stderr)


def generate_graph_figure(fig_id: str, src: Path, out_html: Path, out_png: Path) -> dict:
    """Write the interactive HTML and static PNG of one Plotly JSON figure."""
    import plotly.graph_objects as go
    import plotly.io as pio

    with open(src, "r", encoding="utf-8") as handle:
        fig_dict = json.load(handle)
    if not isinstance(fig_dict, dict) or not isinstance(fig_dict.get("data"), list):
        raise ValueError(f"{src} is not a Plotly figure (expected a JSON object with a 'data' list)")
    _simplify_traces(fig_dict, fig_id)

    fig = go.Figure(fig_dict)
    has_camera = apply_saved_plotly_camera(fig, fig_id)
    fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    pio.write_image(fig, out_png, format="png", scale=2)

    # The iframe or grid cell controls the size of the interactive figure.
    fig.update_layout(autosize=True, width=None)
    html = pio.to_html(
        fig,
        full_html=True,
        # Embedded, not "cdn": a figure must open offline and inside a standalone export.
        include_plotlyjs=True,
        config={"displayModeBar": False, "responsive": True},
    )
    head_end = html.find("</head>")
    html = html[:head_end] + _RESPONSIVE_CSS + "\n" + html[head_end:] if head_end >= 0 else _RESPONSIVE_CSS + html
    body_end = html.rfind("</body>")
    snippet = plotly_camera_sync_snippet(fig_id)
    html = html[:body_end] + snippet + "\n" + html[body_end:] if body_end >= 0 else html + snippet

    out_html.write_text(html, encoding="utf-8")
    sign_output_html(out_html)
    print(f"Generated (graph): {out_html}", file=sys.stderr)
    return {"source": str(src), "traces": len(fig.data), "saved_camera": has_camera}
