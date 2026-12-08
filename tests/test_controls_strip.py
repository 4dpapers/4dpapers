"""The controls injected into every vtk.js figure.

The script is built as a Python string, so it is exercised by running it in
Node against a stub scene (tests/fixtures/run_figure_js.js), not by looking
for substrings in it.
"""
from __future__ import annotations

import base64

import numpy as np
import pytest

from fourdpapers.figures.frontend import (
    controls_strip_snippet, multi_actor_extension_snippet, plotly_camera_sync_snippet,
)
from tests.fixtures.figures import check_js_syntax, run_figure_js, scripts_in


def _b64(values) -> str:
    return base64.b64encode(np.asarray(values, dtype="<f4").tobytes()).decode()


def timeline_strip(fig_id: str = "fig", **overrides) -> str:
    """A strip with two fields and three frames at source steps 0, 3 and 6."""
    options = dict(
        fields=["Vm", "at"],
        active_field="Vm",
        field_data_b64={"Vm": _b64([0, 1]), "at": _b64([5, 6])},
        field_ranges={"Vm": [0.0, 9.0], "at": [5.0, 60.0]},
        time_indices=[0, 3, 6],
        time_labels=["0", "0.3", "0.6"],
        time_data_b64={
            "Vm": [_b64([0, 1]), _b64([3, 4]), _b64([8, 9])],
            "at": [_b64([5, 6]), _b64([30, 31]), _b64([59, 60])],
        },
        time_ranges={"Vm": [0.0, 9.0], "at": [5.0, 60.0]},
        time_idx=1,
    )
    options.update(overrides)
    return controls_strip_snippet(fig_id, **options)


@pytest.fixture
def run_strip(node_bin, tmp_path):
    def run(snippet: str, actions: list[dict] | None = None) -> dict:
        page = tmp_path / "strip.html"
        page.write_text(snippet, encoding="utf-8")
        return run_figure_js(node_bin, page, actions)

    return run


def _types(report, phase) -> list[str]:
    return [m["data"]["type"] for m in report["posted"] if m["phase"] == phase]


class TestMarkup:
    @pytest.mark.parametrize("options, present, absent", [
        (dict(), ["cs-lock-widget-fig_vm", "cs-cam-sync-fig_vm", "cs-svg-axes-fig_vm"],
         ["cs-field-sel-fig_vm", "cs-time-slider-fig_vm"]),
        (dict(show_lock_btn=False), ["cs-svg-axes-fig_vm", "cs-lock-shield-fig_vm"],
         ["cs-lock-widget-fig_vm", "cs-cam-sync-fig_vm", "cs-topbar-fig_vm"]),
        (dict(show_orientation=False), ["cs-lock-widget-fig_vm"], ["cs-svg-axes-fig_vm", "cs-corner-fig_vm"]),
        (dict(fields=["Vm"], active_field="Vm"), [], ["cs-field-sel-fig_vm"]),
        (dict(fields=["Vm", "at"], active_field="Vm"), ["cs-field-sel-fig_vm"], ["cs-time-slider-fig_vm"]),
    ])
    def test_controls_follow_the_options(self, options, present, absent):
        html = controls_strip_snippet("fig-vm", **options)
        for element_id in present:
            assert f'id="{element_id}"' in html
        for element_id in absent:
            assert f'id="{element_id}"' not in html

    def test_timeline_adds_play_slider_and_label_at_the_shown_frame(self):
        html = timeline_strip()
        assert 'id="cs-play-fig"' in html
        assert 'id="cs-time-slider-fig" min="0" max="2" value="1"' in html
        assert ">0.3</span>" in html

    def test_field_selector_lists_the_fields_with_the_active_one_selected(self):
        html = timeline_strip(active_field="at")
        assert '<option value="Vm" style' in html
        assert '<option value="at" selected' in html

    def test_a_figure_with_no_visible_controls_still_gets_its_script(self):
        # Camera sync and the panel lock work through the script, widgets or not.
        html = controls_strip_snippet("fig", show_lock_btn=False, show_orientation=False)
        assert 'id="cs-topbar-fig"' not in html
        assert len(scripts_in(html)) == 2

    def test_values_cannot_close_the_script_element(self):
        html = timeline_strip(fig_id="a</script>b", time_labels=["</script>", "x", "y"])
        scripts = scripts_in(html)
        assert len(scripts) == 2
        assert "</script" not in scripts[1]


class TestGeneratedScriptsParse:
    VARIANTS = {
        "bare": lambda: controls_strip_snippet("fig"),
        "no-lock": lambda: controls_strip_snippet("fig", show_lock_btn=False),
        "no-orientation": lambda: controls_strip_snippet("fig", show_orientation=False),
        "fields-only": lambda: controls_strip_snippet("fig-1", fields=["a", "b"], active_field="a"),
        "timeline": lambda: timeline_strip(),
        "timeline-no-lock-no-orientation": lambda: timeline_strip(show_lock_btn=False, show_orientation=False),
        "awkward-names": lambda: timeline_strip(
            fig_id='fig-"quoted"', fields=["V'm", 'a"t'], active_field="V'm",
            field_data_b64={}, time_data_b64={"V'm": ["", "", ""]}, time_ranges={"V'm": [0, 1]},
            field_ranges={"V'm": [0, 1]},
        ),
        "overlays": lambda: multi_actor_extension_snippet("fig-2", ["W", ""], [[_b64([1]), ""], []], [[0, 1], [0, 1]]),
        "plotly": lambda: plotly_camera_sync_snippet("graph-1"),
    }

    @pytest.mark.parametrize("variant", sorted(VARIANTS))
    def test_every_variant_is_valid_javascript(self, variant, node_bin, tmp_path):
        scripts = scripts_in(self.VARIANTS[variant]())
        assert scripts, "variant produced no script"
        for index, script in enumerate(scripts):
            check_js_syntax(node_bin, script, tmp_path, f"{variant}-{index}")

    def test_no_overlays_no_script(self):
        assert multi_actor_extension_snippet("fig", [], [], []) == ""


class TestOnLoad:
    def test_shows_the_requested_frame_on_the_timeline_range(self, run_strip):
        report = run_strip(timeline_strip())
        assert len(report["applied"]) == 1
        assert report["applied"][0]["values"].tolist() == [3.0, 4.0]
        assert report["applied"][0]["range"] == [0.0, 9.0]

    def test_saves_nothing_and_tells_no_sibling(self, run_strip):
        assert _types(run_strip(timeline_strip()), "load") == ["4dpaper-lock-query"]

    def test_without_a_lock_button_nothing_is_posted(self, run_strip):
        assert _types(run_strip(timeline_strip(show_lock_btn=False)), "load") == []

    def test_static_figure_applies_nothing(self, run_strip):
        report = run_strip(controls_strip_snippet("fig", fields=["Vm"], active_field="Vm"))
        assert report["applied"] == []


class TestInteraction:
    def test_slider_shows_the_frame_and_saves_its_source_step(self, run_strip):
        report = run_strip(timeline_strip(), [{"event": {"id": "cs-time-slider-fig", "type": "input", "value": 2}}])
        shown = [a for a in report["applied"] if a["phase"] == 0]
        assert shown[-1]["values"].tolist() == [8.0, 9.0]
        posted = [m["data"] for m in report["posted"] if m["phase"] == 0]
        assert {"type": "4dpaper-field-update", "fig_id": "fig", "data": {"time": 6}} in posted
        assert {"type": "4dpaper-time", "fig_id": "fig", "idx": 2, "source_idx": 6, "playing": False} in posted

    def test_field_switch_shows_that_field_at_the_current_frame_and_saves_it(self, run_strip):
        report = run_strip(timeline_strip(), [{"event": {"id": "cs-field-sel-fig", "type": "change", "value": "at"}}])
        shown = [a for a in report["applied"] if a["phase"] == 0]
        assert shown[-1]["values"].tolist() == [30.0, 31.0]
        assert shown[-1]["range"] == [5.0, 60.0]
        posted = [m["data"] for m in report["posted"] if m["phase"] == 0]
        assert {"type": "4dpaper-field-update", "fig_id": "fig", "data": {"field": "at"}} in posted

    def test_frame_pushed_by_a_panel_sibling_maps_source_steps_and_is_not_saved(self, run_strip):
        report = run_strip(timeline_strip(), [
            {"message": {"type": "4dpaper-time-apply", "fig_id": "panel", "idx": 0, "source_idx": 5, "playing": False}},
        ])
        shown = [a for a in report["applied"] if a["phase"] == 0]
        assert shown[-1]["values"].tolist() == [8.0, 9.0]  # source step 5 is nearest to embedded step 6
        assert _types(report, 0) == []


class TestCameraAndLock:
    CAMERA = {"position": [4, 5, 6], "focal_point": [0, 0, 0], "view_up": [0, 1, 0]}

    @pytest.mark.parametrize("show_orientation", [True, False])
    def test_camera_pushed_from_the_page_is_applied(self, run_strip, show_orientation):
        # Frames without the orientation widget (time series frames 1..N) must
        # still finish setting up and follow the shared camera.
        strip = controls_strip_snippet("fig", show_lock_btn=False, show_orientation=show_orientation)
        report = run_strip(strip, [{"message": {"type": "4dpaper-camera-apply", "camera": self.CAMERA}}])
        assert report["camera"] == [4, 5, 6]

    def test_locked_figure_ignores_camera_pushes(self, run_strip):
        report = run_strip(controls_strip_snippet("fig"), [
            {"message": {"type": "4dpaper-lock-state", "fig_id": "fig", "locked": True}},
            {"message": {"type": "4dpaper-camera-apply", "camera": self.CAMERA}},
        ])
        assert report["camera"] == [1, 1, 1]

    def test_lock_state_for_another_figure_is_ignored(self, run_strip):
        report = run_strip(controls_strip_snippet("fig"), [
            {"message": {"type": "4dpaper-lock-state", "fig_id": "other", "locked": True}},
            {"message": {"type": "4dpaper-camera-apply", "camera": self.CAMERA}},
        ])
        assert report["camera"] == [4, 5, 6]

    def test_panel_toolbar_locks_every_figure(self, run_strip):
        report = run_strip(controls_strip_snippet("fig", show_lock_btn=False), [
            {"message": {"type": "4dpaper-lock-all", "locked": True}},
            {"message": {"type": "4dpaper-camera-apply", "camera": self.CAMERA}},
        ])
        assert report["camera"] == [1, 1, 1]

    def test_lock_button_asks_the_page_to_persist_the_lock(self, run_strip):
        report = run_strip(controls_strip_snippet("fig"), [
            {"event": {"id": "cs-lock-widget-fig", "type": "click"}},
            {"message": {"type": "4dpaper-camera-apply", "camera": self.CAMERA}},
        ])
        assert [m["data"] for m in report["posted"] if m["phase"] == 0] == [
            {"type": "4dpaper-lock-toggle", "fig_id": "fig", "locked": True},
        ]
        assert report["camera"] == [1, 1, 1]

    def test_camera_badge_appears_only_where_the_page_saves_cameras(self, run_strip):
        ack = {"message": {"type": "4dpaper-camera-ack", "fig_id": "fig", "status": "ok"}}
        # A downloaded paper: the relay reports that nothing is saved.
        unsaved = run_strip(controls_strip_snippet("fig"), [
            {"message": {"type": "4dpaper-lock-state", "fig_id": "fig", "locked": False, "persist": False}}, ack,
        ])
        assert unsaved["badges"] == [{"id": "cs-cam-sync-fig", "display": "", "text": ""}]
        # No answer from a relay at all: nothing is claimed either.
        silent = run_strip(controls_strip_snippet("fig"), [ack])
        assert silent["badges"] == [{"id": "cs-cam-sync-fig", "display": "", "text": ""}]
        # The dashboard preview.
        saved = run_strip(controls_strip_snippet("fig"), [
            {"message": {"type": "4dpaper-lock-state", "fig_id": "fig", "locked": False, "persist": True}}, ack,
        ])
        assert saved["badges"] == [{"id": "cs-cam-sync-fig", "display": "inline-block", "text": "Camera synced"}]

    def test_axis_widget_click_moves_the_camera_and_reports_it(self, run_strip):
        report = run_strip(controls_strip_snippet("fig", show_lock_btn=False), [
            {"event": {"id": "cs-svg-axes-fig", "type": "click", "attributes": {"data-dir": "1,0,0"}}},
        ])
        assert report["camera"] == pytest.approx([1.7, 0.0, 0.0])
        assert _types(report, 0) == ["4dpaper-camera"]


class TestOverlays:
    def test_overlay_actors_follow_the_primary_frame(self, run_strip):
        overlays = multi_actor_extension_snippet(
            "fig", ["W", "", "Z"],
            [[_b64([10]), _b64([11]), _b64([12])], ["", "", ""], [_b64([20]), "", _b64([22])]],
            [[10.0, 12.0], [0.0, 1.0], [20.0, 22.0]],
        )
        report = run_strip(overlays + "\n" + timeline_strip(), [
            {"event": {"id": "cs-time-slider-fig", "type": "input", "value": 2}},
        ])
        on_load = {a["actor"]: a for a in report["applied"] if a["phase"] == "load"}
        after = {a["actor"]: a for a in report["applied"] if a["phase"] == 0}
        # Overlay i recolours actor i + 1; one without a field or a frame is left alone.
        assert sorted(on_load) == [0, 1]
        assert (on_load[1]["values"].tolist(), on_load[1]["range"]) == ([11.0], [10.0, 12.0])
        assert sorted(after) == [0, 1, 3]
        assert (after[3]["values"].tolist(), after[3]["range"]) == ([22.0], [20.0, 22.0])
