"""Plotly graph figures: generation, polyline simplification and the saved 3D camera."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from fourdpapers.figures.graph import (
    apply_saved_plotly_camera, generate_graph_figure, plotly_camera_from_saved_state, plotly_scene_keys,
)
from tests.fixtures.figures import check_js_syntax, scripts_in

SURFACE_JSON = Path(__file__).parent / "data" / "example_graph.json"
CAMERA = {"position": [1, 2, 3], "focal_point": [0.1, 0.2, 0.3], "view_up": [0, 1, 0], "parallel_projection": 1}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path))
    (tmp_path / "state" / "figures").mkdir(parents=True)
    return tmp_path


def _plot_call(html: str) -> tuple[list, dict]:
    """The traces and layout the generated page hands to Plotly.newPlot."""
    start = html.rindex("Plotly.newPlot(")
    decoder = json.JSONDecoder()
    position = html.index("[", start)
    traces, position = decoder.raw_decode(html, position)
    layout, _ = decoder.raw_decode(html, html.index("{", position))
    return traces, layout


def _write(path: Path, traces: list, layout: dict | None = None) -> Path:
    path.write_text(json.dumps({"data": traces, "layout": layout or {}}))
    return path


def _generate(project: Path, src: Path, fig_id: str = "graph") -> tuple[list, dict]:
    figures = project / "state" / "figures"
    generate_graph_figure(fig_id, src, figures / f"{fig_id}.html", figures / f"{fig_id}.png")
    return _plot_call((figures / f"{fig_id}.html").read_text())


def test_dense_line_is_simplified_and_keeps_its_shape(project, tmp_path):
    xs = np.linspace(0.0, 1.0, 5000)
    ys = np.sin(2 * np.pi * xs)
    src = _write(tmp_path / "line.json", [{"type": "scatter", "mode": "lines", "x": xs.tolist(), "y": ys.tolist()}])

    traces, _ = _generate(project, src)

    assert 10 < len(traces[0]["x"]) < 500
    # 0.1% of the plotted extent, measured perpendicular to the line.
    assert np.max(np.abs(np.interp(xs, traces[0]["x"], traces[0]["y"]) - ys)) < 0.01
    assert (project / "state" / "figures" / "graph.png").read_bytes()[:4] == b"\x89PNG"


@pytest.mark.parametrize("trace", [
    {"type": "scatter", "mode": "markers"},
    {"type": "scatter", "mode": "lines+markers"},
    {"type": "bar"},
    {"type": "scatter", "mode": "lines", "text": [str(i) for i in range(50)]},
    {"type": "scatter3d", "mode": "lines", "z": list(range(50))},
], ids=["markers", "lines+markers", "bar", "labelled", "3d"])
def test_traces_whose_points_are_data_are_left_whole(project, tmp_path, trace):
    # Every point lies on one straight line: simplification would keep two.
    src = _write(tmp_path / "t.json", [{**trace, "x": list(range(50)), "y": list(range(50))}])

    traces, _ = _generate(project, src)

    assert len(traces[0]["x"]) == 50 and len(traces[0]["y"]) == 50


def test_page_is_self_contained_and_fills_its_frame(project):
    figures = project / "state" / "figures"
    generate_graph_figure("graph", SURFACE_JSON, figures / "graph.html", figures / "graph.png")
    html = (figures / "graph.html").read_text()

    assert re.search(r"<script[^>]+src=", html) is None
    assert len(html) > 3_000_000, "plotly.js is not embedded"
    assert html.index('<style id="fourd-plotly-responsive">') < html.index("</head>")
    sync = scripts_in(html)[-1]
    assert html.index(sync) < html.rindex("</body>")
    assert '"graph"' in sync


def test_camera_sync_script_parses(node_bin, tmp_path, project):
    figures = project / "state" / "figures"
    generate_graph_figure("graph", SURFACE_JSON, figures / "graph.html", figures / "graph.png")
    check_js_syntax(node_bin, scripts_in((figures / "graph.html").read_text())[-1], tmp_path)


def test_saved_camera_is_baked_into_a_3d_graph(project):
    (project / "state" / "camera_graph.json").write_text(json.dumps(CAMERA))

    _, layout = _generate(project, SURFACE_JSON)

    assert layout["scene"]["camera"] == {
        "eye": {"x": 1.0, "y": 2.0, "z": 3.0},
        "center": {"x": 0.1, "y": 0.2, "z": 0.3},
        "up": {"x": 0.0, "y": 1.0, "z": 0.0},
        "projection": {"type": "orthographic"},
    }


def test_without_a_saved_camera_the_figure_keeps_its_own(project):
    _, layout = _generate(project, SURFACE_JSON)
    original = json.loads(SURFACE_JSON.read_text())["layout"].get("scene", {}).get("camera")
    assert layout.get("scene", {}).get("camera") == original


def test_saved_camera_is_ignored_by_a_2d_graph(project, tmp_path):
    import plotly.graph_objects as go

    (project / "state" / "camera_flat.json").write_text(json.dumps(CAMERA))
    fig = go.Figure(data=[go.Scatter(x=[0, 1], y=[0, 1])])
    assert plotly_scene_keys(fig) == []
    assert apply_saved_plotly_camera(fig, "flat") is False


def test_every_scene_of_a_multi_scene_figure_gets_the_camera(project):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    (project / "state" / "camera_two.json").write_text(json.dumps(CAMERA))
    fig = make_subplots(rows=1, cols=2, specs=[[{"type": "scene"}, {"type": "scene"}]])
    fig.add_trace(go.Scatter3d(x=[0, 1], y=[0, 1], z=[0, 1]), row=1, col=1)
    fig.add_trace(go.Scatter3d(x=[0, 1], y=[0, 1], z=[0, 1]), row=1, col=2)

    assert apply_saved_plotly_camera(fig, "two") is True
    assert fig.layout.scene.camera.eye.x == 1
    assert fig.layout.scene2.camera.eye.z == 3


@pytest.mark.parametrize("saved", [
    None, "camera", {}, {"position": [1, 2, 3]}, {"position": [1, 2], "view_up": [0, 1, 0]},
])
def test_unusable_camera_state_converts_to_nothing(saved):
    assert plotly_camera_from_saved_state(saved) is None


def test_camera_without_a_focal_point_looks_at_the_origin():
    camera = plotly_camera_from_saved_state({"position": [1, 2, 3], "view_up": [0, 0, 1]})
    assert camera["center"] == {"x": 0.0, "y": 0.0, "z": 0.0}
    assert camera["projection"] == {"type": "perspective"}


def test_a_file_that_is_not_a_plotly_figure_is_rejected_by_name(project, tmp_path):
    src = tmp_path / "table.json"
    src.write_text(json.dumps([1, 2, 3]))
    with pytest.raises(ValueError, match="table.json"):
        _generate(project, src)
