"""Browser tests of the dashboard against a real server and a real render.

Each test drives the page the way a user would. Only two things are faked,
both by intercepting requests, and each test that does so says why.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.e2e

RENDER_TIMEOUT_MS = 300_000
MOD = "ControlOrMeta"


def open_file(page, path: str) -> None:
    """Open a workspace file by clicking through the Explorer tree."""
    *folders, name = path.split("/")
    for folder in folders:
        row = page.locator(".file-tree-item.folder", has_text=folder).first
        if "expanded" not in (row.get_attribute("class") or ""):
            row.locator("span", has_text=folder).click()
    page.locator(".file-tree-item.file", has_text=name).click()
    page.locator(f'.tab.active[data-path="{path}"]').wait_for()


def type_at_end(page, text: str) -> None:
    page.locator(".CodeMirror").click()
    page.keyboard.press(f"{MOD}+End")
    page.keyboard.type(text)


def editor_text(page) -> str:
    return page.evaluate("window.FOURD.state.codeEditor.getValue()")


def status(page):
    return page.locator(".status-bar .status-left")


def wait_for_build(page, expected: str) -> None:
    """Wait for the running build to end, and fail with its log unless it ended as `expected`."""
    status(page).get_by_text(re.compile("ready|failed", re.I)).wait_for(timeout=RENDER_TIMEOUT_MS)
    outcome = status(page).inner_text()
    assert expected in outcome, f"{outcome}\n{page.locator('#build-log-output').inner_text()}"


def test_page_loads_from_the_server_alone(browser, server):
    """Everything the dashboard loads comes from its own server (it must work offline)."""
    context = browser.new_context()
    page = context.new_page()
    requested, errors, failed = [], [], []
    page.on("request", lambda request: requested.append(request.url))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("requestfailed", lambda request: failed.append(request.url))
    page.on("response", lambda response: failed.append(response.url) if response.status >= 400 else None)
    # The browser's own requests (the tab icon) are not reported as requests,
    # only as console errors when they fail.
    console = []
    page.on("console", lambda message: console.append(message.text) if message.type == "error" else None)

    page.goto(server + "/", wait_until="networkidle")
    page.locator(".file-tree-item.file", has_text="main.qmd").wait_for()
    page.wait_for_timeout(500)
    context.close()

    assert console == []

    origin = urlsplit(server).netloc
    assert {urlsplit(url).netloc for url in requested if not url.startswith("data:")} == {origin}
    assert failed == []
    assert errors == []


def test_icons_render_a_glyph(page):
    """Every icon on the page resolves to a rule in the vendored icon subset."""
    open_file(page, "main.qmd")
    blank = page.evaluate(
        """() => [...document.querySelectorAll('i[class*="ph-"]')]
            .filter(i => ['none', 'normal', '""'].includes(getComputedStyle(i, '::before').content))
            .map(i => i.className)"""
    )
    assert blank == []


def test_clicking_a_tab_shows_that_file_and_moves_the_highlight(page):
    open_file(page, "main.qmd")
    open_file(page, "sections/intro.qmd")
    assert "Intro text." in editor_text(page)

    page.locator('.tab[data-path="main.qmd"]').click()

    page.locator('.tab.active[data-path="main.qmd"]').wait_for()
    assert page.locator(".tab.active").count() == 1
    assert "Smoke paper" in editor_text(page)


def test_closing_the_active_tab_never_saves_one_file_into_another(page, workspace):
    intro_before = (workspace / "sections" / "intro.qmd").read_text()
    open_file(page, "main.qmd")
    type_at_end(page, "\nMAIN-EDIT")
    open_file(page, "sections/intro.qmd")
    type_at_end(page, "\nINTRO-EDIT")

    # Closing a tab with unsaved changes asks first; accept, discarding the intro edit.
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator('.tab[data-path="sections/intro.qmd"] button').click()
    page.locator('.tab.active[data-path="main.qmd"]').wait_for()
    assert "MAIN-EDIT" in editor_text(page)
    assert "INTRO-EDIT" not in editor_text(page)

    page.locator(".CodeMirror").click()
    page.keyboard.press(f"{MOD}+s")
    status(page).get_by_text("Saved main.qmd").wait_for()

    saved_main = (workspace / "main.qmd").read_text()
    assert "MAIN-EDIT" in saved_main and "INTRO-EDIT" not in saved_main
    assert (workspace / "sections" / "intro.qmd").read_text() == intro_before


def test_undo_does_not_bring_back_another_files_text(page):
    open_file(page, "main.qmd")
    open_file(page, "sections/intro.qmd")
    page.locator(".CodeMirror").click()
    page.keyboard.press(f"{MOD}+z")
    assert "Intro text." in editor_text(page)
    assert "Smoke paper" not in editor_text(page)


def test_declining_to_discard_keeps_the_tab_open(page):
    open_file(page, "sections/intro.qmd")
    type_at_end(page, "\nKEEP-ME")
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator('.tab[data-path="sections/intro.qmd"] button').click()
    assert page.locator('.tab.active[data-path="sections/intro.qmd"]').count() == 1
    assert "KEEP-ME" in editor_text(page)


def test_insert_file_uploads_and_appends_the_shortcode(page, workspace, tmp_path):
    upload = tmp_path / "e2e-notes.bib"
    upload.write_text("@article{a, title={T}}\n")
    open_file(page, "main.qmd")

    page.locator("#btn-insert-file").click()
    overlay = page.locator("#insert-file-overlay")
    overlay.locator('[data-role="picker"]').set_input_files(str(upload))

    overlay.locator('[data-role="status"]').get_by_text(re.compile("Inserted|Error")).wait_for()
    assert overlay.locator('[data-role="status"]').inner_text() == "Inserted ✓"
    assert "{{< include data/e2e-notes.bib >}}" in editor_text(page)
    assert (workspace / "data" / "e2e-notes.bib").read_text() == upload.read_text()


def test_insert_figure_appends_the_shortcode_and_shows_the_preview(page, tmp_path):
    """The Figure flow needs an OpenFOAM case, and the repository has none it
    may redistribute. The upload endpoints are therefore answered here with
    what the server returns for a case; the page code runs unmodified."""
    case = tmp_path / "cavity"
    case.mkdir()
    (case / "cavity.foam").write_text("")
    shortcode = '{{< 4d-image id="fig-cavity" src="data/cavity/cavity.foam" field="U" time="mid" >}}'
    uploads = []

    def upload_file(route):
        uploads.append(route.request.headers.get("x-rel-path"))
        route.fulfill(json={"status": "ok", "bytes": 0})

    page.route("**/upload/file", upload_file)
    page.route("**/upload/finish", lambda route: route.fulfill(json={
        "status": "ok", "shortcode": shortcode, "src": "data/cavity/cavity.foam",
        "fig_id": "fig-cavity", "log": [],
    }))
    open_file(page, "main.qmd")

    page.locator("#btn-insert-figure").click()
    overlay = page.locator("#insert-figure-overlay")
    overlay.locator('[data-role="picker"]').set_input_files(str(case))

    overlay.locator('[data-role="status"]').get_by_text(re.compile("Inserted|Error")).wait_for()
    assert overlay.locator('[data-role="status"]').inner_text() == "Inserted ✓ — rendered preview below"
    assert uploads == ["cavity%2Fcavity.foam"]
    assert editor_text(page).rstrip().endswith(shortcode)
    preview = overlay.locator('[data-role="preview"] img')
    assert preview.is_visible()
    assert "/state/figures/fig-cavity.png" in preview.get_attribute("src")


def test_inserting_without_an_open_file_is_refused_before_uploading(page, tmp_path):
    upload = tmp_path / "x.bib"
    upload.write_text("x")
    sent = []
    page.on("request", lambda request: sent.append(request.url) if "/upload/" in request.url else None)

    page.locator("#btn-insert-file").click()
    overlay = page.locator("#insert-file-overlay")
    overlay.locator('[data-role="picker"]').set_input_files(str(upload))

    overlay.locator('[data-role="status"]').get_by_text("Open a file in the editor first").wait_for()
    assert sent == []


def test_failed_export_resets_the_progress_bar_and_shows_the_error_as_text(page):
    """The export is answered with an error whose text is an XSS payload: a
    real render failure cannot be made to carry one."""
    payload = '<img src=x onerror="top.__pwned = 1"><script>top.__pwned = 1</script>boom'
    page.route("**/api/export", lambda route: route.fulfill(
        status=422, content_type="application/json",
        body=json.dumps({"error": payload, "log": "ERROR: render exploded", "exit_code": 1}),
    ))

    page.locator('[data-purpose="export-button"]').click()
    page.locator('[data-export="pdf"]').click()

    status(page).get_by_text("PDF export failed").wait_for()
    assert page.locator("#build-progress-label").inner_text() == "Failed"
    # The bar is cleared shortly after a build ends, whatever its outcome.
    page.locator("#build-progress-area").wait_for(state="hidden", timeout=5_000)
    assert not page.locator('[data-purpose="export-button"]').is_disabled()

    frame = page.frame_locator("#preview-iframe")
    assert frame.locator("p").first.inner_text() == payload
    assert frame.locator("img, script").count() == 0
    assert page.locator("#preview-iframe").get_attribute("sandbox") == ""
    assert page.evaluate("window.__pwned") is None

    # The details panel shows the server's message and the raw log tail.
    log = page.locator("#build-log-output").inner_text()
    assert payload in log and "ERROR: render exploded" in log


def test_export_that_cannot_reach_the_server_also_resets_the_progress_bar(page):
    """A dropped connection, simulated by aborting the request."""
    page.route("**/api/export-with-template", lambda route: route.abort())

    page.locator('[data-purpose="export-button"]').click()
    page.locator('[data-export="html"]').click()

    status(page).get_by_text("HTML export failed").wait_for()
    page.locator("#build-progress-area").wait_for(state="hidden", timeout=5_000)
    assert not page.locator('[data-purpose="export-button"]').is_disabled()


# Quarto rejects this front matter, so compiling it fails without rendering anything.
BROKEN_QMD = """---
title: "Broken paper
format: [html
---

Body.
"""


def test_failed_compile_reports_the_error_and_resets_the_progress_bar(page, workspace):
    """A real failure: Quarto cannot parse the paper's front matter."""
    broken = workspace / "broken.qmd"
    broken.write_text(BROKEN_QMD)
    try:
        page.locator('[data-activity="papers"]').click()
        page.locator(".paper-item", has_text="broken.qmd").click()
        page.locator('[data-purpose="compile-button"]').click()
        wait_for_build(page, "Build failed")
    finally:
        # Quarto reads every document of a project, so the file would break later renders.
        broken.unlink()

    page.locator("#build-progress-area").wait_for(state="hidden", timeout=5_000)
    assert page.locator("#build-log-panel").is_visible()
    # The actual error, not only the abridged progress summary.
    assert "YAMLException" in page.locator("#build-log-output").inner_text()
    assert not page.locator('[data-purpose="compile-button"]').is_disabled()
    assert page.locator('[data-purpose="compile-button"]').inner_text().strip() == "Compile"


def test_compile_shows_the_figure_and_a_camera_move_is_saved_and_invalidates_the_paper_view(page, workspace):
    """The whole loop on real output: render, interact with the vtk.js figure,
    save its camera through the relay, and rebuild the static view from it."""
    open_file(page, "main.qmd")
    page.locator('[data-purpose="compile-button"]').click()
    wait_for_build(page, "Interactive preview ready")

    paper = page.frame_locator("#preview-iframe")
    # The caption contains markup characters; they must arrive as text.
    assert paper.locator("figcaption").inner_text() == "Slab <b>caption</b>"
    figure = paper.frame_locator('iframe[data-fourd-fig="fig-slab"]')
    canvas = figure.locator("canvas").first
    canvas.wait_for(state="visible", timeout=120_000)

    if not page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        pytest.skip("this browser has no WebGL, so the figure cannot be rotated")

    box = canvas.bounding_box()
    start = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    with page.expect_response(lambda r: "/camera/fig-slab" in r.url, timeout=30_000) as saved:
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(start[0] + 80, start[1] - 40, steps=8)
        page.mouse.up()
    assert saved.value.request.method == "POST"
    assert saved.value.status == 200
    camera = json.loads((workspace / "state" / "camera_fig-slab.json").read_text())
    assert set(camera) >= {"position", "focal_point", "view_up"}

    # The dashboard heard about it, so the paper view is rebuilt rather than reused.
    page.wait_for_function("window.FOURD.state.figureStateRevision > 0")
    with page.expect_request(lambda r: r.url.endswith("/api/compile"), timeout=10_000) as rebuild:
        page.locator("#view-mode-pdf").click()
    assert rebuild.value.post_data_json["format"] == "paperview"
    wait_for_build(page, "Paper preview ready")
    static = page.frame_locator("#preview-iframe")
    assert static.locator("iframe").count() == 0
    assert "/state/figures/fig-slab.png" in static.locator("figure.fourd-figure img").get_attribute("src")


def test_switching_view_during_a_compile_files_the_result_under_the_mode_that_built_it(page):
    """Compile responses are held back here so the view can be switched while
    one is in flight; the canned bodies are what the server sends on success."""
    pending = []
    page.route("**/api/compile", lambda route: pending.append(route))
    # An unsaved edit, so no preview already on disk can stand in for a build.
    open_file(page, "main.qmd")
    type_at_end(page, "\nedit")

    page.locator('[data-purpose="compile-button"]').click()
    page.wait_for_function("window.FOURD.state.isBuilding")
    page.locator("#view-mode-pdf").click()
    assert len(pending) == 1
    assert pending[0].request.post_data_json["format"] == "interactive"

    pending[0].fulfill(json={"status": "success", "filename": "main.html", "format": "interactive", "log": ""})

    # The interactive result is cached as interactive, and since the user is
    # now looking at the paper view, that is built next.
    page.wait_for_function("window.FOURD.state.buildCache.interactive !== null")
    cache = page.evaluate("window.FOURD.state.buildCache")
    assert cache["interactive"]["filename"] == "main.html"
    assert cache["pdf"] is None
    page.wait_for_function("window.FOURD.state.isBuilding")
    assert [route.request.post_data_json["format"] for route in pending] == ["interactive", "paperview"]

    pending[1].fulfill(json={
        "status": "success", "filename": "main-paperview.html", "format": "paperview", "log": "",
    })
    status(page).get_by_text("Paper preview ready").wait_for()
    cache = page.evaluate("window.FOURD.state.buildCache")
    assert cache["pdf"]["filename"] == "main-paperview.html"
    # A paper-view build regenerates figure assets, so the interactive preview is rebuilt on return.
    assert cache["interactive"] is None


def test_compile_sends_only_unsaved_buffers(page):
    """An open but untouched file is not written back: it may have changed on disk."""
    sent = []

    def answer(route):
        sent.append(route.request.post_data_json)
        route.fulfill(json={"status": "success", "filename": "main.html", "format": "interactive", "log": ""})

    page.route("**/api/compile", answer)
    open_file(page, "main.qmd")
    open_file(page, "sections/intro.qmd")
    type_at_end(page, "\nEDITED")

    page.locator('[data-purpose="compile-button"]').click()
    status(page).get_by_text("Interactive preview ready").wait_for()

    assert list(sent[0]["files"]) == ["sections/intro.qmd"]
    assert sent[0]["files"]["sections/intro.qmd"].endswith("EDITED")
    # The server wrote it, so the tab is clean again.
    assert page.locator('.tab[data-path="sections/intro.qmd"]').inner_text().strip() == "intro.qmd"


def test_stored_api_key_is_attached_from_the_very_first_request(browser, server):
    """auth.js wraps fetch before any other script runs, so even the file-tree
    request made at startup carries the key."""
    context = browser.new_context()
    context.add_init_script(
        "if (window === window.top) localStorage.setItem('4dpapers_api_key', 'e2e-key')")
    page = context.new_page()
    api_headers = []
    page.on("request", lambda r: api_headers.append(r.headers.get("x-api-key")) if "/api/" in r.url else None)

    page.goto(server + "/", wait_until="networkidle")
    cookies = {cookie["name"]: cookie["value"] for cookie in context.cookies()}
    context.close()

    assert api_headers and set(api_headers) == {"e2e-key"}
    assert cookies.get("fourd_api_key") == "e2e-key"


def test_corrupt_stored_settings_do_not_break_startup(browser, server):
    context = browser.new_context()
    # Init scripts also run in the sandboxed placeholder frame, which has no storage.
    context.add_init_script(
        "if (window === window.top) {"
        "localStorage.setItem('4dpaper_ai_config', '{not json');"
        "localStorage.setItem('4dpapers_build_samples', 'nonsense');"
        "}"
    )
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    page.goto(server + "/", wait_until="networkidle")
    page.locator(".file-tree-item.file", has_text="main.qmd").wait_for()
    page.locator('[data-activity="chat"]').click()
    page.locator("#chatInput").fill("hello")
    context.close()

    assert errors == []


def test_exported_html_is_downloaded_and_works_without_the_server(page, browser, workspace, tmp_path):
    """Export through the UI, then open the file from disk: the figure renders
    and interacting with it makes no network request at all."""
    page.locator('[data-purpose="export-button"]').click()
    with page.expect_download(timeout=RENDER_TIMEOUT_MS) as download_info:
        page.locator('[data-export="html"]').click()
    exported = tmp_path / download_info.value.suggested_filename
    download_info.value.save_as(exported)
    wait_for_build(page, "HTML export ready")
    page.locator("#build-progress-area").wait_for(state="hidden", timeout=5_000)
    assert exported.name == "main-academic.html"
    # The export embeds the figures but still links Quarto's own JS and CSS
    # (main_files/libs) unless the paper sets embed-resources, so those are
    # put beside the file here. This test is about the figures and the relay.
    (tmp_path / "main_files").symlink_to(workspace / "_output" / "main_files")

    context = browser.new_context(viewport={"width": 1200, "height": 900})
    standalone = context.new_page()
    errors, network = [], []
    standalone.on("pageerror", lambda error: errors.append(str(error)))
    standalone.on("request", lambda r: network.append(r.url) if r.url.startswith("http") else None)
    standalone.goto(exported.as_uri(), wait_until="load")

    canvas = standalone.frame_locator('iframe[data-fourd-fig="fig-slab"]').locator("canvas").first
    canvas.wait_for(state="visible", timeout=120_000)
    if standalone.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        figure_frame = canvas.element_handle().owner_frame()
        figure_frame.evaluate(
            """() => {
                window.__acks = [];
                window.addEventListener('message', (event) => {
                    if (event.data && event.data.type === '4dpaper-camera-ack') window.__acks.push(event.data.status);
                });
            }"""
        )
        box = canvas.bounding_box()
        start = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        standalone.mouse.move(*start)
        standalone.mouse.down()
        standalone.mouse.move(start[0] + 60, start[1] - 30, steps=6)
        standalone.mouse.up()
        # With no backend the relay still acknowledges the camera, so the
        # figure's "Saving camera" badge clears.
        figure_frame.wait_for_function("window.__acks.length > 0", timeout=10_000)
        assert figure_frame.evaluate("window.__acks[0]") == "ok"
    context.close()

    assert network == []
    assert errors == []


def test_project_configuration_opens_read_only(page, workspace):
    """The server refuses to write _quarto*.yml, so the editor does not let it be edited."""
    before = (workspace / "_quarto.yml").read_text()
    open_file(page, "_quarto.yml")

    assert page.locator(".tab.active").inner_text().strip() == "_quarto.yml (read-only)"
    status(page).get_by_text("_quarto.yml is read-only").wait_for()
    type_at_end(page, "\nnot: allowed")
    assert editor_text(page) == before

    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    page.keyboard.press(f"{MOD}+s")
    page.wait_for_timeout(300)
    assert sent == []


def test_a_file_the_server_will_not_write_becomes_read_only_and_stops_blocking_builds(page):
    """The refusal is the server's real answer for a protected file, replayed
    here for an ordinary one: which files are protected is the server's call."""
    def answer(route):
        if route.request.method == "POST":
            route.fulfill(status=403, json={"error": "Write denied for 'sections/intro.qmd'"})
        else:
            route.continue_()

    page.route("**/api/file*", answer)
    compiles = []

    def compile_ok(route):
        compiles.append(route.request.post_data_json)
        route.fulfill(json={"status": "success", "filename": "main.html", "format": "interactive", "log": ""})

    page.route("**/api/compile", compile_ok)
    open_file(page, "sections/intro.qmd")
    type_at_end(page, "\nEDIT")

    page.keyboard.press(f"{MOD}+s")

    status(page).get_by_text("intro.qmd is read-only and was not saved").wait_for()
    assert "(read-only)" in page.locator(".tab.active").inner_text()
    type_at_end(page, "\nMORE")
    assert "MORE" not in editor_text(page)

    page.locator('[data-purpose="compile-button"]').click()
    status(page).get_by_text("Interactive preview ready").wait_for()
    assert compiles[0]["files"] == {}


def test_insert_asks_before_replacing_existing_data(page, tmp_path):
    """The conflict answer is the server's 409 for data that already exists,
    replayed here so the test does not depend on what earlier tests uploaded."""
    upload = tmp_path / "refs.bib"
    upload.write_text("@article{a}\n")
    finishes = []

    def finish(route):
        body = route.request.post_data_json
        finishes.append(body)
        if not body["replace"]:
            route.fulfill(status=409, json={
                "error": 'data/refs.bib already exists. Resend with "replace": true to overwrite.',
                "conflicts": ["data/refs.bib"],
            })
        else:
            route.fulfill(json={"status": "ok", "shortcode": "{{< include data/refs.bib >}}", "files": ["data/refs.bib"]})

    page.route("**/upload/file", lambda route: route.fulfill(json={"status": "ok", "bytes": 12}))
    page.route("**/upload/finish", finish)
    open_file(page, "main.qmd")
    asked = []

    def accept(dialog):
        asked.append(dialog.message)
        dialog.accept()

    page.once("dialog", accept)
    page.locator("#btn-insert-file").click()
    overlay = page.locator("#insert-file-overlay")
    overlay.locator('[data-role="picker"]').set_input_files(str(upload))

    overlay.locator('[data-role="status"]').get_by_text(re.compile("Inserted|Error")).wait_for()
    assert overlay.locator('[data-role="status"]').inner_text() == "Inserted ✓"
    assert len(asked) == 1 and "data/refs.bib" in asked[0]
    assert [body["replace"] for body in finishes] == [False, True]
    assert finishes[0]["upload_id"] == finishes[1]["upload_id"]
    assert editor_text(page).rstrip().endswith("{{< include data/refs.bib >}}")
