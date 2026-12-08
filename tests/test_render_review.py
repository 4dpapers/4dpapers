"""Defects the independent review of the render pipeline found (docs/refactor/wave1-review.md).

Each test runs the real hook, or the real function, on real data.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv

from tests.fixtures.figures import read_figure_html, shortcode
from tests.fixtures.niederer import NIEDERER_DIR


def write_series(directory: Path, meshes: list[pv.PolyData], name: str = "run") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    entries = []
    for index, mesh in enumerate(meshes):
        mesh.save(directory / f"{name}_{index:03d}.vtp")
        entries.append({"name": f"{name}_{index:03d}.vtp", "time": float(index)})
    series = directory / f"{name}.vtp.series"
    series.write_text(json.dumps({"file-series-version": "1.0", "files": entries}))
    return series


def plane(resolution: int = 4, shift: float = 0.0, value=None) -> pv.PolyData:
    mesh = pv.Plane(i_resolution=resolution, j_resolution=resolution).triangulate()
    mesh.translate((shift, 0.0, 0.0), inplace=True)
    if value is not None:
        mesh.point_data["f"] = np.full(mesh.n_points, value, dtype=np.float32) if np.isscalar(value) else value
    return mesh


# ── Video ─────────────────────────────────────────────────────────────────────


def test_video_frames_follow_a_mesh_that_changes(paper, screenshots):
    """Every frame used to be drawn on the geometry of the step shown on load."""
    steps = [plane(resolution, shift=float(index), value=float(index))
             for index, resolution in enumerate((3, 4, 5))]
    write_series(paper.root / "data", steps)
    paper.write("main.qmd", shortcode("4d-video", id="vid", src="data/run.vtp.series", field="f", time="first"))

    run = paper.run()

    assert run.code == 0, run.log
    frames = [shot for shot in screenshots.shots if shot.file is None]
    assert [shot.mesh["n_points"] for shot in frames] == [mesh.n_points for mesh in steps]
    assert [float(shot.mesh["scalars"][0]) for shot in frames] == [0.0, 1.0, 2.0]


# ── Decimated surface whose point count changes between steps ─────────────────


def test_decimated_figure_does_not_misread_a_step_with_another_point_count(paper):
    from fourdpapers.figures.view import close_sessions, resolve_view

    def field_is_x(resolution: int) -> pv.PolyData:
        mesh = pv.Plane(i_resolution=resolution, j_resolution=resolution).triangulate()
        mesh.point_data["f"] = mesh.points[:, 0].astype(np.float32)
        return mesh

    series = write_series(paper.root / "data", [field_is_x(20), field_is_x(20), field_is_x(31)])
    try:
        view = resolve_view(series, field="f", time_spec="first", decimate="0.5", label="t")
        assert view.reference.n_points < 441, "the surface was expected to be decimated"
        for step in (1, 2):
            error = np.abs(view.values(step=step) - view.reference.points[:, 0]).max()
            # The field is x itself: a value read at the wrong point is off by up to 1.
            assert error < 0.06, (step, error)
    finally:
        close_sessions()


# ── One colour scale per source and field ─────────────────────────────────────


def spiky_series(directory: Path) -> Path:
    """30 steps of a constant field, with one high step and one low step that
    a thinned timeline does not land on."""
    meshes = []
    for step in range(30):
        mesh = plane(value=1.0)
        if step == 4:
            mesh.point_data["f"][0] = 57.0
        if step == 13:
            mesh.point_data["f"][0] = -50.0
        meshes.append(mesh)
    return write_series(directory, meshes)


def test_frames_of_a_timeseries_share_one_colour_range(paper, screenshots):
    spiky_series(paper.root / "data")
    paper.write("main.qmd", shortcode(
        "4d-timeseries", id="ts", src="data/run.vtp.series", field="f", times="0,4,13,29"))

    run = paper.run()

    assert run.code == 0, run.log
    html_ranges = [read_figure_html(paper.figures / f"ts-{i}.html").range_on_load for i in range(4)]
    png_ranges = [list(screenshots.for_file(f"ts-{i}.png").mesh["clim"]) for i in range(4)]
    assert html_ranges == [[-50.0, 57.0]] * 4
    assert png_ranges == [[-50.0, 57.0]] * 4


def test_panel_cells_on_one_source_share_one_colour_range(paper, screenshots):
    spiky_series(paper.root / "data")
    paper.write("main.qmd", shortcode(
        "4d-panel", id="p", layout="2x1",
        src1="data/run.vtp.series", id1="pa", field1="f", time1="0",
        src2="data/run.vtp.series", id2="pb", field2="f", time2="4",
    ))

    run = paper.run()

    assert run.code == 0, run.log
    assert read_figure_html(paper.figures / "pa.html").range_on_load == [-50.0, 57.0]
    assert read_figure_html(paper.figures / "pb.html").range_on_load == [-50.0, 57.0]
    assert list(screenshots.for_file("pa.png").mesh["clim"]) == [-50.0, 57.0]


def test_colour_range_is_the_one_the_reader_reports(paper, screenshots):
    """`fourdpapers inspect` and a figure must agree about a field's range."""
    from fourdpapers.readers import open_dataset

    shutil.copytree(NIEDERER_DIR, paper.root / "data")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="data/niederer.vtk.series", field="Vm"))
    assert paper.run().code == 0
    with open_dataset(paper.root / "data" / "niederer.vtk.series") as dataset:
        low, high = dataset.field_range("Vm")
    # Up to rounding noise at zero (the reader reports -1.96e-15 for the lower bound).
    expected = [pytest.approx(bound, rel=1e-6, abs=(high - low) * 1e-9) for bound in (low, high)]
    assert read_figure_html(paper.figures / "fig.html").range_on_load == expected
    assert list(screenshots.for_file("fig.png").mesh["clim"]) == expected


# ── Cache ─────────────────────────────────────────────────────────────────────


def generated(run) -> list[str]:
    return [line.split(":", 1)[0] for line in run.lines("generating")]


def test_rewriting_a_file_behind_an_index_regenerates_the_figure(paper):
    series = write_series(paper.root / "data", [plane(value=1.0), plane(value=2.0)])
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="data/run.vtp.series", field="f", time="last"))
    assert generated(paper.run()) == ["fig"]
    assert generated(paper.run()) == []

    plane(value=9.0).save(series.parent / "run_001.vtp")

    assert generated(paper.run()) == ["fig"]
    assert read_figure_html(paper.figures / "fig.html").values_on_load()[0] == 9.0


def test_a_file_added_to_a_directory_source_regenerates_the_figure(paper):
    directory = paper.root / "data" / "steps"
    directory.mkdir(parents=True)
    plane(value=1.0).save(directory / "s_0.vtp")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="data/steps", field="f", time="last"))
    assert generated(paper.run()) == ["fig"]

    plane(value=5.0).save(directory / "s_1.vtp")

    assert generated(paper.run()) == ["fig"]
    assert read_figure_html(paper.figures / "fig.html").values_on_load()[0] == 5.0


def test_an_older_file_put_in_place_of_the_source_regenerates_the_figure(paper):
    source = paper.root / "data" / "a.vtp"
    source.parent.mkdir(parents=True)
    plane(value=1.0).save(source)
    replacement = paper.root / "b.vtp"
    plane(value=2.0).save(replacement)
    os.utime(replacement, (1_000_000_000, 1_000_000_000))
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="data/a.vtp", field="f"))
    assert generated(paper.run()) == ["fig"]

    shutil.move(replacement, source)

    assert generated(paper.run()) == ["fig"]


def test_deleting_the_saved_camera_regenerates_the_figure(paper, screenshots):
    camera = {"position": [0.0, 0.0, 9.0], "focal_point": [0.0, 0.0, 0.0], "view_up": [0.0, 1.0, 0.0]}
    plane(value=1.0).save(paper.root / "a.vtp")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="a.vtp", field="f"))
    saved = paper.state("camera_fig.json", camera)
    assert paper.run().code == 0
    assert screenshots.for_file("fig.png").camera_position == (0.0, 0.0, 9.0)
    screenshots.reset()

    saved.unlink()

    assert generated(paper.run()) == ["fig"]
    assert screenshots.for_file("fig.png").camera_position != (0.0, 0.0, 9.0)


def test_a_failed_build_is_not_mistaken_for_a_finished_one(paper, monkeypatch):
    """A panel that failed half way had already replaced its first cell; putting
    the shortcode back made the old fingerprint match and the mix was kept."""
    from fourdpapers.figures import render

    plane(value=1.0).save(paper.root / "a.vtp")

    def panel(field: str) -> str:
        return shortcode("4d-panel", id="p", layout="2x1",
                         src1="a.vtp", id1="pa", field1=field, src2="a.vtp", id2="pb", field2="f")

    mesh = pv.read(paper.root / "a.vtp")
    mesh.point_data["g"] = np.full(mesh.n_points, 3.0, dtype=np.float32)
    mesh.save(paper.root / "a.vtp")
    paper.write("main.qmd", panel("f"))
    assert paper.run().code == 0

    original = render.generate_png_figure
    calls = []

    def fails_on_the_second_cell(view, output_path, **kwargs):
        calls.append(output_path.name)
        if len(calls) == 2:
            raise RuntimeError("renderer died")
        return original(view, output_path, **kwargs)

    monkeypatch.setattr(render, "generate_png_figure", fails_on_the_second_cell)
    paper.write("main.qmd", panel("g"))
    assert paper.run().code == 1
    monkeypatch.setattr(render, "generate_png_figure", original)

    paper.write("main.qmd", panel("f"))
    run = paper.run()

    assert run.code == 0 and generated(run) == ["p"], run.log
    assert read_figure_html(paper.figures / "pa.html").active_field == "f"


def test_a_figure_generated_earlier_is_kept_when_its_source_is_absent(paper):
    """A paper checked out without its data still renders with the figures it has."""
    source = paper.root / "data" / "a.vtp"
    source.parent.mkdir(parents=True)
    plane(value=1.0).save(source)
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="data/a.vtp", field="f"))
    assert paper.run().code == 0
    before = (paper.figures / "fig.html").read_bytes()

    source.unlink()
    run = paper.run()

    assert run.code == 0, run.log
    assert any("'fig'" in line and "a.vtp" in line for line in run.lines("WARNING")), run.log
    assert (paper.figures / "fig.html").read_bytes() == before


# ── Saved selections that no longer fit the data ──────────────────────────────


def test_a_saved_field_the_data_does_not_have_falls_back_to_the_shortcode(paper):
    plane(value=1.0).save(paper.root / "a.vtp")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="a.vtp", field="f"))
    paper.state("field_fig.json", {"field": "gone"})

    run = paper.run()

    assert run.code == 0, run.log
    assert any("'gone'" in line and "fig" in line for line in run.lines("WARNING")), run.log
    html = read_figure_html(paper.figures / "fig.html")
    assert html.active_field == "f" and html.values_on_load()[0] == 1.0


def test_saved_selection_with_values_that_are_not_text_is_ignored(tmp_path):
    from fourdpapers.figure_state import FigureState
    from fourdpapers.project import Project

    project = Project(tmp_path)
    project.state_dir.mkdir()
    project.field_path("fig").write_text(json.dumps({"field": None, "time": 3, "extra": True}))
    # A step saved as a number is still a step; null is not a field called "None".
    assert FigureState(project).load_field("fig") == {"time": "3"}


# ── Graphs ────────────────────────────────────────────────────────────────────


def dense(n: int = 5000) -> tuple[list[float], list[float]]:
    xs = np.linspace(0.0, 1.0, n)
    return xs.tolist(), (2.0 * xs).tolist()


def test_graph_simplification_leaves_small_and_non_linear_traces_alone():
    from fourdpapers.figures.graph import _simplify_traces

    xs, ys = dense()
    figure = {
        "data": [
            {"type": "scatter", "x": list(range(10)), "y": [0.0] * 10},
            {"type": "scatter", "mode": "lines", "line": {"shape": "hv"}, "x": xs, "y": ys},
            {"type": "scatter", "mode": "lines", "x": xs, "y": ys, "yaxis": "y2"},
            {"type": "scatter", "mode": "lines", "x": xs, "y": ys},
        ],
        "layout": {"yaxis2": {"type": "log"}},
    }
    _simplify_traces(figure, "g")
    kept = [len(trace["x"]) for trace in figure["data"]]
    # Ten points with Plotly's default markers; a step line; a line on a log axis.
    assert kept[:3] == [10, 5000, 5000]
    assert kept[3] == 2


# ── Parser ────────────────────────────────────────────────────────────────────


def test_comment_opener_inside_inline_code_does_not_hide_later_figures():
    from fourdpapers.figures.parser import iter_shortcodes

    text = (
        "Write `<!--` to open a comment.\n\n"
        '{{< 4d-image id="real" src="a.vtu" >}}\n\n'
        "<!-- a real comment -->\n"
    )
    assert [code.attrs.get("id") for code in iter_shortcodes(text)] == ["real"]


def test_a_bound_that_is_rounding_noise_is_shown_as_zero(paper, screenshots):
    """The colour bar of the example printed its lower bound as -1.96e-15."""
    values = np.linspace(0.0, 1.5, 25).astype(np.float64)
    values[0] = -1.96e-15
    mesh = plane(value=values)
    mesh.save(paper.root / "a.vtp")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="a.vtp", field="f"))
    assert paper.run().code == 0
    assert read_figure_html(paper.figures / "fig.html").range_on_load == [0.0, 1.5]
    assert list(screenshots.for_file("fig.png").mesh["clim"]) == [0.0, 1.5]


def test_a_small_real_bound_is_kept(paper, screenshots):
    values = np.linspace(0.0, 1.5, 25)
    values[0] = -1e-6
    plane(value=values).save(paper.root / "a.vtp")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="a.vtp", field="f"))
    assert paper.run().code == 0
    assert read_figure_html(paper.figures / "fig.html").range_on_load == [pytest.approx(-1e-6), 1.5]
