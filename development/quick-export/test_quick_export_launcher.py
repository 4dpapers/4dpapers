"""Quick Export: routes exist only in quick mode, and what they do."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

from fourdpapers.figure_state import FigureState
from fourdpapers.project import extension_dir
from fourdpapers.publish import PublishResult, RenderFailed
from tests.test_server_support import ServerTestCase

DEV_ROOT = Path(__file__).parent
ROOT = DEV_ROOT.parent.parent
PREVIEW_OK = subprocess.CompletedProcess(
    [], 0, 'log line\n{"status": "ok", "field": "Vm", "fields": ["Vm", "p"]}\n', ""
)


def _load_backend():
    spec = importlib.util.spec_from_file_location("quick_export_test_backend", DEV_ROOT / "backend_handlers.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_quick_launcher_has_valid_bash_syntax():
    result = subprocess.run(["bash", "-n", str(DEV_ROOT / "4d-quick.sh")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_quick_page_is_kept_out_of_the_dashboard_static_tree():
    assert (DEV_ROOT / "quick.html").exists()
    assert not (ROOT / "dashboard" / "static" / "quick.html").exists()


class NormalServerTest(ServerTestCase):
    def test_quick_routes_do_not_exist(self):
        assert self.get("/quick.html").code == 404
        assert self.get("/api/quick-target").code == 404
        assert self.post("/api/quick-init").code == 404
        assert self.post("/api/quick-export", {"fig_id": "fig-x"}).code == 404
        assert self.get("/quick-assets/relay.js").code == 404


class QuickModeTest(ServerTestCase):
    def settings_kwargs(self):
        source = self.root / "source"
        source.mkdir()
        (source / "case.vtu").write_bytes(b"fixture")
        self.retained = self.root.parent / "retained"
        self.retained.mkdir()
        return {
            "quick_target": str(source / "case.vtu"),
            "quick_output": str(self.retained),
            "build_rate_per_minute": 1000,
        }

    def get_app(self):
        self.preview_calls = []
        self.published = []
        self.publish_error = None

        def render_preview(case_path, fig_id, decimate, **options):
            self.preview_calls.append((case_path, fig_id, decimate, options))
            self.project.figures_dir.mkdir(parents=True, exist_ok=True)
            self.project.figure_path(fig_id, ".html").write_text("<html>figure</html>")
            return PREVIEW_OK

        def publish(project, target, fmt, csl, log, **options):
            self.published.append({"target": target, "fmt": fmt, "qmd": (project.root / target).read_text()})
            if self.publish_error:
                raise self.publish_error
            path = project.output_dir / f"{target[:-4]}-standalone.html"
            path.write_text("<html>standalone</html>")
            return PublishResult(path, fmt, project.root / target, "text/html", signed=False)

        self.render_preview = render_preview
        self.publish = publish
        return super().get_app()

    def test_page_and_target_are_served(self):
        page = self.get("/quick.html")
        assert page.code == 200 and b"<html" in page.body.lower()
        assert self.data(self.get("/api/quick-target")) == {"target": "case.vtu", "active": True}

    def test_page_loads_the_relay_that_saves_what_the_preview_shows(self):
        relay = self.get("/quick-assets/relay.js")
        assert relay.code == 200
        assert relay.body == (extension_dir() / "assets" / "relay.js").read_bytes()
        assert self.get("/quick-assets/shortcodes.lua").code == 404

    def test_target_response_does_not_reveal_host_paths(self):
        assert str(self.root) not in self.get("/api/quick-target").body.decode()

    def test_init_renders_an_html_only_preview_and_retains_it(self):
        response = self.post("/api/quick-init")
        assert response.code == 200, response.body
        assert self.data(response) == {
            "status": "ok", "fig_id": "fig-case", "src": "case.vtu",
            "field": "Vm", "fields": ["Vm", "p"], "retained_figure": "fig-case.html",
        }
        case_path, fig_id, decimate, options = self.preview_calls[0]
        assert case_path == self.root / "source" / "case.vtu"
        assert options == {"html_only": True, "project_root": self.root}
        assert (self.retained / "fig-case.html").read_text() == "<html>figure</html>"

    def test_export_renders_one_figure_through_the_publish_pipeline(self):
        response = self.post("/api/quick-export", {
            "fig_id": "fig-case", "title": "Simulação cardíaca", "author": "A. Author",
            "description": "One figure.", "field": "Vm", "fields": ["Vm", "p", " "],
        })
        assert response.code == 200, response.body
        assert response.body == b"<html>standalone</html>"
        assert response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert response.headers["X-4D-Retained-HTML"] == "Simulacao-cardiaca-standalone.html"
        assert (self.retained / "Simulacao-cardiaca-standalone.html").read_text() == "<html>standalone</html>"

        call = self.published[0]
        assert call["fmt"] == "html"
        assert 'title: "Simula\\u00e7\\u00e3o card\\u00edaca"' in call["qmd"]
        assert '{{< 4d-image src="source/case.vtu" id="fig-case" field="Vm" fields="Vm,p" >}}' in call["qmd"]
        assert list(self.root.glob("quick-export-*.qmd")) == [], "the generated paper must be removed"

    def test_init_starts_from_the_defaults_so_the_preview_and_the_export_agree(self):
        camera = {"position": [1, 2, 3], "focal_point": [0, 0, 0], "view_up": [0, 0, 1]}
        self.post("/camera/fig-case", camera)
        self.post("/field/fig-case", {"field": "p", "time": "5"})
        self.post("/camera-lock/fig-case", {"locked": True})
        self.post("/camera/fig-other", camera)

        assert self.post("/api/quick-init").code == 200

        state = FigureState(self.project)
        assert state.load_camera("fig-case") is None
        assert state.load_field("fig-case") == {}
        assert not state.is_locked("fig-case")
        assert state.load_camera("fig-other") is not None

    def test_export_rejects_bad_input_before_rendering(self):
        assert self.post("/api/quick-export", {}).code == 400
        assert self.post("/api/quick-export", {"fig_id": "../x"}).code == 400
        assert self.post("/api/quick-export", {"fig_id": "fig-case", "field": 'bad"field'}).code == 400
        assert self.published == []

    def test_export_reports_a_failed_render_and_cleans_up(self):
        self.publish_error = RenderFailed("quarto render failed with exit code 1", exit_code=1)
        response = self.post("/api/quick-export", {"fig_id": "fig-case"})
        assert response.code == 500
        assert "Quick Export HTML render failed" in self.data(response)["error"]
        assert list(self.root.glob("quick-export-*.qmd")) == []
        assert list(self.retained.iterdir()) == []

    def test_quick_routes_are_gated_like_every_other_route(self):
        for path in ("/api/quick-init", "/api/quick-export"):
            assert self.post(path, headers={"Origin": "http://evil.example"}).code == 403
        assert self.get("/api/quick-target", headers={"Host": "evil.example"}).code == 403


def test_target_must_be_inside_the_temporary_workspace(tmp_path):
    backend = _load_backend()
    project = tmp_path / "workspace"
    inside = project / "source" / "case.vtu"
    inside.parent.mkdir(parents=True)
    inside.write_bytes(b"fixture")
    outside = tmp_path / "outside.vtu"
    outside.write_bytes(b"fixture")

    assert backend._resolve_quick_target(project, str(inside)) == inside
    with pytest.raises(ValueError, match="temporary workspace"):
        backend._resolve_quick_target(project, str(outside))
    with pytest.raises(ValueError, match="unavailable"):
        backend._resolve_quick_target(project, None)
    with pytest.raises(ValueError, match="unavailable"):
        backend._resolve_quick_target(project, str(project / "missing.vtu"))


def test_retain_html_copies_only_a_named_html_artifact(tmp_path):
    backend = _load_backend()
    source = tmp_path / "fig-case.html"
    source.write_text("<html>figure</html>", encoding="utf-8")
    output = tmp_path / "retained"
    output.mkdir()

    retained = backend._retain_html(source, "fig-case.html", str(output))
    assert retained.read_text(encoding="utf-8") == "<html>figure</html>"
    assert sorted(path.name for path in output.iterdir()) == ["fig-case.html"]

    with pytest.raises(ValueError, match="filename"):
        backend._retain_html(source, "../escape.html", str(output))
    with pytest.raises(ValueError, match="not configured"):
        backend._retain_html(source, "fig-case.html", None)
    with pytest.raises(FileNotFoundError):
        backend._retain_html(tmp_path / "missing.html", "fig-case.html", str(output))


def test_a_failed_retain_leaves_no_temporary_file_in_the_output_directory(tmp_path):
    backend = _load_backend()
    source = tmp_path / "fig-case.html"
    source.write_text("<html>figure</html>", encoding="utf-8")
    output = tmp_path / "retained"
    output.mkdir()
    (output / "fig-case.html").mkdir()  # the copy succeeds, the replace cannot overwrite a directory

    with pytest.raises(OSError):
        backend._retain_html(source, "fig-case.html", str(output))
    assert sorted(path.name for path in output.iterdir()) == ["fig-case.html"]


def test_export_filename_is_ascii_and_shortcode_values_are_unambiguous():
    backend = _load_backend()
    assert backend._safe_html_stem("Simulação cardíaca") == "Simulacao-cardiaca"
    assert backend._safe_html_stem("///") == "quick-export"
    assert backend._shortcode_attribute("field", "pressure") == 'field="pressure"'
    with pytest.raises(ValueError, match="unsupported"):
        backend._shortcode_attribute("field", 'bad"field')
