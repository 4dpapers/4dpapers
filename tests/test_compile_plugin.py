"""Build routes over HTTP with the renderer replaced, and the publish validators.

The real Quarto pipeline is exercised in ``test_export_pipeline.py``; here a
stand-in ``publish`` lets the tests pin down what the HTTP layer adds: format
names, saving unsaved files, serialisation, per-job logs and error mapping.
"""
from __future__ import annotations

import threading
import time

import pytest
import tornado.gen
import tornado.testing

from fourdpapers.project import Project
from fourdpapers.publish import (
    InvalidRequest,
    OutputRejected,
    PublishResult,
    RenderFailed,
    TargetNotFound,
    resolve_csl,
    resolve_target,
)
from fourdpapers.publish.validate import (
    require_no_remote_sources,
    validate_paperview_html,
    validate_pdf,
    validate_standalone_html,
)
from tests.test_server_support import ServerTestCase

PDF_BYTES = b"%PDF-1.7\n" + b"0" * 1200 + b"\n%%EOF\n"
_NAMES = {
    "preview": "{stem}.html",
    "paperview": "{stem}-paperview.html",
    "html": "{stem}-standalone.html",
    "pdf": "{stem}.pdf",
}


class RecordingPublisher:
    """Stands in for ``fourdpapers.publish.publish``: records calls, writes a plausible artifact."""

    def __init__(self):
        self.calls = []

    def __call__(self, project, target, fmt, csl, log, **options):
        self.calls.append({"target": target, "fmt": fmt, "csl": csl, **options})
        qmd = resolve_target(project, target)
        log.append(f"rendering {qmd.name} to {fmt}")
        name = _NAMES[fmt].format(stem=qmd.stem)
        template = options.get("template")
        if template is not None:
            name = f"{qmd.stem}-{template.name}.html"
        path = project.output_dir / name
        path.write_bytes(PDF_BYTES if fmt == "pdf" else f"<html>{fmt}</html>".encode())
        media = "application/pdf" if fmt == "pdf" else "text/html"
        return PublishResult(path, fmt, qmd, media, signed=False)


class BuildRoutesTest(ServerTestCase):
    def get_app(self):
        self.publisher = RecordingPublisher()
        self.publish = self.publisher
        app = super().get_app()
        self.write("main.qmd", "# main")
        self.write("paperII.qmd", "# two")
        return app

    def settings_kwargs(self):
        return {"build_rate_per_minute": 1000}

    # /api/compile: previews

    def test_compile_defaults_to_the_interactive_preview(self):
        response = self.post("/api/compile", {})
        body = self.data(response)
        assert response.code == 200
        assert body["status"] == "success"
        assert body["filename"] == "main.html"
        assert body["format"] == "interactive"
        assert body["log"] == "rendering main.qmd to preview"
        assert self.publisher.calls[0]["fmt"] == "preview"

    def test_compile_format_names_map_to_what_they_say(self):
        expectations = {
            "interactive": ("preview", "main.html", "interactive"),
            "paperview": ("paperview", "main-paperview.html", "paperview"),
        }
        for requested, (fmt, filename, reported) in expectations.items():
            with self.subTest(requested=requested):
                body = self.data(self.post("/api/compile", {"format": requested}))
                assert (self.publisher.calls[-1]["fmt"], body["filename"], body["format"]) == (
                    fmt, filename, reported,
                )

    def test_compile_does_not_pretend_to_make_a_pdf(self):
        """"pdf" used to return paperview HTML here; PDFs come from /api/export."""
        response = self.post("/api/compile", {"format": "pdf"})
        assert response.code == 400
        assert "/api/export" in self.data(response)["error"]
        assert self.publisher.calls == []

    def test_compile_rejects_unknown_formats(self):
        for requested in ("html", "html-export", "pdf", "docx", 7, None):
            with self.subTest(requested=requested):
                response = self.post("/api/compile", {"format": requested})
                assert response.code == 400
        assert self.publisher.calls == []

    def test_compile_passes_target_and_citation_style(self):
        self.post("/api/compile", {"target": "paperII.qmd", "csl": "numeric"})
        call = self.publisher.calls[0]
        assert (call["target"], call["csl"]) == ("paperII.qmd", "numeric")

    def test_compile_saves_unsaved_editor_files_first(self):
        response = self.post("/api/compile", {"files": {"main.qmd": "# edited", "sections/a.qmd": "new"}})
        assert response.code == 200
        assert (self.root / "main.qmd").read_text() == "# edited"
        assert (self.root / "sections/a.qmd").read_text() == "new"

    def test_one_denied_file_stops_the_build_and_writes_nothing(self):
        for route in ("/api/compile", "/api/export", "/api/export-with-template"):
            with self.subTest(route=route):
                response = self.post(route, {"files": {
                    "main.qmd": "# edited",
                    "_quarto.yml": "project:\n  pre-render: touch pwned\n",
                }})
                assert response.code == 403
                assert "_quarto.yml" in self.data(response)["error"]
        assert (self.root / "main.qmd").read_text() == "# main"
        assert not (self.root / "_quarto.yml").exists()
        assert self.publisher.calls == []

    def test_an_opened_but_unmodified_config_file_does_not_block_the_build(self):
        """The editor sends back every file it has open, including read-only ones."""
        self.write("_quarto.yml", "project:\n  output-dir: _output\n")
        response = self.post("/api/compile", {"files": {
            "_quarto.yml": "project:\n  output-dir: _output\n",
            "main.qmd": "# edited",
        }})
        assert response.code == 200
        assert (self.root / "main.qmd").read_text() == "# edited"

    def test_files_must_be_a_map_of_strings(self):
        assert self.post("/api/compile", {"files": ["main.qmd"]}).code == 400
        assert self.post("/api/compile", {"files": {"main.qmd": 5}}).code == 400
        assert self.post("/api/file", {"path": "main.qmd", "content": None}).code == 400
        assert (self.root / "main.qmd").read_text() == "# main"
        assert self.publisher.calls == []

    # /api/export: downloads

    def test_export_defaults_to_pdf_and_streams_it(self):
        response = self.post("/api/export", {})
        assert response.code == 200
        assert response.headers["Content-Type"] == "application/pdf"
        assert response.headers["Content-Disposition"] == 'attachment; filename="main.pdf"'
        assert response.body == PDF_BYTES
        assert self.publisher.calls[0]["fmt"] == "pdf"

    def test_export_html_streams_the_standalone_document(self):
        response = self.post("/api/export", {"format": "html", "target": "paperII.qmd"})
        assert response.code == 200
        assert response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert response.headers["Content-Disposition"] == 'attachment; filename="paperII-standalone.html"'
        assert response.body == b"<html>html</html>"

    def test_export_rejects_preview_formats(self):
        for requested in ("interactive", "paperview", "preview"):
            with self.subTest(requested=requested):
                assert self.post("/api/export", {"format": requested}).code == 400

    # /api/export-with-template

    def test_template_export_passes_the_template_options(self):
        response = self.post("/api/export-with-template", {
            "template": "modern", "custom_css": "body{color:red}", "add_index": True,
        })
        assert response.code == 200
        assert response.headers["Content-Disposition"] == 'attachment; filename="main-modern.html"'
        template = self.publisher.calls[0]["template"]
        assert (template.name, template.custom_css, template.add_index) == ("modern", "body{color:red}", True)
        assert (template.fonts_dir / "Inter-400.woff2").is_file()
        assert self.publisher.calls[0]["fmt"] == "html"

    def test_unknown_template_is_refused_before_rendering(self):
        response = self.post("/api/export-with-template", {"template": "no-such-template"})
        assert response.code == 400
        assert "no-such-template" in self.data(response)["error"]
        assert self.publisher.calls == []

    def test_template_list_names_every_preset(self):
        templates = self.data(self.get("/api/export-templates"))["templates"]
        assert sorted(templates) == ["academic", "compact", "custom", "modern", "preprint"]
        assert "font-family" in templates["academic"]

    # status

    def test_status_is_idle_before_any_build(self):
        assert self.data(self.get("/api/compile/status")) == {
            "job": None, "state": "idle", "format": None, "log": "",
        }

    def test_status_reports_the_latest_job_and_any_job_by_id(self):
        first = self.data(self.post("/api/compile", {}))
        second = self.data(self.post("/api/compile", {"format": "paperview"}))
        latest = self.data(self.get("/api/compile/status"))
        assert latest == {
            "job": second["job"], "state": "succeeded", "format": "paperview",
            "log": "rendering main.qmd to paperview",
        }
        earlier = self.data(self.get(f"/api/compile/status?job={first['job']}"))
        assert earlier["log"] == "rendering main.qmd to preview"
        assert self.get("/api/compile/status?job=nope").code == 404


class FailingBuildsTest(ServerTestCase):
    def settings_kwargs(self):
        return {"build_rate_per_minute": 1000}

    def run_with(self, error):
        def failing(project, target, fmt, csl, log, **options):
            log.append("ERROR: something on line 3")
            raise error

        self._app.settings["services"].publish = failing
        return self.post("/api/compile", {})

    def test_render_failure_is_a_422_with_exit_code_and_log(self):
        response = self.run_with(RenderFailed("quarto render failed with exit code 1", exit_code=1))
        body = self.data(response)
        assert response.code == 422
        assert body["exit_code"] == 1
        assert body["log"] == "ERROR: something on line 3"
        assert body["error"] == "quarto render failed with exit code 1"

    def test_missing_quarto_is_a_503(self):
        assert self.run_with(RenderFailed("quarto missing", exit_code=127)).code == 503

    def test_rejected_output_is_a_422(self):
        response = self.run_with(OutputRejected("Paperview HTML contains unresolved figure placeholders."))
        assert response.code == 422
        assert "placeholders" in self.data(response)["error"]

    def test_unknown_target_is_a_404_and_bad_option_a_400(self):
        assert self.run_with(TargetNotFound("target not found: x.qmd")).code == 404
        assert self.run_with(InvalidRequest("unknown citation style 'x'")).code == 400

    def test_failed_job_is_visible_in_status(self):
        self.run_with(RenderFailed("boom", exit_code=1))
        status = self.data(self.get("/api/compile/status"))
        assert status["state"] == "failed"
        assert status["log"] == "ERROR: something on line 3"

    def test_unexpected_exception_is_a_500_without_internals(self):
        response = self.run_with(RuntimeError("/secret/path exploded"))
        assert response.code == 500
        assert self.data(response) == {"error": "Internal server error"}


class ConcurrentBuildsTest(ServerTestCase):
    """A queued build must not disturb the running build or its log."""

    def settings_kwargs(self):
        return {"build_rate_per_minute": 1000}

    def get_app(self):
        self.release_first = threading.Event()
        self.started = []
        self.overlap = False
        self._active = 0
        guard = threading.Lock()

        def slow_publish(project, target, fmt, csl, log, **options):
            with guard:
                self._active += 1
                self.overlap = self.overlap or self._active > 1
            self.started.append(target)
            log.append(f"start {target}")
            if target == "first.qmd":
                self.release_first.wait(timeout=10)
            log.append(f"done {target}")
            with guard:
                self._active -= 1
            path = project.output_dir / f"{target[:-4]}.html"
            path.write_text("<html></html>")
            return PublishResult(path, fmt, project.root / target, "text/html", signed=False)

        self.publish = slow_publish
        return super().get_app()

    def compile(self, target):
        import json

        return self.http_client.fetch(
            self.get_url("/api/compile"),
            method="POST",
            body=json.dumps({"target": target}),
            headers={"Content-Type": "application/json"},
        )

    async def status(self):
        import json

        response = await self.http_client.fetch(self.get_url("/api/compile/status"))
        return json.loads(response.body)

    @tornado.testing.gen_test
    async def test_two_concurrent_compiles_keep_separate_logs(self):
        import json

        first = self.compile("first.qmd")
        while not self.started:
            await tornado.gen.sleep(0.01)
        second = self.compile("second.qmd")
        await tornado.gen.sleep(0.2)

        # The second build is queued; the visible log is still the first build's.
        running = await self.status()
        assert running["state"] == "running"
        assert running["log"] == "start first.qmd"
        assert self.started == ["first.qmd"]

        self.release_first.set()
        first_body = json.loads((await first).body)
        second_body = json.loads((await second).body)

        assert first_body["log"] == "start first.qmd\ndone first.qmd"
        assert second_body["log"] == "start second.qmd\ndone second.qmd"
        assert first_body["job"] != second_body["job"]
        assert self.overlap is False
        latest = await self.status()
        assert (latest["job"], latest["log"]) == (second_body["job"], second_body["log"])

    @tornado.testing.gen_test
    async def test_other_requests_are_served_while_a_build_runs(self):
        first = self.compile("first.qmd")
        while not self.started:
            await tornado.gen.sleep(0.01)
        began = time.monotonic()
        health = await self.http_client.fetch(self.get_url("/api/health"), raise_error=False)
        assert health.code in (200, 503)
        assert time.monotonic() - began < 2
        self.release_first.set()
        await first


class HealthTest(ServerTestCase):
    def test_health_is_degraded_without_a_paper(self):
        response = self.get("/api/health")
        body = self.data(response)
        assert response.code == 503
        assert body["status"] == "degraded"
        assert body["main_qmd"] == {"exists": False}

    def test_fresh_workspace_with_a_paper_is_healthy(self):
        """The server creates state/ and _output/ itself."""
        self.write("main.qmd", "# ok")
        response = self.get("/api/health")
        body = self.data(response)
        if not body["quarto"]["available"]:
            pytest.skip("quarto not installed")
        assert response.code == 200
        assert body["status"] == "ok"
        assert body["backend_ready"] is True
        assert body["output_dir"] == {"exists": True, "writable": True}
        assert body["state_dir"] == {"exists": True, "writable": True}

    def test_health_reveals_no_paths(self):
        assert str(self.root) not in self.get("/api/health").body.decode()


# Target and citation-style resolution


def test_resolve_target_defaults(tmp_path):
    project = Project(tmp_path)
    with pytest.raises(TargetNotFound):
        resolve_target(project, None)
    (tmp_path / "zeta.qmd").write_text("z")
    (tmp_path / "alpha.qmd").write_text("a")
    assert resolve_target(project, "").name == "alpha.qmd"
    (tmp_path / "analysis_report.qmd").write_text("r")
    assert resolve_target(project, None).name == "analysis_report.qmd"
    (tmp_path / "main.qmd").write_text("m")
    assert resolve_target(project, None).name == "main.qmd"
    assert resolve_target(project, "zeta.qmd").name == "zeta.qmd"


@pytest.mark.parametrize("target", [
    "missing.qmd", "sections/a.qmd", "../main.qmd", "main.md", ".hidden.qmd", "/etc/passwd", "a\\b.qmd",
])
def test_resolve_target_refuses_instead_of_falling_back(tmp_path, target):
    (tmp_path / "main.qmd").write_text("m")
    (tmp_path / "sections").mkdir()
    (tmp_path / "sections" / "a.qmd").write_text("a")
    with pytest.raises(TargetNotFound):
        resolve_target(Project(tmp_path), target)


def test_resolve_csl():
    assert resolve_csl(None) is None
    assert resolve_csl("author-date") is None
    numeric = resolve_csl("Numeric")
    assert numeric is not None and numeric.name == "numeric.csl" and numeric.is_file()
    with pytest.raises(InvalidRequest, match="unknown citation style"):
        resolve_csl("vancouver-superscript")


# Output validators


def _html(tmp_path, text, name="paper.html"):
    output = tmp_path / "_output"
    output.mkdir(exist_ok=True)
    path = output / name
    path.write_text(text, encoding="utf-8")
    return path


def test_standalone_html_must_not_reference_app_served_figures(tmp_path):
    with pytest.raises(OutputRejected, match="state/figures"):
        validate_standalone_html(_html(tmp_path, '<iframe src="../state/figures/fig-vm.html"></iframe>'))
    validate_standalone_html(_html(tmp_path, '<iframe srcdoc="<html><body>ok</body></html>"></iframe>'))


def test_standalone_html_must_not_contain_placeholders(tmp_path):
    with pytest.raises(OutputRejected, match="placeholders"):
        validate_standalone_html(_html(tmp_path, "Figure fig-vm not yet rendered"))


def test_paperview_requires_referenced_figure_assets(tmp_path):
    project = Project(tmp_path)
    for reference in ("../state/figures/fig-vm.png", "/state/figures/fig-vm.png", "/state/figures/fig-vm.png?v=abc"):
        html = _html(tmp_path, f'<img src="{reference}">')
        with pytest.raises(OutputRejected, match="fig-vm.png"):
            validate_paperview_html(project, html)
    project.figures_dir.mkdir(parents=True)
    (project.figures_dir / "fig-vm.png").write_bytes(b"png")
    for reference in ("../state/figures/fig-vm.png", "/state/figures/fig-vm.png", "/state/figures/fig-vm.png?v=abc"):
        validate_paperview_html(project, _html(tmp_path, f'<img src="{reference}">'))


def test_paperview_rejects_remote_assets_unless_allowed(tmp_path):
    html = _html(tmp_path, '<img src="https://latex.codecogs.com/svg.latex?E%3Dmc%5E2">')
    with pytest.raises(OutputRejected, match="remote assets"):
        validate_paperview_html(Project(tmp_path), html)
    validate_paperview_html(Project(tmp_path), html, allow_remote=True)


def test_paperview_rejects_placeholders(tmp_path):
    html = _html(tmp_path, "⚠ Figure <code>fig-vm</code> not rendered — click Rebuild HTML")
    with pytest.raises(OutputRejected, match="Static figure generation failed"):
        validate_paperview_html(Project(tmp_path), html)


def test_pdf_validation(tmp_path):
    good = tmp_path / "paper.pdf"
    good.write_bytes(PDF_BYTES)
    validate_pdf(good)
    with pytest.raises(OutputRejected, match="PDF output not found"):
        validate_pdf(tmp_path / "missing.pdf")
    truncated = tmp_path / "truncated.pdf"
    truncated.write_bytes(b"%PDF-1.7\nnot finished")
    with pytest.raises(OutputRejected, match="truncated|empty"):
        validate_pdf(truncated)
    not_pdf = tmp_path / "html.pdf"
    not_pdf.write_bytes(b"<html>" + b"0" * 2000)
    with pytest.raises(OutputRejected, match="not a PDF"):
        validate_pdf(not_pdf)


# Remote-source scan


REMOTE_SOURCES = [
    "# T\n\n![fig](https://example.com/remote.png)\n",
    "# T\n\n<style>body { background: url(https://example.com/bg.png); }</style>\n",
    '# T\n\n<style>@import "https://fonts.googleapis.com/css2?family=X";</style>\n',
    "# T\n\n```{=latex}\n\\includegraphics{https://example.com/remote.png}\n```\n",
    '# T\n\n<img src="https://example.com/x.png">\n',
]
LOCAL_SOURCES = [
    "# T\n\n![fig](data/local.png)\n",
    "# T\n\n<style>body { background: url(data/local-bg.png); }</style>\n",
    "# Docs\n\n```\n![example](https://example.com/shown-in-docs.png)\n```\n",
    "{{< include nope/missing.qmd >}}\n",
]


@pytest.mark.parametrize("source", REMOTE_SOURCES)
def test_remote_reference_blocks_pdf_export_by_name(tmp_path, source):
    qmd = tmp_path / "paper.qmd"
    qmd.write_text(source, encoding="utf-8")
    with pytest.raises(InvalidRequest, match="Remote resources are disabled.*example.com|googleapis"):
        require_no_remote_sources(qmd)


@pytest.mark.parametrize("source", LOCAL_SOURCES)
def test_local_references_and_code_examples_do_not_block(tmp_path, source):
    qmd = tmp_path / "paper.qmd"
    qmd.write_text(source, encoding="utf-8")
    require_no_remote_sources(qmd)


def test_remote_reference_in_nested_include_is_found(tmp_path):
    (tmp_path / "sections").mkdir()
    (tmp_path / "sections" / "a.qmd").write_text("{{< include b.qmd >}}\n", encoding="utf-8")
    (tmp_path / "sections" / "b.qmd").write_text("![fig](https://example.com/deep.png)\n", encoding="utf-8")
    main = tmp_path / "main.qmd"
    main.write_text("---\ntitle: T\n---\n\n{{< include sections/a.qmd >}}\n", encoding="utf-8")
    with pytest.raises(InvalidRequest, match="deep.png"):
        require_no_remote_sources(main)


def test_circular_includes_terminate(tmp_path):
    (tmp_path / "a.qmd").write_text("{{< include b.qmd >}}\n", encoding="utf-8")
    (tmp_path / "b.qmd").write_text("{{< include a.qmd >}}\n", encoding="utf-8")
    main = tmp_path / "main.qmd"
    main.write_text("{{< include a.qmd >}}\n", encoding="utf-8")
    require_no_remote_sources(main)
