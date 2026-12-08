"""Run every shortcode handler in shortcodes.lua and check what it emits.

The handlers are executed by tests/lua/harness.lua under `quarto pandoc lua`,
which provides the real pandoc Lua API. Each case is one document; the same
cases run in the four output modes, against a workspace where every figure
has been generated and against one where none has.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FILTER = REPO / "_extensions" / "4dpaper" / "shortcodes.lua"
RELAY = REPO / "_extensions" / "4dpaper" / "assets" / "relay.js"
HARNESS = REPO / "tests" / "lua" / "harness.lua"

# mode -> (pandoc writer, environment the dashboard sets for that render)
MODES = {
    "export": ("html", {}),
    "app": ("html", {"FOURD_APP_MODE": "1"}),
    "paperview": ("html", {"FOURD_PAPER_VIEW": "1"}),
    "latex": ("latex", {}),
}
HTML_MODES = ("export", "app", "paperview")
INTERACTIVE_MODES = ("export", "app")

HOSTILE_CAPTION = 'Vm <b>bold</b> & "quoted" 50% a_b'
HOSTILE_ID = '"><script>alert(1)</script>'

PANEL_SUBFIGURES = {
    "src1": "a.vtu", "id1": "sub-1", "field1": "U",
    "src2": "b.vtu", "id2": "sub-2", "field2": "U",
}

CASES = {
    "image": [("4d-image", {"id": "fig-a", "src": "a.vtu", "caption": HOSTILE_CAPTION})],
    "image_no_caption": [("4d-image", {"id": "fig-a", "src": "a.vtu"})],
    "image_height": [("4d-image", {"id": "fig-a", "src": "a.vtu", "height": "420px"})],
    "image_bad_height": [("4d-image", {"id": "fig-a", "src": "a.vtu", "height": '1px" onload="x'})],
    "multi_image": [("4d-multi-image", {"id": "fig-a", "src1": "a.vtu", "src2": "b.vtu"})],
    "graph": [("4d-graph", {"id": "graph-a", "src": "g.json", "caption": HOSTILE_CAPTION})],
    "video": [("4d-video", {"id": "vid-a", "src": "a.vtu", "caption": HOSTILE_CAPTION})],
    "panel_independent": [
        ("4d-panel", {"id": "panel-k", "layout": "2x1", "caption": HOSTILE_CAPTION, **PANEL_SUBFIGURES}),
    ],
    "panel_sync": [
        ("4d-panel", {"id": "panel-k", "layout": "2x1", "camera": "sync",
                      "caption": HOSTILE_CAPTION, **PANEL_SUBFIGURES}),
    ],
    "panel_no_caption": [("4d-panel", {"id": "panel-k", "layout": "2x1", **PANEL_SUBFIGURES})],
    "panel_missing_sub_id": [
        ("4d-panel", {"id": "panel-d", "layout": "2x1", "src1": "a.vtu", "id1": "sub-1", "src2": "b.vtu"}),
    ],
    "panel_from_manifest": [
        ("4d-panel", {"id": "panel-m", "src1": "a.vtu", "id1": "m-1", "src2": "b.vtu", "id2": "m-2"}),
    ],
    "panel_editor_snippet": [("4d-panel", {"id": "panel-"})],
    "timeseries": [("4d-timeseries", {"id": "ts-x", "src": "a.vtu", "caption": HOSTILE_CAPTION})],
    "timeseries_no_caption": [("4d-timeseries", {"id": "ts-x", "src": "a.vtu"})],
    "subimages": [
        ("4d-subimages", {"id": "imgs", "caption": HOSTILE_CAPTION,
                          "src1": "img/a.png", "cap1": "left <i>&",
                          "src2": "img/b 2_x.png", "alt2": 'alt "2"'}),
    ],
    "subimages_bare": [("4d-subimages", {"src1": "img/a.png", "src2": "img/b 2_x.png"})],
    "graph_panel": [
        ("4d-graph-panel", {"id": "gp", "caption": HOSTILE_CAPTION,
                            "src1": "a.json", "id1": "g1", "cap1": "first <i>&",
                            "src2": "b.json", "id2": "g2"}),
    ],
    "graph_panel_missing_sub_id": [
        ("4d-graph-panel", {"id": "gp", "src1": "a.json", "id1": "g1", "src2": "b.json"}),
    ],
    "graph_panel_six_in_2x2": [
        ("4d-graph-panel", {"id": "gg", "layout": "2x2",
                            **{f"src{n}": f"{n}.json" for n in range(1, 7)},
                            **{f"id{n}": f"gg-{n}" for n in range(1, 7)}}),
    ],
    "shown_in_code": [
        ("4d-image", {"caption": "A caption", "src": "data/a.vtu", "id": "fig-a"}, "in code"),
        ("4d-panel", {"id2": "b", "src2": "b.vtu", "camera": "sync", "id1": "a", "src1": "a.vtu",
                      "layout": "2x1", "id": "p"}, "in code"),
    ],
    "document": [
        ("4d-image", {"id": "fig-a", "src": "a.vtu"}),
        ("4d-graph", {"id": "graph-a", "src": "g.json"}),
        ("4d-panel", {"id": "panel-k", "layout": "2x1", "camera": "sync", **PANEL_SUBFIGURES}),
        ("4d-timeseries", {"id": "ts-x", "src": "a.vtu"}),
    ],
    **{
        f"missing_id__{name}": [(name, {"src": "a.vtu", "src1": "a.vtu"})]
        for name in ("4d-image", "4d-multi-image", "4d-graph", "4d-video",
                     "4d-panel", "4d-timeseries", "4d-graph-panel")
    },
    **{
        f"hostile_id__{name}": [(name, {"id": HOSTILE_ID, "src": "a.vtu", "src1": "a.vtu",
                                         "id1": HOSTILE_ID, "caption": "c"})]
        for name in ("4d-image", "4d-multi-image", "4d-graph", "4d-video", "4d-panel",
                     "4d-timeseries", "4d-graph-panel", "4d-subimages")
    },
}

FIGURE_HTML = '<html><body><div style="height: 480px"></div></body></html>'
RENDERED_IDS = [
    "fig-a", "graph-a", "sub-1", "sub-2", "m-1", "m-2",
    "ts-x-frame-0", "ts-x-frame-1", "ts-x-frame-2", "g1", "g2",
    *[f"gg-{n}" for n in range(1, 7)],
]


def _populate(workspace: Path) -> None:
    """Write what the pre-render hook leaves behind for the ids CASES uses."""
    figures = workspace / "state" / "figures"
    for fig_id in RENDERED_IDS:
        (figures / f"{fig_id}.html").write_text(FIGURE_HTML)
        (figures / f"{fig_id}.png").write_bytes(b"png")
    (figures / "fig-a.pdf").write_bytes(b"pdf")
    (figures / "vid-a-video.html").write_text("<html><body><video></video></body></html>")
    (figures / "vid-a-frame.png").write_bytes(b"png")
    (figures / "vid-a-preview.html").write_text(FIGURE_HTML)
    (figures / "panel-m.manifest.json").write_text(json.dumps({
        "subfigures": ["m-1", "m-2"], "layout": "2x1", "height": "420px", "camera_mode": "sync",
    }))
    # What the hook records about a rendered panel: each sub-figure embeds three steps.
    (figures / "panel-k.meta.json").write_text(json.dumps({
        "fingerprint": "x",
        "shows": {"subfigures": {
            "sub-1": {"field": "U", "step": 0, "steps": [0, 1, 2]},
            "sub-2": {"field": "U", "step": 2, "steps": [0, 1, 2]},
        }},
    }))
    (figures / "ts-x.manifest.json").write_text(json.dumps({
        "id": "ts-x", "subfigures": ["ts-x-frame-0", "ts-x-frame-1", "ts-x-frame-2"],
        "layout": "3x1", "caption": "", "time_indices": [0, 2, 4],
    }))
    (workspace / "img").mkdir()
    (workspace / "img" / "a.png").write_bytes(b"png")
    (workspace / "img" / "b 2_x.png").write_bytes(b"png")


def run_harness(workspace: Path, mode: str, cases: dict, filter_path: Path = FILTER) -> dict:
    quarto = shutil.which("quarto")
    assert quarto, "quarto is required to run the Lua shortcode tests (it provides the pandoc Lua API)"
    writer, mode_env = MODES[mode]
    cases_file = workspace / f"cases-{mode}.json"
    cases_file.write_text(json.dumps([
        {"name": name, "calls": [
            {"shortcode": call[0], "kwargs": call[1], "in_code": len(call) > 2 and call[2] == "in code"}
            for call in calls
        ]}
        for name, calls in cases.items()
    ]))
    env = {k: v for k, v in os.environ.items() if k not in ("FOURD_APP_MODE", "FOURD_PAPER_VIEW")}
    env.update(mode_env)
    proc = subprocess.run(
        [quarto, "pandoc", "lua", str(HARNESS), str(filter_path), writer, str(cases_file)],
        cwd=workspace, env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, f"harness failed:\n{proc.stderr}"
    return {result["name"]: result for result in json.loads(proc.stdout)}


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    """{(mode, 'rendered' | 'unrendered'): {case name: harness result}}"""
    out = {}
    for presence in ("rendered", "unrendered"):
        workspace = tmp_path_factory.mktemp(presence)
        (workspace / "state" / "figures").mkdir(parents=True)
        if presence == "rendered":
            _populate(workspace)
        for mode in MODES:
            out[(mode, presence)] = run_harness(workspace, mode, CASES)
    return out


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


def tags(html: str, name: str) -> list[dict]:
    parser = _Tags()
    parser.feed(html)
    return [attrs for tag, attrs in parser.tags if tag == name]


def visible_text(html: str) -> str:
    parser = _Tags()
    parser.feed(html)
    return "".join(parser.text)


def output(results, mode, case, presence="rendered") -> str:
    result = results[(mode, presence)][case]
    assert result["ok"], f"{case} [{mode}, {presence}] raised: {result.get('error')}"
    return result["output"]


def latex(results, case, presence="rendered") -> str:
    """LaTeX for a case with pandoc's line wrapping undone."""
    return " ".join(output(results, "latex", case, presence).split())


@pytest.mark.parametrize("presence", ["rendered", "unrendered"])
@pytest.mark.parametrize("mode", list(MODES))
def test_no_handler_raises(results, mode, presence):
    failures = {
        name: result["error"]
        for name, result in results[(mode, presence)].items()
        if not result["ok"]
    }
    assert failures == {}


@pytest.mark.parametrize("case", ["image", "graph"])
def test_export_embeds_an_injection_placeholder(results, case):
    fig_id = CASES[case][0][1]["id"]
    (iframe,) = tags(output(results, "export", case), "iframe")
    assert iframe["data-fourd-inject"] == f"state/figures/{fig_id}.html"
    assert iframe["data-fourd-fig"] == fig_id
    assert "src" not in iframe


@pytest.mark.parametrize("case", ["image", "graph"])
def test_app_mode_references_the_served_figure_with_a_content_version(results, case):
    fig_id = CASES[case][0][1]["id"]
    (iframe,) = tags(output(results, "app", case), "iframe")
    path, _, version = iframe["src"].partition("?v=")
    assert path == f"/state/figures/{fig_id}.html"
    assert len(version) == 12 and version != "missing"
    assert iframe["data-fourd-fig"] == fig_id
    assert "data-fourd-inject" not in iframe


@pytest.mark.parametrize("case", ["image", "graph"])
def test_iframe_height_does_not_depend_on_what_the_figure_file_contains(results, case):
    """The filter used to take the first `height:<n>px` in the figure's HTML,
    which for a graph is a rule of plotly's own stylesheet (29px)."""
    assert "height: 480px" in FIGURE_HTML
    (iframe,) = tags(output(results, "export", case), "iframe")
    assert iframe["height"] == "600px"


def test_iframe_height_attribute_wins(results):
    (iframe,) = tags(output(results, "export", "image_height"), "iframe")
    assert iframe["height"] == "420px"


def test_invalid_height_is_ignored(results):
    (iframe,) = tags(output(results, "export", "image_bad_height"), "iframe")
    assert iframe["height"] == "600px"
    assert "onload" not in iframe


CAPTIONED = ["image", "graph", "video", "panel_independent", "panel_sync",
             "timeseries", "subimages", "graph_panel"]


@pytest.mark.parametrize("presence", ["rendered", "unrendered"])
@pytest.mark.parametrize("mode", HTML_MODES)
@pytest.mark.parametrize("case", CAPTIONED)
def test_caption_is_text_in_html(results, mode, case, presence):
    html = output(results, mode, case, presence)
    assert tags(html, "b") == []
    captions = [chunk.split("</figcaption>")[0] for chunk in html.split("<figcaption")[1:]]
    if presence == "rendered":
        assert len(captions) == 1
    for caption in captions:
        assert HOSTILE_CAPTION in visible_text("<figcaption" + caption)


@pytest.mark.parametrize("case", ["subimages", "graph_panel"])
def test_sub_captions_and_alt_text_are_escaped(results, case):
    html = output(results, "paperview", case)
    assert tags(html, "i") == []
    assert "<i>&" in visible_text(html)


@pytest.mark.parametrize("presence", ["rendered", "unrendered"])
@pytest.mark.parametrize("mode", list(MODES))
def test_a_hostile_id_never_reaches_the_output_as_markup(results, mode, presence):
    for name, result in results[(mode, presence)].items():
        if not name.startswith("hostile_id__"):
            continue
        assert result["ok"], result.get("error")
        assert "<script>alert" not in result["output"], name
        assert "alert(1)" not in result["output"], name


@pytest.mark.parametrize("mode", list(MODES))
def test_missing_id_is_reported_not_rendered(results, mode):
    for name, result in results[(mode, "rendered")].items():
        if not name.startswith("missing_id__"):
            continue
        assert result["ok"], result.get("error")
        assert "missing required attribute id" in result["output"], name
        assert "iframe" not in result["output"], name


@pytest.mark.parametrize("mode", INTERACTIVE_MODES)
def test_relay_is_inlined_once_per_document(results, mode):
    html = output(results, mode, "document")
    relay = RELAY.read_text()
    assert html.count(relay) == 1
    assert html.count("<script>") == 1
    assert len(tags(html, "iframe")) == 7


@pytest.mark.parametrize("case", ["image", "graph", "video", "panel_independent",
                                  "panel_sync", "timeseries", "graph_panel"])
@pytest.mark.parametrize("mode", INTERACTIVE_MODES)
def test_every_interactive_figure_brings_the_relay(results, mode, case):
    assert RELAY.read_text() in output(results, mode, case)


@pytest.mark.parametrize("case", list(CASES))
def test_paper_view_is_static(results, case):
    html = output(results, "paperview", case)
    assert tags(html, "iframe") == []
    assert tags(html, "script") == []


def test_default_panel_is_independent(results):
    """The form the editor snippet and the docs produce: no camera attribute."""
    html = output(results, "export", "panel_independent")
    frames = tags(html, "iframe")
    assert [f["data-fourd-fig"] for f in frames] == ["sub-1", "sub-2"]
    assert all("data-panel" not in f for f in frames)
    assert [d for d in tags(html, "div") if "data-fourd-panel" in d] == []


def test_sync_panel_shares_a_camera_and_has_a_toolbar(results):
    html = output(results, "app", "panel_sync")
    frames = tags(html, "iframe")
    assert [f["data-fourd-fig"] for f in frames] == ["sub-1", "sub-2"]
    assert [f["data-panel"] for f in frames] == ["panel-k", "panel-k"]
    (toolbar,) = [d for d in tags(html, "div") if "data-fourd-panel" in d]
    assert toolbar["data-fourd-panel"] == "panel-k"
    # panel-k.meta.json says each sub-figure embeds three timesteps, so the panel can play them.
    assert toolbar["data-frame-count"] == "3"
    assert {b.get("class") for b in tags(html, "button")} == {"plb-play", "plb-lock"}


def test_panel_height_defaults_to_800px(results):
    grid = [d for d in tags(output(results, "export", "panel_no_caption"), "div")
            if "grid-template-columns" in d.get("style", "")]
    assert "height:800px;" in grid[0]["style"]


@pytest.mark.parametrize("mode", list(MODES))
def test_panel_sub_figure_without_an_id_is_reported_and_the_rest_is_shown(results, mode):
    """The hook skips a srcN that has no idN, so there is no file to embed for it."""
    out = output(results, mode, "panel_missing_sub_id")
    text = " ".join(out.split()) if mode == "latex" else " ".join(visible_text(out).split())
    assert "4d-panel: every srcN needs an idN" in text
    assert "missing or invalid: id2" in text
    if mode in INTERACTIVE_MODES:
        assert [f["data-fourd-fig"] for f in tags(out, "iframe")] == ["sub-1"]
    elif mode == "paperview":
        assert [i["src"] for i in tags(out, "img")] == ["/state/figures/sub-1.png"]
    else:
        assert "{state/figures/sub-1.png}" in out


def test_graph_panel_sub_figure_without_an_id_is_reported(results):
    html = output(results, "export", "graph_panel_missing_sub_id")
    assert "4d-graph-panel: every srcN needs an idN" in visible_text(html)
    assert [f["data-fourd-fig"] for f in tags(html, "iframe")] == ["g1"]


def test_a_shortcode_shown_inside_code_is_left_as_code(results):
    """Quarto runs shortcodes inside code blocks too; documentation that shows
    how to write a figure must come out as the shortcode, not as a figure."""
    for mode in MODES:
        out = output(results, mode, "shown_in_code")
        assert "iframe" not in out and "includegraphics" not in out and "fourd-notice" not in out
    text = visible_text(output(results, "export", "shown_in_code"))
    assert '{{< 4d-image id="fig-a" src="data/a.vtu" caption="A caption" >}}' in text
    assert ('{{< 4d-panel id="p" layout="2x1" camera="sync" '
            'src1="a.vtu" id1="a" src2="b.vtu" id2="b" >}}') in text


def test_panel_prefers_the_manifest_the_generator_wrote(results):
    html = output(results, "export", "panel_from_manifest")
    assert [f["data-fourd-fig"] for f in tags(html, "iframe")] == ["m-1", "m-2"]
    grid = [d for d in tags(html, "div") if "grid-template-columns" in d.get("style", "")]
    assert "repeat(2,1fr)" in grid[0]["style"]


def test_panel_with_no_sub_figures_says_what_to_add(results):
    for mode in INTERACTIVE_MODES:
        html = output(results, mode, "panel_editor_snippet")
        assert "4d-panel: provide src1/id1, src2/id2, ..." in html
        assert tags(html, "iframe") == []


def test_timeseries_frames_come_from_the_manifest_and_sync_cameras_only(results):
    html = output(results, "app", "timeseries")
    frames = tags(html, "iframe")
    assert [f["data-fourd-fig"] for f in frames] == ["ts-x-frame-0", "ts-x-frame-1", "ts-x-frame-2"]
    assert {f["data-panel"] for f in frames} == {"ts-x"}
    (toolbar,) = [d for d in tags(html, "div") if "data-fourd-panel" in d]
    assert "data-frame-count" not in toolbar
    assert [b.get("class") for b in tags(html, "button")] == ["plb-lock"]


def test_video_gets_a_camera_button_only_where_the_camera_can_be_saved(results):
    app = output(results, "app", "video")
    (button,) = tags(app, "button")
    assert button["data-fourd-camera-preview"] == "vid-a"
    assert button["data-fourd-preview-src"].startswith("/state/figures/vid-a-preview.html?v=")
    assert "onclick" not in button
    (frame,) = tags(app, "iframe")
    assert frame["src"].startswith("/state/figures/vid-a-video.html?v=")

    export = output(results, "export", "video")
    assert tags(export, "button") == []
    assert tags(export, "iframe")[0]["data-fourd-inject"] == "state/figures/vid-a-video.html"


@pytest.mark.parametrize("case", ["image", "graph", "video", "timeseries"])
@pytest.mark.parametrize("mode", INTERACTIVE_MODES)
def test_unrendered_interactive_figure_is_a_notice(results, mode, case):
    html = output(results, mode, case, "unrendered")
    assert "is not yet rendered" in html
    assert tags(html, "iframe") == []


@pytest.mark.parametrize("mode", INTERACTIVE_MODES)
def test_unrendered_panel_cells_say_which_sub_figure_is_missing(results, mode):
    html = output(results, mode, "panel_sync", "unrendered")
    assert tags(html, "iframe") == []
    assert "sub-1 not yet rendered" in html and "sub-2 not yet rendered" in html


def test_graph_panel_never_clips_items_the_layout_has_no_room_for(results):
    html = output(results, "export", "graph_panel_six_in_2x2")
    assert len(tags(html, "iframe")) == 6
    styles = [d.get("style", "") for d in tags(html, "div")]
    assert any("grid-template-rows:repeat(3," in s for s in styles)
    assert any("height:1350px" in s for s in styles)


def test_paper_view_uses_the_png_of_each_figure(results):
    assert [i["src"] for i in tags(output(results, "paperview", "image"), "img")] == [
        "/state/figures/fig-a.png"]
    assert [i["src"] for i in tags(output(results, "paperview", "video"), "img")] == [
        "/state/figures/vid-a-frame.png"]
    assert [i["src"] for i in tags(output(results, "paperview", "panel_sync"), "img")] == [
        "/state/figures/sub-1.png", "/state/figures/sub-2.png"]
    assert [i["src"] for i in tags(output(results, "paperview", "timeseries"), "img")] == [
        f"/state/figures/ts-x-frame-{n}.png" for n in range(3)]


def test_paper_view_reports_unrendered_figures_and_keeps_the_caption(results):
    html = output(results, "paperview", "image", "unrendered")
    assert "Figure fig-a is not yet rendered" in html
    assert HOSTILE_CAPTION in visible_text(html)


LATEX_CAPTION = r'\caption{Vm \textless b\textgreater bold\textless/b\textgreater{} \& "quoted" 50\% a\_b}'


def test_latex_single_image_is_a_captioned_labelled_float(results):
    tex = latex(results, "image")
    assert r"\begin{figure}" in tex and r"\end{figure}" in tex
    # The vector export is preferred over the PNG when the hook produced one.
    assert "{state/figures/fig-a.pdf}" in tex
    assert LATEX_CAPTION in tex
    assert r"\label{fig-a}" in tex


@pytest.mark.parametrize("case,label,images", [
    ("graph", "graph-a", ["state/figures/graph-a.png"]),
    ("video", "vid-a", ["state/figures/vid-a-frame.png"]),
    ("panel_independent", "panel-k", ["state/figures/sub-1.png", "state/figures/sub-2.png"]),
    ("panel_sync", "panel-k", ["state/figures/sub-1.png", "state/figures/sub-2.png"]),
    ("timeseries", "ts-x", [f"state/figures/ts-x-frame-{n}.png" for n in range(3)]),
    ("graph_panel", "gp", ["state/figures/g1.png", "state/figures/g2.png"]),
])
def test_latex_figures_are_labelled_floats_with_every_image(results, case, label, images):
    tex = latex(results, case)
    assert tex.count(r"\begin{figure}") == 1
    assert rf"\label{{{label}}}" in tex
    for image in images:
        assert "{" + image + "}" in tex
    if len(images) > 1:
        assert tex.count(r"\begin{minipage}") == len(images)
        assert tex.count(r"\end{minipage}") == len(images)


@pytest.mark.parametrize("case", ["image_no_caption", "panel_no_caption",
                                  "timeseries_no_caption", "subimages_bare"])
def test_latex_figure_without_caption_is_centred_and_does_not_float(results, case):
    tex = latex(results, case)
    # A float would nest inside the float of a Quarto figure div around the
    # shortcode, and an empty \caption{} prints a lone "Figure N".
    assert r"\begin{figure}" not in tex and r"\caption" not in tex
    assert tex.count(r"\begin{center}") == 1 and tex.count(r"\end{center}") == 1


def test_latex_subimages_escape_author_paths_and_captions(results):
    tex = latex(results, "subimages")
    assert r"img/b 2_x.png" in tex
    assert r"{\footnotesize left \textless i\textgreater\&}" in tex
    assert r"\label{imgs}" in tex


def test_latex_reports_unrendered_figures_in_the_document(results):
    tex = latex(results, "image", "unrendered")
    assert "includegraphics" not in tex
    assert "Figure fig-a is not yet rendered" in tex
