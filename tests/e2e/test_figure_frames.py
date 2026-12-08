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
