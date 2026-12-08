"""End-to-end tests of the pre-render hook: a paper project in, figure files out.

Every test runs the real hook on a temp project against the committed
Niederer series and inspects what was written and rendered.
"""
from __future__ import annotations

import json
import os
import re
import shutil

import numpy as np
import pytest

from tests.fixtures.figures import read_figure_html, run_figure_js, shortcode, step_of
from tests.fixtures.niederer import NIEDERER_DIR, NIEDERER_SERIES, REPO_ROOT

GRAPH_JSON = REPO_ROOT / "examples" / "niederer" / "data" / "plots" / "niederer_signal.json"
N_POINTS = 11052
CAMERA = {"position": [0.05, 0.03, 0.15], "focal_point": [0.005, 0.0035, 0.005], "view_up": [0.0, 1.0, 0.0]}


def _image_figure(paper, screenshots, niederer_sim, fig_id="fig", field="Vm"):
    """(step, range) shown on load by the HTML and (step, clim) rendered into the PNG."""
    html = read_figure_html(paper.figures / f"{fig_id}.html")
    shot = screenshots.for_file(f"{fig_id}.png")
    return (
        (step_of(html.values_on_load(), niederer_sim, field), html.range_on_load),
        (step_of(shot.mesh["scalars"], niederer_sim, field), list(shot.mesh["clim"])),
    )


# ── What gets produced ────────────────────────────────────────────────────────


def test_image_produces_interactive_and_static_files(paper, screenshots, niederer_sim):
    paper.write("main.qmd", shortcode(
        "4d-image", id="fig", field="Vm", fields="Vm,activationTime,Jsi", time="last"))

    run = paper.run()

    assert run.code == 0, run.log
    assert {"fig.html", "fig.png", "fig.pdf"} <= paper.produced()
    html = read_figure_html(paper.figures / "fig.html")
    assert html.active_field == "Vm"
    assert html.selector_fields == ["Vm", "activationTime", "Jsi"]
    assert html.time_indices == list(range(8))
    assert html.step_on_load == 7
    assert set(html.time_data) == {"Vm", "activationTime", "Jsi"}
    assert all(len(frames) == 8 for frames in html.time_data.values())
    assert html.frame(3).size == N_POINTS
    assert len(html.time_labels) == 8


@pytest.mark.parametrize("stride", [1, 3])
@pytest.mark.parametrize("time, expected_step", [("first", 0), ("mid", 4), ("last", 7), ("3", 3)])
def test_html_and_png_show_the_same_step_and_colour_range(
    paper, screenshots, niederer_sim, time, expected_step, stride,
):
    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", time=time, stride=stride))

    assert paper.run().code == 0
    (html_step, html_range), (png_step, png_clim) = _image_figure(paper, screenshots, niederer_sim)

    assert html_step == png_step == expected_step
    assert png_clim == pytest.approx(html_range, rel=1e-6)


def test_colour_range_on_load_is_the_one_the_script_applies(paper, screenshots, niederer_sim, node_bin):
    """Runs the figure's own JavaScript: the array and range it puts on screen
    at load are the PNG's, and opening a figure saves nothing."""
    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", time="first", stride=3))
    assert paper.run().code == 0

    report = run_figure_js(node_bin, paper.figures / "fig.html", [
        {"event": {"id": "cs-time-slider-fig", "type": "input", "value": 2}},
    ])
    shot = screenshots.for_file("fig.png")

    on_load = [a for a in report["applied"] if a["phase"] == "load"]
    assert len(on_load) == 1
    assert step_of(on_load[0]["values"], niederer_sim, "Vm") == 0
    assert on_load[0]["range"] == pytest.approx(list(shot.mesh["clim"]), rel=1e-6)

    saved_on_load = [m for m in report["posted"] if m["phase"] == "load" and m["data"]["type"] == "4dpaper-field-update"]
    assert saved_on_load == [], "merely opening a figure must not save a timestep selection"
    saved_by_slider = [m["data"] for m in report["posted"] if m["phase"] == 0 and m["data"]["type"] == "4dpaper-field-update"]
    assert saved_by_slider == [{"type": "4dpaper-field-update", "fig_id": "fig", "data": {"time": 6}}]


def test_video_produces_mp4_frame_and_preview(paper, screenshots, niederer_sim):
    import imageio.v3 as iio

    paper.write("main.qmd", shortcode("4d-video", id="vid", field="Vm", fps=5, time="last"))

    run = paper.run()

    assert run.code == 0, run.log
    assert {"vid-video.mp4", "vid-frame.png", "vid-video.html", "vid-preview.html"} <= paper.produced()
    assert sum(1 for _ in iio.imiter(str(paper.figures / "vid-video.mp4"), plugin="pyav")) == 8
    assert "data:video/mp4;base64," in (paper.figures / "vid-video.html").read_text()

    still = screenshots.for_file("vid-frame.png")
    assert step_of(still.mesh["scalars"], niederer_sim, "Vm") == 7
    frames = [shot for shot in screenshots.shots if shot.file is None]
    assert [step_of(shot.mesh["scalars"], niederer_sim, "Vm") for shot in frames] == list(range(8))
    # One colour scale for the whole animation and for the still.
    assert {shot.mesh["clim"] for shot in frames} == {still.mesh["clim"]}


def test_video_frames_use_the_saved_camera(paper, screenshots):
    paper.write("main.qmd", shortcode("4d-video", id="vid", field="Vm", stride=4))
    paper.state("camera_vid.json", CAMERA)

    assert paper.run().code == 0

    assert screenshots.shots, "no frames were rendered"
    for shot in screenshots.shots:
        assert shot.camera_position == pytest.approx(CAMERA["position"])


def test_graph_produces_offline_html_and_png(paper):
    paper.write("main.qmd", shortcode("4d-graph", id="graph", src=str(GRAPH_JSON)))

    run = paper.run()

    assert run.code == 0, run.log
    assert {"graph.html", "graph.png"} <= paper.produced()
    html = (paper.figures / "graph.html").read_text()
    assert "Plotly.newPlot" in html
    assert re.search(r"<script[^>]+src=", html) is None, "a graph must open without network access"
    assert len(html) > 3_000_000, "plotly.js is not embedded"
    assert (paper.figures / "graph.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_graph_panel_generates_each_cell(paper):
    paper.write("main.qmd", shortcode(
        "4d-graph-panel", id="gp", src1=str(GRAPH_JSON), id1="gp-a", src2=str(GRAPH_JSON), id2="gp-b"))

    assert paper.run().code == 0
    assert {"gp-a.html", "gp-a.png", "gp-b.html", "gp-b.png"} <= paper.produced()


def test_document_with_only_a_multi_image_is_rendered(paper, screenshots, niederer_sim):
    paper.write("main.qmd", shortcode(
        "4d-multi-image", id="mi", src1=str(NIEDERER_SERIES), field1="Vm",
        src2=str(NIEDERER_SERIES), field2="activationTime", time="last", stride=3))

    run = paper.run()

    assert run.code == 0, run.log
    assert {"mi.html", "mi.png"} <= paper.produced()
    html = read_figure_html(paper.figures / "mi.html")
    shot = screenshots.for_file("mi.png")
    assert step_of(html.values_on_load(), niederer_sim, "Vm") == 7
    assert step_of(shot.actors[0]["scalars"], niederer_sim, "Vm") == 7
    assert step_of(shot.actors[1]["scalars"], niederer_sim, "activationTime") == 7
    assert list(shot.actors[0]["clim"]) == pytest.approx(html.range_on_load, rel=1e-6)


def test_multi_image_overlay_range_matches_between_html_and_png(paper, screenshots, node_bin):
    paper.write("main.qmd", shortcode(
        "4d-multi-image", id="mi", src1=str(NIEDERER_SERIES), field1="Vm",
        src2=str(NIEDERER_SERIES), field2="activationTime", time="first"))
    assert paper.run().code == 0

    report = run_figure_js(node_bin, paper.figures / "mi.html")
    overlay_on_load = [a for a in report["applied"] if a["phase"] == "load" and a["actor"] == 1]
    shot = screenshots.for_file("mi.png")

    assert len(overlay_on_load) == 1
    assert overlay_on_load[0]["range"] == pytest.approx(list(shot.actors[1]["clim"]), rel=1e-6)
    assert np.allclose(overlay_on_load[0]["values"], shot.actors[1]["scalars"])


@pytest.mark.parametrize("camera_mode", ["sync", "independent"])
def test_panel_produces_subfigures_manifest_and_uses_the_right_camera(paper, screenshots, niederer_sim, camera_mode):
    paper.write("main.qmd", shortcode(
        "4d-panel", id="panel", layout="2x1", height="420px", camera=camera_mode,
        src1=str(NIEDERER_SERIES), id1="left", field1="Vm", time1="0",
        src2=str(NIEDERER_SERIES), id2="right", field2="Vm", time2="last"))
    other = {**CAMERA, "position": [0.2, 0.0, 0.0]}
    paper.state("camera_panel.json", CAMERA)
    paper.state("camera_right.json", other)

    run = paper.run()

    assert run.code == 0, run.log
    assert {"left.html", "left.png", "right.html", "right.png", "panel.png", "panel.manifest.json"} <= paper.produced()
    manifest = json.loads((paper.figures / "panel.manifest.json").read_text())
    assert manifest["subfigures"] == ["left", "right"]
    assert manifest["layout"] == "2x1"
    assert manifest["height"] == "420px"
    assert manifest["camera_mode"] == camera_mode

    left, right = screenshots.for_file("left.png"), screenshots.for_file("right.png")
    assert step_of(left.mesh["scalars"], niederer_sim, "Vm") == 0
    assert step_of(right.mesh["scalars"], niederer_sim, "Vm") == 7
    if camera_mode == "sync":
        assert left.camera_position == pytest.approx(CAMERA["position"])
        assert right.camera_position == pytest.approx(CAMERA["position"])
    else:
        assert right.camera_position == pytest.approx(other["position"])
        assert left.camera_position != pytest.approx(CAMERA["position"])

    from PIL import Image
    with Image.open(paper.figures / "panel.png") as composite, Image.open(paper.figures / "left.png") as cell:
        assert composite.size == (cell.size[0] * 2, cell.size[1])


def test_panel_subfigures_honour_style_decimate_and_stride(paper, screenshots, niederer_sim):
    paper.write("_4dpaper_styles.yml", "defaults:\n  background: black\n  cmap: viridis\n")
    paper.write("main.qmd", shortcode(
        "4d-panel", id="panel", layout="2x1",
        src1=str(NIEDERER_SERIES), id1="coarse", field1="Vm", decimate1="0.5",
        src2=str(NIEDERER_SERIES), id2="sparse", field2="Vm", time2="last", stride2="3"))

    run = paper.run()

    assert run.code == 0, run.log
    coarse, sparse = screenshots.for_file("coarse.png"), screenshots.for_file("sparse.png")
    assert coarse.background == pytest.approx((0.0, 0.0, 0.0))
    assert coarse.mesh["cmap"] == "viridis"
    assert coarse.mesh["n_points"] < N_POINTS, "decimate1 was ignored"
    assert sparse.mesh["n_points"] == N_POINTS

    html = read_figure_html(paper.figures / "sparse.html")
    assert html.time_indices == [0, 3, 6, 7]
    assert step_of(html.values_on_load(), niederer_sim, "Vm") == 7
    assert step_of(sparse.mesh["scalars"], niederer_sim, "Vm") == 7

    coarse_html = read_figure_html(paper.figures / "coarse.html")
    assert coarse_html.values_on_load().size == coarse.mesh["n_points"]
    assert np.allclose(coarse_html.values_on_load(), coarse.mesh["scalars"])
    assert list(coarse.mesh["clim"]) == pytest.approx(coarse_html.range_on_load, rel=1e-6)


def test_timeseries_produces_one_frame_per_requested_step(paper, screenshots, niederer_sim):
    paper.write("main.qmd", shortcode("4d-timeseries", id="ts", field="Vm", times="0,2,4,last"))

    run = paper.run()

    assert run.code == 0, run.log
    frames = [f"ts-{i}" for i in range(4)]
    assert {f"{f}.{ext}" for f in frames for ext in ("html", "png")} | {"ts.png", "ts.manifest.json"} <= paper.produced()
    manifest = json.loads((paper.figures / "ts.manifest.json").read_text())
    assert manifest["subfigures"] == frames
    assert manifest["time_indices"] == [0, 2, 4, 7]
    assert manifest["layout"] == "4x1"
    assert manifest["camera_mode"] == "sync"
    shots = [screenshots.for_file(f"{f}.png") for f in frames]
    assert [step_of(shot.mesh["scalars"], niederer_sim, "Vm") for shot in shots] == [0, 2, 4, 7]
    # Frames are compared side by side, so they share one colour scale.
    assert len({shot.mesh["clim"] for shot in shots}) == 1
    assert [step_of(read_figure_html(paper.figures / f"{f}.html").values_on_load(), niederer_sim, "Vm")
            for f in frames] == [0, 2, 4, 7]


# ── Which documents are read, and how shortcodes are read ─────────────────────


def test_every_top_level_document_is_scanned(paper):
    paper.write("main.qmd", shortcode("4d-graph", id="in-main", src=str(GRAPH_JSON)))
    paper.write("appendix.qmd", shortcode("4d-graph", id="in-appendix", src=str(GRAPH_JSON)))

    assert paper.run().code == 0
    assert {"in-main.png", "in-appendix.png"} <= paper.produced()


def test_only_the_documents_quarto_is_rendering_are_scanned(paper, monkeypatch):
    paper.write("main.qmd", shortcode("4d-graph", id="in-main", src=str(GRAPH_JSON)))
    paper.write("appendix.qmd", "{{< include sections/part.qmd >}}\n")
    paper.write("sections/part.qmd", shortcode("4d-graph", id="in-part", src=str(GRAPH_JSON)))
    monkeypatch.setenv("QUARTO_PROJECT_INPUT_FILES", "appendix.qmd\n")

    assert paper.run().code == 0
    assert "in-part.png" in paper.produced()
    assert "in-main.png" not in paper.produced()


def test_shortcodes_are_read_the_way_quarto_reads_them(paper):
    """Unquoted values are figures; escapes, code and comments are not."""
    src = str(GRAPH_JSON)
    paper.write("main.qmd", "\n".join([
        f"{{{{< 4d-graph id=bare src={src} >}}}}",
        f"{{{{{{< 4d-graph id=\"escaped\" src=\"{src}\" >}}}}}}",
        f"Inline `{{{{< 4d-graph id=\"inline\" src=\"{src}\" >}}}}` code.",
        "~~~",
        f"{{{{< 4d-graph id=\"tilde\" src=\"{src}\" >}}}}",
        "~~~",
        "```",
        f"{{{{< 4d-graph id=\"backtick\" src=\"{src}\" >}}}}",
        "```",
        f"<!-- {{{{< 4d-graph id=\"comment\" src=\"{src}\" >}}}} -->",
        "",
    ]))

    run = paper.run()

    assert run.code == 0, run.log
    assert {name for name in paper.produced() if name.endswith(".png")} == {"bare.png"}


def test_a_figure_missing_required_attributes_is_reported_with_file_and_line(paper):
    paper.write("main.qmd", "# Title\n\n" + shortcode("4d-image", field="Vm", colour="red")
                + shortcode("4d-graph", id="graph", src=str(GRAPH_JSON)))

    run = paper.run()

    assert run.code == 0
    warnings = run.lines("main.qmd:3")
    assert any("missing required" in line and "id" in line for line in warnings), run.log
    assert any("unknown attribute" in line and "colour" in line for line in warnings), run.log


# ── Saved browser state ───────────────────────────────────────────────────────


def test_saved_selection_wins_and_says_so(paper, screenshots, niederer_sim):
    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", time="last"))
    state_file = paper.state("field_fig.json", {"field": "activationTime", "time": "3"})

    run = paper.run()

    assert run.code == 0, run.log
    (html_step, _), (png_step, _) = _image_figure(paper, screenshots, niederer_sim, field="activationTime")
    assert html_step == png_step == 3
    warnings = run.lines("WARNING")
    assert len(warnings) == 1, run.log
    for expected in ("'fig'", '"Vm"', '"activationTime"', '"last"', '"3"', str(state_file), "FOURD_IGNORE_UI_STATE"):
        assert expected in warnings[0]


def test_ignore_ui_state_makes_the_shortcode_win_but_keeps_the_camera(paper, screenshots, niederer_sim, monkeypatch):
    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", time="last"))
    paper.state("field_fig.json", {"field": "activationTime", "time": "3"})
    paper.state("camera_fig.json", CAMERA)
    monkeypatch.setenv("FOURD_IGNORE_UI_STATE", "1")

    run = paper.run()

    assert run.code == 0, run.log
    (html_step, _), (png_step, _) = _image_figure(paper, screenshots, niederer_sim, field="Vm")
    assert html_step == png_step == 7
    assert read_figure_html(paper.figures / "fig.html").active_field == "Vm"
    assert run.lines("WARNING") == []
    assert screenshots.for_file("fig.png").camera_position == pytest.approx(CAMERA["position"])


def test_toggling_ignore_ui_state_rebuilds_the_figure(paper, screenshots, niederer_sim, monkeypatch):
    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", time="last"))
    paper.state("field_fig.json", {"time": "3"})
    assert paper.run().code == 0
    assert step_of(screenshots.for_file("fig.png").mesh["scalars"], niederer_sim, "Vm") == 3

    screenshots.reset()
    monkeypatch.setenv("FOURD_IGNORE_UI_STATE", "1")
    assert paper.run().code == 0
    assert step_of(screenshots.for_file("fig.png").mesh["scalars"], niederer_sim, "Vm") == 7


def test_saved_time_never_moves_a_timeseries_frame(paper, screenshots, niederer_sim):
    paper.write("main.qmd", shortcode("4d-timeseries", id="ts", field="Vm", times="0,2,4,last"))
    paper.state("field_ts-1.json", {"time": "7"})

    assert paper.run().code == 0

    manifest = json.loads((paper.figures / "ts.manifest.json").read_text())
    rendered = [step_of(screenshots.for_file(f"ts-{i}.png").mesh["scalars"], niederer_sim, "Vm") for i in range(4)]
    assert rendered == manifest["time_indices"] == [0, 2, 4, 7]
    assert step_of(read_figure_html(paper.figures / "ts-1.html").values_on_load(), niederer_sim, "Vm") == 2


def test_saved_camera_moves_the_png_camera(paper, screenshots):
    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm"))
    assert paper.run().code == 0
    default_position = screenshots.for_file("fig.png").camera_position

    screenshots.reset()
    paper.state("camera_fig.json", CAMERA)
    assert paper.run().code == 0

    position = screenshots.for_file("fig.png").camera_position
    assert position == pytest.approx(CAMERA["position"])
    assert position != pytest.approx(default_position)


# ── Caching ───────────────────────────────────────────────────────────────────


def _two_figure_paper(paper):
    """Two images, each on its own copy of the data so one source can change alone."""
    for name in ("a", "b"):
        shutil.copytree(NIEDERER_DIR, paper.root / "data" / name)
    paper.write("main.qmd",
                shortcode("4d-image", id="fig-a", src="data/a/niederer.vtk.series", field="Vm")
                + shortcode("4d-image", id="fig-b", src="data/b/niederer.vtk.series", field="Vm"))


def test_second_run_regenerates_nothing(paper, screenshots):
    _two_figure_paper(paper)
    assert paper.run().code == 0
    assert screenshots.renders == 4

    screenshots.reset()
    run = paper.run()

    assert run.code == 0
    assert screenshots.renders == 0, run.log


def test_changing_one_source_regenerates_only_that_figure(paper, screenshots):
    _two_figure_paper(paper)
    assert paper.run().code == 0

    screenshots.reset()
    os.utime(paper.root / "data" / "b" / "niederer.vtk.series")
    assert paper.run().code == 0

    assert [os.path.basename(shot.file) for shot in screenshots.shots] == ["fig-b.png"]
    assert screenshots.exports == 1


def test_saving_a_camera_regenerates_only_that_figure(paper, screenshots):
    _two_figure_paper(paper)
    assert paper.run().code == 0

    screenshots.reset()
    paper.state("camera_fig-a.json", CAMERA)
    assert paper.run().code == 0

    assert [os.path.basename(shot.file) for shot in screenshots.shots] == ["fig-a.png"]
    assert screenshots.exports == 1


def test_nothing_is_written_to_the_decimation_cache_without_decimation(paper):
    paper.write("main.qmd", shortcode("4d-timeseries", id="ts", field="Vm", times="0,3,7"))

    assert paper.run().code == 0

    cache = paper.root / ".cache" / "decimation"
    assert not cache.exists() or list(cache.iterdir()) == []


def test_one_decimation_cache_entry_serves_every_timestep(paper):
    paper.write("main.qmd", shortcode("4d-timeseries", id="ts", field="Vm", times="0,3,7", decimate="0.5"))

    assert paper.run().code == 0

    assert len(list((paper.root / ".cache" / "decimation").iterdir())) == 1


# ── Failure policy ────────────────────────────────────────────────────────────


def test_missing_source_fails_the_render_naming_the_figure(paper):
    paper.write("main.qmd", shortcode("4d-image", id="broken", src="data/nope.vtu", field="Vm")
                + shortcode("4d-graph", id="graph", src=str(GRAPH_JSON)))

    run = paper.run()

    assert run.code == 1
    errors = run.lines("ERROR")
    assert len(errors) == 1, run.log
    assert "'broken'" in errors[0] and "data/nope.vtu" in errors[0]
    # The other figure is still built, so one run reports every broken figure.
    assert "graph.png" in paper.produced()


def test_a_figure_whose_png_cannot_be_rendered_fails_the_render(paper, monkeypatch):
    import pyvista as pv

    paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm"))

    def no_screenshot(self, *args, **kwargs):
        raise RuntimeError("no OpenGL context")

    monkeypatch.setattr(pv.Plotter, "screenshot", no_screenshot)

    run = paper.run()

    assert run.code == 1
    assert any("'fig'" in line and "no OpenGL context" in line for line in run.lines("ERROR")), run.log


def test_a_reader_that_calls_sys_exit_is_reported_as_a_figure_failure(paper, monkeypatch):
    from fourdpapers.figures import view

    shutil.copytree(NIEDERER_DIR, paper.root / "data")
    paper.write("main.qmd", shortcode("4d-image", id="fig", src="data/niederer.vtk.series", field="Vm"))

    def exiting_open(path, *args, **kwargs):
        raise SystemExit(3)

    monkeypatch.setattr(view, "open_dataset", exiting_open)

    run = paper.run()

    assert run.code == 1
    assert any("'fig'" in line and "SystemExit" in line for line in run.lines("ERROR")), run.log
