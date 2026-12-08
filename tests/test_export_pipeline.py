"""The real pipeline: Quarto renders a small paper through ``publish`` and through HTTP.

Nothing is stubbed. One project is wired to the repository's own extension and
render profiles (hooks included); the HTTP tests use a bare project with no
hooks, which is what a tiny paper needs and keeps them independent of the
figure renderer.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from fourdpapers.signing import verify_signed_html
from fourdpapers.project import Project
from fourdpapers.publish import (
    InvalidRequest,
    RenderFailed,
    TargetNotFound,
    Template,
    find_quarto,
    publish,
)
from fourdpapers.publish.validate import validate_pdf
from tests.test_server_support import ServerTestCase

_LUALATEX = shutil.which("lualatex")
pytestmark = pytest.mark.skipif(find_quarto() is None, reason="quarto executable not installed")
needs_latex = pytest.mark.skipif(_LUALATEX is None, reason="lualatex executable not installed")

_REPO = Path(__file__).parent.parent
_FONTS = _REPO / "dashboard" / "static" / "vendor" / "fonts"

_MINIMAL_QMD = """\
---
title: "Export Pipeline Smoke Paper"
author: "Test Harness"
format:
  html:
    toc: true
---

# Introduction

This paragraph is a unique sentinel: PIPELINE_SENTINEL_TEXT.

## A code block

```python
def hello():
    return "world"
```

Some **bold** and *italic* text to force real HTML rendering.
"""

_BARE_QUARTO_YML = "project:\n  output-dir: _output\n"


def write_keypair(directory: Path) -> Path:
    key = ed25519.Ed25519PrivateKey.generate()
    private = directory / "private.pem"
    private.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    return private


@pytest.fixture()
def extension_project(tmp_path):
    """A project wired to the real 4dpaper extension, hooks and render profiles."""
    root = tmp_path / "proj"
    root.mkdir()
    (root / "_extensions").symlink_to(_REPO / "_extensions")
    for config in ("_quarto.yml", "_quarto-apphtml.yml", "_quarto-paperview.yml"):
        shutil.copy(_REPO / config, root / config)
    (root / "main.qmd").write_text(_MINIMAL_QMD, encoding="utf-8")
    (root / "state" / "figures").mkdir(parents=True)
    return Project(root)


@pytest.fixture()
def bare_project(tmp_path):
    root = tmp_path / "bare"
    root.mkdir()
    (root / "_quarto.yml").write_text(_BARE_QUARTO_YML, encoding="utf-8")
    (root / "main.qmd").write_text(_MINIMAL_QMD, encoding="utf-8")
    return Project(root)


# publish() with no server


def test_publish_preview_with_the_real_extension(extension_project):
    log: list[str] = []
    result = publish(extension_project, None, "preview", None, log)
    assert result.path == extension_project.output_dir / "main.html"
    text = result.path.read_text(encoding="utf-8")
    assert "PIPELINE_SENTINEL_TEXT" in text and "<html" in text.lower()
    assert log, "quarto output was not captured"


def test_publish_standalone_html_with_the_real_extension(extension_project):
    result = publish(extension_project, "main.qmd", "html", None, [])
    assert result.path.name == "main-standalone.html"
    assert "PIPELINE_SENTINEL_TEXT" in result.path.read_text(encoding="utf-8")
    assert result.signed is False


def test_publish_paperview_with_the_real_extension(extension_project):
    result = publish(extension_project, "main.qmd", "paperview", "numeric", [])
    assert result.path.name == "main-paperview.html"
    assert "PIPELINE_SENTINEL_TEXT" in result.path.read_text(encoding="utf-8")


@needs_latex
def test_publish_pdf_with_the_real_extension(extension_project):
    result = publish(extension_project, "main.qmd", "pdf", None, [])
    assert result.path == extension_project.output_dir / "main.pdf"
    assert result.media_type == "application/pdf"
    validate_pdf(result.path)


def test_publish_reports_a_broken_document_with_its_log(bare_project):
    (bare_project.root / "main.qmd").write_text("---\ntitle: [unclosed\n---\n\n# x\n", encoding="utf-8")
    log: list[str] = []
    with pytest.raises(RenderFailed) as raised:
        publish(bare_project, None, "preview", None, log)
    assert raised.value.exit_code != 0
    assert raised.value.log and raised.value.log == log[-50:]


def test_publish_does_not_pass_off_a_stale_artifact(bare_project):
    bare_project.output_dir.mkdir()
    stale = bare_project.output_dir / "main.html"
    stale.write_text("<html>STALE</html>", encoding="utf-8")
    (bare_project.root / "main.qmd").write_text("---\ntitle: [unclosed\n---\n", encoding="utf-8")
    with pytest.raises(RenderFailed):
        publish(bare_project, None, "preview", None, [])
    assert not stale.exists()


def test_publish_refuses_bad_requests_before_rendering(bare_project):
    with pytest.raises(InvalidRequest, match="unknown format"):
        publish(bare_project, None, "docx", None, [])
    with pytest.raises(InvalidRequest, match="unknown template"):
        publish(bare_project, None, "html", None, [], template=Template("nope"))
    with pytest.raises(InvalidRequest, match="only to the 'html' format"):
        publish(bare_project, None, "pdf", None, [], template=Template("modern"))
    with pytest.raises(TargetNotFound):
        publish(bare_project, "other.qmd", "preview", None, [])
    with pytest.raises(InvalidRequest, match="citation style"):
        publish(bare_project, None, "preview", "nope", [])
    assert not bare_project.output_dir.exists() or not any(bare_project.output_dir.iterdir())


def test_publish_refuses_remote_images_for_pdf(bare_project):
    (bare_project.root / "main.qmd").write_text("# T\n\n![x](https://example.com/a.png)\n", encoding="utf-8")
    with pytest.raises(InvalidRequest, match="Remote resources are disabled"):
        publish(bare_project, None, "pdf", None, [])


def test_templated_export_is_signed_last_and_verifies(bare_project, tmp_path, monkeypatch):
    private = write_keypair(tmp_path)
    monkeypatch.setenv("FOURD_SIGNING_PRIVATE_KEY_PATH", str(private))
    template = Template("modern", custom_css="body { color: #123456; }", add_index=True, fonts_dir=_FONTS)

    result = publish(bare_project, None, "html", None, [], template=template)

    assert result.signed is True
    assert result.path.name == "main-modern.html"
    text = result.path.read_text(encoding="utf-8")
    verification = verify_signed_html(text)
    assert verification.is_valid, verification.reason
    assert 'id="fourd-template-preset"' in text and "#123456" in text
    # The template's four faces; the embedded Quarto theme brings its own icon font.
    assert text.count("data:font/woff2;base64,") >= 4 and text.count("@font-face") >= 4


# Findings of the wave 1 review


_GRAPH = _REPO / "examples" / "niederer" / "data" / "plots" / "niederer_signal.json"


@needs_latex
@pytest.mark.parametrize("shortcode", [
    '{{< 4d-graph-panel id="pair" layout="2x1" id1="ga" src1="data/a.json" cap1="a) first"'
    ' id2="gb" src2="data/b.json" cap2="b) second" >}}',
    '{{< 4d-graph id="single" src="data/a.json" >}}',
])
def test_a_figure_inside_a_quarto_figure_div_renders_to_pdf(extension_project, shortcode):
    """Papers give a panel its caption (with maths) on a Quarto figure div
    around the shortcode. An uncaptioned panel was emitted as a float of its
    own, nested in the div's float: LaTeX stopped with 'Not in outer par mode'."""
    root = extension_project.root
    (root / "data").mkdir()
    shutil.copy(_GRAPH, root / "data" / "a.json")
    shutil.copy(_GRAPH, root / "data" / "b.json")
    (root / "main.qmd").write_text(
        "---\ntitle: Div\n---\n\n"
        '::: {#fig-pair fig-pos="!htbp"}\n'
        f"{shortcode}\n\n"
        "Caption with maths, $t=0.1$ and $R/h$.\n"
        ":::\n\n"
        "See @fig-pair.\n",
        encoding="utf-8",
    )
    log: list[str] = []
    result = publish(extension_project, None, "pdf", None, log)
    validate_pdf(result.path)
    if shutil.which("pdftotext"):  # poppler-utils; installed in CI
        text = subprocess.run(["pdftotext", str(result.path), "-"], capture_output=True, text=True).stdout
        # One numbered figure, captioned by the div.
        assert "Figure 1: Caption with maths" in text and "Figure 2" not in text



def test_a_paper_with_a_python_cell_renders(bare_project):
    """The image shipped without a Jupyter kernel after `panel` was dropped from
    the requirements: the starter paper (`jupyter: python3`) could not compile."""
    (bare_project.root / "main.qmd").write_text(
        "---\ntitle: Cells\njupyter: python3\n---\n\n```{python}\nprint('CELL_OUTPUT', 6 * 7)\n```\n",
        encoding="utf-8",
    )
    log: list[str] = []
    result = publish(bare_project, None, "preview", None, log)
    assert "CELL_OUTPUT 42" in result.path.read_text(encoding="utf-8"), "\n".join(log[-20:])



def _fake_quarto(tmp_path: Path, monkeypatch, output: str) -> None:
    fake = tmp_path / "quarto"
    fake.write_text(f'#!/bin/sh\nmkdir -p _output && printf "%%PDF-1.7\\n%2000s\\n%%%%EOF\\n" x > _output/{output}\n')
    fake.chmod(0o755)
    monkeypatch.setattr("fourdpapers.publish.quarto.find_quarto", lambda: str(fake))


def test_remote_images_in_a_pdf_are_allowed_only_on_request(bare_project, tmp_path, monkeypatch):
    """FOURD_PDF_ALLOW_REMOTE reaches publish() as allow_remote."""
    (bare_project.root / "main.qmd").write_text("# T\n\n![x](https://example.com/a.png)\n", encoding="utf-8")
    _fake_quarto(tmp_path, monkeypatch, "main.pdf")
    with pytest.raises(InvalidRequest, match="Remote resources are disabled"):
        publish(bare_project, None, "pdf", None, [])
    assert publish(bare_project, None, "pdf", None, [], allow_remote=True).path.name == "main.pdf"


def test_stale_quarto_scratch_state_is_cleared_before_a_render(bare_project, tmp_path, monkeypatch):
    stale = [bare_project.root / ".quarto" / "project-cache" / "db", bare_project.root / "main_files" / "old.js"]
    kept = bare_project.root / ".quarto" / "other" / "keep"
    for path in [*stale, kept]:
        path.parent.mkdir(parents=True)
        path.write_text("x")
    _fake_quarto(tmp_path, monkeypatch, "main.pdf")
    publish(bare_project, None, "pdf", None, [])
    assert not any(path.exists() for path in stale) and kept.exists()



_SUBRESOURCE = __import__("re").compile(
    r"<(?:img|script|link|iframe|video|audio|source)\b[^>]*?\b(?:src|href)=[\"']([^\"']+)[\"']", 2
)


def local_references(html_path: Path) -> list[str]:
    """Sub-resources of a page that are files beside it (not data:, remote or app-served)."""
    found = _SUBRESOURCE.findall(html_path.read_text(encoding="utf-8"))
    return [ref for ref in found if not ref.startswith(("data:", "#", "http://", "https://", "//", "/", "about:"))]


def missing_references(html_path: Path) -> list[str]:
    return [ref for ref in local_references(html_path)
            if not (html_path.parent / ref.split("?", 1)[0].split("#", 1)[0]).is_file()]


def test_standalone_html_depends_on_no_other_file(extension_project):
    """The download used to link twelve files under main_files/libs/ and open unstyled."""
    result = publish(extension_project, None, "html", None, [])
    assert local_references(result.path) == []
    assert "<style" in result.path.read_text(encoding="utf-8")


def test_standalone_check_rejects_a_page_that_links_local_files(tmp_path):
    from fourdpapers.publish import OutputRejected
    from fourdpapers.publish.validate import validate_standalone_html

    page = tmp_path / "x.html"
    page.write_text('<html><head><script src="main_files/libs/quarto-html/quarto.js"></script></head></html>')
    with pytest.raises(OutputRejected, match="main_files/libs/quarto-html/quarto.js"):
        validate_standalone_html(page)
    page.write_text('<html><body><a href="other.html">x</a><img src="data:image/png;base64,AA=="></body></html>')
    validate_standalone_html(page)


def test_building_one_format_leaves_the_other_previews_intact(extension_project):
    """Quarto keeps every HTML format's libraries in one <stem>_files directory
    and replaces it on each render, so a paper view used to strip the styles
    off the interactive preview that was still on screen (and the reverse)."""
    out = extension_project.output_dir
    preview = publish(extension_project, None, "preview", None, []).path
    assert local_references(preview), "the preview is expected to link its libraries"
    assert missing_references(preview) == []

    paperview = publish(extension_project, None, "paperview", None, []).path
    assert missing_references(preview) == [] and missing_references(paperview) == []

    publish(extension_project, None, "html", None, [])
    assert missing_references(preview) == [] and missing_references(paperview) == []

    publish(extension_project, None, "preview", None, [])
    assert missing_references(out / "main.html") == [] and missing_references(paperview) == []


@needs_latex
def test_a_pdf_export_leaves_the_previews_intact(extension_project):
    preview = publish(extension_project, None, "preview", None, []).path
    publish(extension_project, None, "pdf", None, [])
    assert missing_references(preview) == []


def test_server_secrets_do_not_reach_the_render(bare_project, tmp_path, monkeypatch):
    """Any client that may compile could print them with Quarto's env shortcode."""
    private = write_keypair(tmp_path)
    secrets = {
        "FOURD_API_KEY": "server-key-SECRET1", "ANTHROPIC_API_KEY": "sk-ant-SECRET2",
        "OPENAI_API_KEY": "sk-SECRET3", "GEMINI_API_KEY": "SECRET4",
        "FOURD_SIGNING_PRIVATE_KEY_PATH": str(private),
    }
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HARMLESS_SETTING", "visible-value")
    lines = [f"{name}=[{{{{< env {name} unset >}}}}]" for name in [*secrets, "HARMLESS_SETTING"]]
    (bare_project.root / "main.qmd").write_text("# T\n\n" + "\n\n".join(lines) + "\n", encoding="utf-8")

    result = publish(bare_project, None, "preview", None, [])

    text = result.path.read_text(encoding="utf-8")
    assert "visible-value" in text
    for name, value in secrets.items():
        assert value not in text, name
    # Signing still happens, in this process, after the render.
    assert result.signed is True and verify_signed_html(text).is_valid


def test_output_is_signed_once_even_when_the_project_lists_the_signing_hook(extension_project, tmp_path, monkeypatch):
    private = write_keypair(tmp_path)
    monkeypatch.setenv("FOURD_SIGNING_PRIVATE_KEY_PATH", str(private))
    assert "sign_rendered_html.py" in (extension_project.root / "_quarto.yml").read_text()
    log: list[str] = []

    result = publish(extension_project, None, "preview", None, log)

    text = result.path.read_text(encoding="utf-8")
    assert result.signed is True and verify_signed_html(text).is_valid
    assert not any("Signed rendered HTML" in line for line in log), "the hook signed too"
    assert [line for line in log if "Signed HTML output" in line] == ["Signed HTML output: main.html"]


def test_preview_builds_when_the_paper_itself_asks_for_embedded_resources(extension_project):
    """`embed-resources: true` in a paper used to break its own preview: pandoc
    tried to inline the app-served figure frames as files."""
    root = extension_project.root
    shutil.copytree(_REPO / "examples" / "niederer" / "data" / "niederer", root / "data" / "niederer")
    (root / "main.qmd").write_text(
        "---\ntitle: Embedded\nformat:\n  html:\n    embed-resources: true\n---\n\n"
        '{{< 4d-image id="slab" src="data/niederer/niederer.vtk.series" field="Vm" time="last" >}}\n',
        encoding="utf-8",
    )
    for fmt, expected in (("preview", "/state/figures/slab.html"), ("paperview", "/state/figures/slab.png")):
        log: list[str] = []
        result = publish(extension_project, None, fmt, None, log)
        assert expected in result.path.read_text(encoding="utf-8"), fmt
    standalone = publish(extension_project, None, "html", None, [])
    assert local_references(standalone.path) == []
    assert "srcdoc=" in standalone.path.read_text(encoding="utf-8")


# The same pipeline through the server


class RealCompileTest(ServerTestCase):
    """POST /api/compile and friends with the real ``publish`` and real Quarto."""

    publish = staticmethod(publish)

    def settings_kwargs(self):
        return {"build_rate_per_minute": 1000}

    def get_app(self):
        app = super().get_app()
        self.write("_quarto.yml", _BARE_QUARTO_YML)
        self.write("main.qmd", _MINIMAL_QMD)
        return app

    def post_build(self, path, body):
        return self.post(path, body, timeout=300)

    def test_compile_renders_and_the_preview_is_served(self):
        response = self.post_build("/api/compile", {
            "files": {"main.qmd": _MINIMAL_QMD.replace("PIPELINE_SENTINEL_TEXT", "EDITED_IN_THE_BROWSER")},
            "format": "interactive",
            "target": "main.qmd",
            "csl": "author-date",
        })
        body = self.data(response)
        assert response.code == 200, body
        assert body["status"] == "success" and body["filename"] == "main.html"
        assert "Output created: _output/main.html" in body["log"]

        served = self.get("/output/" + body["filename"])
        assert served.code == 200
        assert b"EDITED_IN_THE_BROWSER" in served.body

        status = self.data(self.get("/api/compile/status"))
        assert status["job"] == body["job"] and status["state"] == "succeeded"

    def test_compile_paperview_names_its_output_per_paper(self):
        self.write("paperII.qmd", _MINIMAL_QMD)
        body = self.data(self.post_build("/api/compile", {"format": "paperview", "target": "paperII.qmd"}))
        assert body["filename"] == "paperII-paperview.html"
        assert (self.root / "_output" / "paperII-paperview.html").is_file()

    def test_compile_failure_returns_the_quarto_log(self):
        self.write("main.qmd", "---\ntitle: [unclosed\n---\n\n# x\n")
        response = self.post_build("/api/compile", {})
        body = self.data(response)
        assert response.code == 422
        assert body["exit_code"] != 0
        assert "YAMLException" in body["log"]

    def test_compile_unknown_target_is_404(self):
        assert self.post_build("/api/compile", {"target": "nope.qmd"}).code == 404

    @needs_latex
    def test_export_streams_a_real_pdf(self):
        response = self.post_build("/api/export", {"format": "pdf"})
        assert response.code == 200, response.body[:400]
        assert response.headers["Content-Type"] == "application/pdf"
        assert response.body.startswith(b"%PDF-") and b"%%EOF" in response.body[-2048:]

    def test_export_html_is_self_contained(self):
        response = self.post_build("/api/export", {"format": "html"})
        assert response.code == 200, response.body[:400]
        text = response.body.decode("utf-8")
        assert "PIPELINE_SENTINEL_TEXT" in text
        assert "main-standalone_files" not in text


class SignedTemplateExportTest(ServerTestCase):
    publish = staticmethod(publish)

    def settings_kwargs(self):
        return {"build_rate_per_minute": 1000}

    def setUp(self):
        import os

        super().setUp()
        self._previous = os.environ.get("FOURD_SIGNING_PRIVATE_KEY_PATH")
        os.environ["FOURD_SIGNING_PRIVATE_KEY_PATH"] = str(write_keypair(self.root.parent))
        self.write("_quarto.yml", _BARE_QUARTO_YML)
        self.write("main.qmd", _MINIMAL_QMD)

    def tearDown(self):
        import os

        if self._previous is None:
            os.environ.pop("FOURD_SIGNING_PRIVATE_KEY_PATH", None)
        else:
            os.environ["FOURD_SIGNING_PRIVATE_KEY_PATH"] = self._previous
        super().tearDown()

    def test_downloaded_templated_export_verifies(self):
        response = self.post("/api/export-with-template", {
            "template": "academic", "custom_css": "h1 { color: #abcdef; }", "add_index": True,
        }, timeout=300)
        assert response.code == 200, response.body[:400]
        assert response.headers["Content-Disposition"] == 'attachment; filename="main-academic.html"'
        text = response.body.decode("utf-8")
        assert "#abcdef" in text and "Crimson Pro" in text and "data:font/woff2;base64," in text

        verification = verify_signed_html(text)
        assert verification.is_valid, verification.reason

        through_api = self.request("POST", "/api/verify", body=response.body, headers={"Content-Type": "text/html"})
        assert self.data(through_api)["valid"] is True

    def test_tampering_with_the_download_is_detected(self):
        response = self.post("/api/export-with-template", {"template": "compact"}, timeout=300)
        tampered = response.body.replace(b"PIPELINE_SENTINEL_TEXT", b"TAMPERED")
        assert tampered != response.body
        result = self.request("POST", "/api/verify", body=tampered, headers={"Content-Type": "text/html"})
        assert self.data(result)["valid"] is False


# The Quarto runner


def test_missing_quarto_is_a_render_failure_with_exit_code_127(bare_project, monkeypatch):
    monkeypatch.setattr("fourdpapers.publish.quarto.find_quarto", lambda: None)
    log: list[str] = []
    with pytest.raises(RenderFailed) as raised:
        publish(bare_project, None, "preview", None, log)
    assert raised.value.exit_code == 127
    assert "quarto executable not found" in log[0]


def test_a_hung_render_is_killed_at_the_timeout(bare_project, tmp_path, monkeypatch):
    fake = tmp_path / "quarto"
    fake.write_text("#!/bin/sh\necho started\nexec sleep 30\n")
    fake.chmod(0o755)
    monkeypatch.setattr("fourdpapers.publish.quarto.find_quarto", lambda: str(fake))
    log: list[str] = []
    with pytest.raises(RenderFailed) as raised:
        publish(bare_project, None, "preview", None, log, timeout=1.0)
    assert raised.value.exit_code == 124
    assert log == ["started", "quarto render timed out after 1 seconds"]


def test_render_environment_points_hooks_at_the_project_and_this_interpreter(bare_project, tmp_path, monkeypatch):
    import sys

    fake = tmp_path / "quarto"
    fake.write_text(
        "#!/bin/sh\n"
        'echo "ROOT=$PROJECT_ROOT"\necho "PY=$QUARTO_PYTHON"\necho "APP=$FOURD_APP_MODE"\n'
        'echo "PAPER=$FOURD_PAPER_VIEW"\necho "STRICT=$FOURD_STRICT_STATIC_EXPORT"\necho "ARGS=$*"\necho "CWD=$PWD"\n'
        'mkdir -p _output && echo "<html></html>" > _output/main-paperview.html\n'
    )
    fake.chmod(0o755)
    monkeypatch.setattr("fourdpapers.publish.quarto.find_quarto", lambda: str(fake))
    monkeypatch.setenv("PROJECT_ROOT", "/somewhere/else")
    log: list[str] = []

    publish(bare_project, None, "paperview", "numeric", log)

    root = bare_project.root
    assert f"ROOT={root}" in log and f"PY={sys.executable}" in log
    # STRICT: no hook reads it any more, so it is no longer set.
    assert {"APP=1", "PAPER=1", "STRICT="} <= set(log)
    args = next(line for line in log if line.startswith("ARGS="))
    assert args.startswith(f"ARGS=render {root / 'main.qmd'} --to html --profile paperview --output main-paperview.html --metadata csl=")
    assert args.endswith("/csl/numeric.csl")
    assert any(line.startswith("CWD=") and line.endswith(root.name) for line in log)
