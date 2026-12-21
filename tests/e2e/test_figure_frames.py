"""Generated figures, opened in a real browser at the sizes papers show them."""
from __future__ import annotations

import io

import numpy as np
import pytest

from tests.fixtures.figures import shortcode


def _drawn_columns(png: bytes, top: int) -> tuple[int, int, int]:
    """(first, last) column holding anything but the white background, below `top`, and the width."""
    from PIL import Image

    image = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(int)[top:-4]
    ink = (np.abs(image - 255).sum(axis=2) > 60).any(axis=0)
    columns = np.flatnonzero(ink)
    assert columns.size, "nothing was drawn"
    return int(columns[0]), int(columns[-1]), image.shape[1]


@pytest.fixture
def timeseries_frame(paper):
    paper.write("main.qmd", shortcode("4d-timeseries", id="ts", field="Vm", times="0,last"))
    assert paper.run().code == 0
    # Frame 1 carries no colour bar and no axes widget: only the mesh is drawn.
    return paper.figures / "ts-1.html"


@pytest.mark.parametrize("size", [(200, 320), (420, 420)])
def test_a_figure_in_a_narrow_frame_keeps_the_whole_scene_in_view(browser, timeseries_frame, size):
    """A time-series strip shows each frame much narrower than the figure was
    framed for; the scene used to be cropped on both sides."""
    width, height = size
    page = browser.new_page(viewport={"width": width, "height": height})
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(timeseries_frame.as_uri(), wait_until="load")
        page.locator("canvas").first.wait_for()
        page.wait_for_timeout(1500)
        first, last, drawn_width = _drawn_columns(page.screenshot(), top=30)
    finally:
        page.close()
    assert errors == []
    assert first > 2 and last < drawn_width - 3, (first, last, drawn_width)


def test_a_figure_at_its_own_size_is_framed_as_before(browser, timeseries_frame):
    page = browser.new_page(viewport={"width": 900, "height": 600})
    try:
        page.goto(timeseries_frame.as_uri(), wait_until="load")
        page.locator("canvas").first.wait_for()
        page.wait_for_timeout(1500)
        first, last, width = _drawn_columns(page.screenshot(), top=30)
    finally:
        page.close()
    # The isometric view of the slab fills most of the width without touching the sides.
    assert 0 < first < width * 0.3 and width * 0.7 < last < width - 1


def _moving_slab(paper, n_steps: int = 4):
    """A slab that slides along x by one unit per step, coloured by x."""
    import json

    import pyvista as pv

    directory = paper.root / "data"
    directory.mkdir(parents=True, exist_ok=True)
    entries = []
    for step in range(n_steps):
        mesh = pv.Box(bounds=(step, step + 2, 0, 1, 0, 0.5), level=2).triangulate()
        mesh.point_data["x"] = mesh.points[:, 0].astype(np.float32)
        mesh.save(directory / f"slab_{step}.vtp")
        entries.append({"name": f"slab_{step}.vtp", "time": float(step)})
    (directory / "slab.vtp.series").write_text(json.dumps({"files": entries}))
    return "data/slab.vtp.series"


_ACTOR_BOUNDS = """() => {
  const rs = window.renderWindow.getRenderers();
  const r = rs.find(x => x.getActors().length) || rs[0];
  const input = r.getActors()[0].getMapper().getInputData();
  return input.getPoints().getBounds().map(v => Math.round(v * 1000) / 1000);
}"""


def test_a_moving_mesh_moves_in_the_live_figure(browser, paper):
    """A live figure used to recolour one fixed shape: a mesh that moves between
    steps stayed where it was on load (the PNG and the video were right)."""
    src = _moving_slab(paper)
    paper.write("main.qmd", shortcode("4d-image", id="moving", src=src, field="x", time="first"))
    run = paper.run()
    assert run.code == 0, run.log
    assert "moving mesh" in run.log

    page = browser.new_page(viewport={"width": 900, "height": 600})
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto((paper.figures / "moving.html").as_uri(), wait_until="load")
        page.locator("canvas").first.wait_for()
        page.wait_for_timeout(1500)
        first = page.evaluate(_ACTOR_BOUNDS)
        slider = page.locator('[id^="cs-time-slider-"]')
        slider.evaluate("(s) => { s.value = s.max; s.dispatchEvent(new Event('input')); }")
        page.wait_for_timeout(500)
        last = page.evaluate(_ACTOR_BOUNDS)
    finally:
        page.close()
    assert errors == []
    assert first[:2] == [0.0, 2.0]
    assert last[:2] == [3.0, 5.0]
    assert first[2:] == last[2:]
    from tests.fixtures.figures import read_figure_html

    assert len(read_figure_html(paper.figures / "moving.html").time_points) == 4


def test_a_fixed_mesh_embeds_no_positions(paper):
    """Only a moving mesh pays for positions in every frame."""
    paper.write("main.qmd", shortcode("4d-image", id="still", field="Vm"))
    run = paper.run()
    assert run.code == 0 and "moving mesh" not in run.log
    from tests.fixtures.figures import read_figure_html

    assert read_figure_html(paper.figures / "still.html").time_points == []


_BAR_TICKS = """() => {
  const actors = window.renderWindow.getRenderers().flatMap(r => r.getActors());
  const bar = actors.find(a => a.getClassName() === 'vtkScalarBarActor');
  const out = {};
  bar.getGenerateTicks()({
    getLastTickBounds: () => [-1.96e-15, 1.4762],
    setTicks: t => { out.ticks = t; }, setTickStrings: s => { out.labels = s; },
  });
  const corner = document.querySelector('[id^="cs-corner-"]').getBoundingClientRect();
  return {labels: out.labels, tickSize: bar.getTickTextStyle().fontSize, axisSize: bar.getAxisTextStyle().fontSize,
          axesWidgetTop: corner.top, axesWidgetBottom: corner.bottom, height: window.innerHeight};
}"""


@pytest.fixture
def timeseries_first_frame(paper):
    paper.write("main.qmd", shortcode("4d-timeseries", id="ts", field="Vm", times="0,last"))
    assert paper.run().code == 0
    # Frame 0 of a time series carries the colour bar.
    return paper.figures / "ts-0.html"


def _bar_in(browser, figure, width, height):
    page = browser.new_page(viewport={"width": width, "height": height})
    try:
        page.goto(figure.as_uri(), wait_until="load")
        page.locator("canvas").first.wait_for()
        page.wait_for_timeout(1500)
        return page.evaluate(_BAR_TICKS)
    finally:
        page.close()


def test_a_narrow_frame_gets_a_colour_bar_with_few_small_labels(browser, timeseries_first_frame):
    """In a time-series strip the eight labels of 0.0 to 1.4 ran into each other."""
    bar = _bar_in(browser, timeseries_first_frame, 200, 320)
    assert bar["labels"] == ["0", "1"]
    assert bar["tickSize"] <= 11 and bar["axisSize"] <= 13
    # The axes widget sat on the left end of the bar, over the first label.
    assert bar["axesWidgetBottom"] < bar["height"] / 2


def test_a_full_width_figure_keeps_the_default_colour_bar(browser, timeseries_first_frame):
    bar = _bar_in(browser, timeseries_first_frame, 900, 600)
    assert len(bar["labels"]) == 8 and bar["labels"][1] == "0.2"
    assert (bar["tickSize"], bar["axisSize"]) == (14, 18)
    assert bar["axesWidgetTop"] > bar["height"] / 2
