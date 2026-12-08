"""Render one paper to one artifact.

``publish`` is the single path from a ``.qmd`` to a file in ``_output/``. The
dashboard server calls it for preview, export and templated export; it needs
no server and blocks until Quarto finishes, so callers that must stay
responsive run it in a worker thread.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from dashboard.document_signing import sign_html_file_if_configured
from fourdpaper.export_templates import TEMPLATES, apply_template
from fourdpapers.project import Project

from .errors import InvalidRequest, OutputRejected, RenderFailed
from .quarto import RENDER_TIMEOUT_S, clear_stale_render_state, run_quarto
from .targets import resolve_csl, resolve_target
from .validate import (
    require_no_remote_sources,
    validate_paperview_html,
    validate_pdf,
    validate_standalone_html,
)

_LOG_TAIL = 50


@dataclass(frozen=True)
class _Format:
    """How one output format maps onto a Quarto invocation."""

    output_name: str  # formatted with {stem}
    arguments: tuple[str, ...]
    environment: tuple[tuple[str, str], ...]
    media_type: str


# preview   interactive HTML for the dashboard; figures load from /state/figures
# paperview static paper-layout HTML (figures as images), also a dashboard preview
# html      self-contained interactive HTML for download
# pdf       PDF through Quarto's LaTeX route
_FORMATS: dict[str, _Format] = {
    "preview": _Format(
        "{stem}.html",
        ("--to", "html", "--profile", "apphtml"),
        (("FOURD_APP_MODE", "1"),),
        "text/html",
    ),
    "paperview": _Format(
        "{stem}-paperview.html",
        ("--to", "html", "--profile", "paperview", "--output", "{stem}-paperview.html"),
        (("FOURD_APP_MODE", "1"), ("FOURD_PAPER_VIEW", "1")),
        "text/html",
    ),
    "html": _Format(
        "{stem}-standalone.html",
        # --embed-resources on the command line outranks the document and the
        # profiles, so the download never links a file beside it.
        ("--to", "html", "--embed-resources", "--output", "{stem}-standalone.html"),
        (),
        "text/html",
    ),
    "pdf": _Format(
        "{stem}.pdf",
        ("--to", "pdf", "--output", "{stem}.pdf"),
        (),
        "application/pdf",
    ),
}

FORMATS = tuple(_FORMATS)


@dataclass(frozen=True)
class Template:
    """Styling applied to an ``html`` export after rendering."""

    name: str
    custom_css: str | None = None
    add_index: bool = False
    fonts_dir: Path | None = None


@dataclass(frozen=True)
class PublishResult:
    path: Path
    fmt: str
    target: Path
    media_type: str
    signed: bool


def publish(
    project: Project,
    target: str | None,
    fmt: str,
    csl: str | None,
    log: list[str],
    *,
    template: Template | None = None,
    allow_remote: bool = False,
    timeout: float = RENDER_TIMEOUT_S,
) -> PublishResult:
    """Render ``target`` (a root-level ``.qmd`` name, or ``None`` for the main
    paper) to ``fmt`` and return the validated artifact.

    Quarto's output is appended to ``log`` line by line while the render runs.
    Raises a ``PublishError`` subclass on any failure.
    """
    spec = _FORMATS.get(fmt)
    if spec is None:
        raise InvalidRequest(f"unknown format {fmt!r}; expected one of {list(FORMATS)}")
    if template is not None:
        if fmt != "html":
            raise InvalidRequest("a template applies only to the 'html' format")
        if template.name not in TEMPLATES:
            raise InvalidRequest(
                f"unknown template {template.name!r}; expected one of {sorted(TEMPLATES)}"
            )

    qmd = resolve_target(project, target)
    csl_path = resolve_csl(csl)
    if fmt == "pdf" and not allow_remote:
        require_no_remote_sources(qmd)

    arguments = [argument.format(stem=qmd.stem) for argument in spec.arguments]
    if csl_path is not None:
        arguments += ["--metadata", f"csl={csl_path}"]

    project.output_dir.mkdir(parents=True, exist_ok=True)
    output = project.output_dir / spec.output_name.format(stem=qmd.stem)
    # A leftover artifact from an earlier build must not pass for this one.
    output.unlink(missing_ok=True)
    clear_stale_render_state(project, qmd)

    exit_code = run_quarto(project, qmd, arguments, dict(spec.environment), log, timeout=timeout)
    if exit_code != 0:
        raise RenderFailed(
            f"quarto render failed with exit code {exit_code}",
            exit_code=exit_code,
            log=log[-_LOG_TAIL:],
        )
    if not output.is_file():
        raise OutputRejected(
            f"quarto succeeded but {output.relative_to(project.root)} was not written; "
            "the project's _quarto.yml must set 'output-dir: _output'",
            log=log[-_LOG_TAIL:],
        )

    if fmt == "pdf":
        validate_pdf(output)
        return PublishResult(output, fmt, qmd, spec.media_type, signed=False)

    if fmt in ("preview", "paperview"):
        keep_own_libraries(project, qmd, output)
    if fmt == "paperview":
        validate_paperview_html(project, output, allow_remote=allow_remote)
    elif fmt == "html":
        validate_standalone_html(output)
        if template is not None:
            output = _write_templated(project, qmd, output, template)

    # Signing is the last write: any edit after it would invalidate the signature.
    # It happens here and not in the render: the key is withheld from Quarto.
    signed = sign_html_file_if_configured(output)
    if signed:
        log.append(f"Signed HTML output: {output.name}")
    return PublishResult(output, fmt, qmd, spec.media_type, signed=signed)


def keep_own_libraries(project: Project, qmd: Path, output: Path) -> None:
    """Give a previewed page a library directory no other build touches.

    Quarto writes the libraries of every HTML format of a paper into one
    ``<stem>_files`` directory and replaces that directory on each render, so
    building one format would strip the scripts and styles off another that is
    still being viewed. The directory is renamed after the page and the page's
    links follow it.
    """
    shared = project.output_dir / f"{qmd.stem}_files"
    own = project.output_dir / f"{output.name}_files"
    shutil.rmtree(own, ignore_errors=True)
    if not shared.is_dir():
        return
    shared.rename(own)
    link = re.compile(r"""((?:src|href)=["'])""" + re.escape(shared.name) + "/")
    text = output.read_text(encoding="utf-8")
    output.write_text(link.sub(lambda match: match.group(1) + own.name + "/", text), encoding="utf-8")


def _write_templated(project: Project, qmd: Path, rendered: Path, template: Template) -> Path:
    styled = apply_template(
        rendered.read_text(encoding="utf-8"),
        template=template.name,
        custom_css=template.custom_css,
        add_index=template.add_index,
        fonts_dir=template.fonts_dir,
    )
    destination = project.output_dir / f"{qmd.stem}-{template.name}.html"
    destination.write_text(styled, encoding="utf-8")
    return destination
