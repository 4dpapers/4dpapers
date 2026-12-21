"""Quick Export in a browser: the view moved in the preview is the view the export opens on."""
from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.e2e

FIG_ID = "fig-niederer-vtk"
RENDER_TIMEOUT_MS = 300_000

# What a figure frame shows: the camera, the field and the source step of its timeline.
FIGURE_VIEW = """() => {
    const renderers = window.renderWindow.getRenderers();
    const renderer = renderers.find((r) => r.getActors().length) || renderers[0];
    const slider = document.querySelector('input[id^="cs-time-slider-"]');
    return {
        position: Array.from(renderer.getActiveCamera().getPosition()),
        field: document.querySelector('select[id^="cs-field-sel-"]').value,
        step: TIME_INDICES[Number(slider.value)],
    };
}"""
SET_SLIDER = "(slider, value) => { slider.value = value; slider.dispatchEvent(new Event('input', {bubbles: true})); }"


def saved(page, kind: str, key: str):
    """Wait for the POST that saves `key` to /<kind>/<figure>, as the page sends it."""
    return page.expect_response(
        lambda r: r.url.endswith(f"/{kind}/{FIG_ID}") and key in (r.request.post_data_json or {}),
        timeout=30_000,
    )


@pytest.fixture
def preview_page(browser, quick_server):
    context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        yield page
    finally:
        context.close()
    assert errors == [], f"uncaught page errors: {errors}"


def test_the_export_opens_on_the_camera_field_and_step_chosen_in_the_preview(
    preview_page, quick_server, browser, tmp_path
):
    page = preview_page
    page.goto(quick_server + "/quick.html", wait_until="load")
    page.wait_for_function("!document.querySelector('#btn-export').disabled", timeout=RENDER_TIMEOUT_MS)
    figure = page.frame_locator("#preview-iframe")
    canvas = figure.locator("canvas").first
    canvas.wait_for(state="visible", timeout=120_000)
    if not page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        pytest.skip("this browser has no WebGL, so the figure cannot be rotated")
    preview = canvas.element_handle().owner_frame()
    initial = preview.evaluate(FIGURE_VIEW)

    field = next(
        name for name in preview.evaluate("Array.from(document.querySelector('select[id^=\"cs-field-sel-\"]').options, o => o.value)")
        if name != initial["field"]
    )
    with saved(page, "field", "field"):
        figure.locator('select[id^="cs-field-sel-"]').select_option(field)

    slider = figure.locator('input[id^="cs-time-slider-"]')
    other = "0" if slider.input_value() != "0" else slider.get_attribute("max")
    with saved(page, "field", "time"):
        slider.evaluate(SET_SLIDER, other)

    box = canvas.bounding_box()
    start = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    with saved(page, "camera", "position"):
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(start[0] + 120, start[1] - 60, steps=8)
        # The figure sends at most one camera per 40 ms; the release must not fall inside that window.
        page.wait_for_timeout(150)
        page.mouse.up()

    chosen = preview.evaluate(FIGURE_VIEW)
    assert chosen["field"] == field and chosen["field"] != initial["field"]
    assert chosen["step"] != initial["step"]
    assert chosen["position"] != initial["position"]

    page.locator("#f-title").fill("Chosen view")
    with page.expect_download(timeout=RENDER_TIMEOUT_MS) as download:
        page.locator("#btn-export").click()
    exported = tmp_path / download.value.suggested_filename
    download.value.save_as(exported)

    context = browser.new_context(viewport={"width": 1400, "height": 900})
    standalone = context.new_page()
    errors: list[str] = []
    standalone.on("pageerror", lambda error: errors.append(str(error)))
    try:
        standalone.goto(exported.as_uri(), wait_until="load")
        exported_canvas = standalone.frame_locator("iframe[srcdoc]").locator("canvas").first
        exported_canvas.wait_for(state="visible", timeout=120_000)
        opened = exported_canvas.element_handle().owner_frame().evaluate(FIGURE_VIEW)
    finally:
        context.close()

    assert errors == []
    assert opened["field"] == chosen["field"]
    assert opened["step"] == chosen["step"]
    assert opened["position"] == pytest.approx(chosen["position"], rel=1e-3)


@pytest.mark.parametrize("stage", ["preview", "export"])
def test_a_reply_that_is_not_json_is_reported_in_words(preview_page, quick_server, stage):
    """A proxy in front of the server answers with an HTML error page; the page used to show a JSON parse error."""
    page = preview_page
    bad_gateway = {"status": 502, "content_type": "text/html", "body": "<html><body><h1>502 Bad Gateway</h1></body></html>"}
    if stage == "preview":
        page.route("**/api/quick-init", lambda route: route.fulfill(**bad_gateway))
    else:
        init = {"status": "ok", "fig_id": "fig-stub", "src": "stub", "field": "Vm", "fields": ["Vm"]}
        page.route("**/api/quick-init", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(init)))
        page.route("**/api/quick-export", lambda route: route.fulfill(**bad_gateway))
    page.goto(quick_server + "/quick.html", wait_until="load")

    if stage == "preview":
        message = page.locator("#preview-placeholder p")
    else:
        page.wait_for_function("!document.querySelector('#btn-export').disabled", timeout=30_000)
        page.locator("#btn-export").click()
        message = page.locator("#export-error")
    message.wait_for(state="visible", timeout=30_000)
    assert "not answer with JSON (HTTP 502" in message.inner_text()
