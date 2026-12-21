"""Opt-in Quick Export page and API handlers.

``dashboard.server`` loads this module only when ``FOURD_QUICK_TARGET`` is set.
Normal dashboard containers therefore do not expose the page or routes. The
launcher provides an isolated project root, a read-only source mount, and a
narrow writable directory used only for retained HTML artifacts.
"""
from __future__ import annotations

import asyncio
import functools
import json
import os
import re
import shutil
import subprocess
import time
import unicodedata
from pathlib import Path

from dashboard.compile_plugin import Builds
from dashboard.http import ApiError, ApiHandler, PublicAssetHandler
from dashboard.upload_plugin import _parse_preview_stdout, _slugify_fig_id
from fourdpapers.figure_state import FigureState
from fourdpapers.project import extension_dir, is_valid_fig_id
from fourdpapers.publish import PublishError

_DEV_ROOT = Path(__file__).parent


def _resolve_quick_target(project_root: Path, configured: str | None) -> Path:
    """Return the configured target after proving it is staged in the workspace."""
    if not configured:
        raise ValueError("Quick Export target is unavailable")

    target = Path(configured)
    if not target.exists():
        raise ValueError("Quick Export target is unavailable")

    try:
        target.resolve().relative_to(project_root.resolve())
    except ValueError as exc:
        raise ValueError(
            "Quick Export target must be mounted inside its temporary workspace"
        ) from exc
    return target


def _retain_html(source: Path, filename: str, output: str | None) -> Path:
    """Atomically copy one HTML artifact to the launcher's writable output mount."""
    if not source.is_file() or source.suffix.lower() != ".html":
        raise FileNotFoundError(f"HTML artifact not found: {source.name}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.html", filename):
        raise ValueError("Invalid retained HTML filename")

    if not output:
        raise ValueError("Quick Export output directory is not configured")
    output_dir = Path(output)
    if not output_dir.is_dir() or not os.access(output_dir, os.W_OK):
        raise PermissionError("Quick Export output directory is not writable")

    destination = output_dir / filename
    temporary = output_dir / f".{filename}.tmp"
    try:
        shutil.copyfile(source, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)  # still there only when the copy or replace failed
    return destination


def _shortcode_attribute(name: str, value: str) -> str:
    """Build one parser-safe shortcode attribute or reject ambiguous input."""
    if any(character in value for character in ('"', "'", "\r", "\n")):
        raise ValueError(f"{name} contains unsupported quote or newline characters")
    return f'{name}="{value}"'


def _safe_html_stem(value: str) -> str:
    """Return a portable ASCII filename stem for Content-Disposition."""
    ascii_value = (
        unicodedata.normalize("NFKD", value)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    safe = re.sub(r"[^A-Za-z0-9\s_-]", "", ascii_value)
    return re.sub(r"\s+", "-", safe).strip("-")[:60] or "quick-export"


class QuickPageHandler(PublicAssetHandler):
    """Serve the development UI only when this module's routes are registered."""

    def get(self, path: str = "", include_body: bool = True):
        return super().get("quick.html", include_body)

    def head(self, path: str = ""):
        return self.get(include_body=False)


class QuickHandler(ApiHandler):
    def target(self) -> Path:
        try:
            return _resolve_quick_target(self.cfg.project.root, self.cfg.quick_target)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc

    def retain(self, source: Path, filename: str, what: str) -> Path:
        try:
            return _retain_html(source, filename, self.cfg.quick_output)
        except (ValueError, OSError) as exc:
            raise ApiError(500, f"Could not retain {what}: {exc}") from exc


class QuickTargetHandler(QuickHandler):
    """Return the configured target without exposing the host source path."""

    def get(self) -> None:
        try:
            target = _resolve_quick_target(self.cfg.project.root, self.cfg.quick_target)
        except ValueError:
            self.write({"target": "", "active": False})
            return
        self.write({"target": target.name, "active": True})


class QuickInitHandler(QuickHandler):
    """Render a preview for the configured target inside the isolated workspace."""

    async def post(self) -> None:
        target = self.target()
        project = self.cfg.project
        fig_id = _slugify_fig_id(target.stem)
        # The preview opens on the defaults, so the export must too until the user moves it.
        FigureState(project).clear(fig_id)
        render = functools.partial(
            self.services.render_preview, target, fig_id, "auto",
            html_only=True, project_root=project.root,
        )
        builds: Builds = self.services.builds
        try:
            async with builds.lock:
                process = await asyncio.get_running_loop().run_in_executor(None, render)
        except subprocess.TimeoutExpired as exc:
            raise ApiError(503, "Render timed out") from exc

        if process.returncode != 0:
            raise ApiError(500, (process.stderr or "preview render failed").strip()[-2000:])
        result = _parse_preview_stdout(process.stdout)
        if not result or result.get("status") != "ok":
            raise ApiError(500, "Preview returned invalid status")

        retained = self.retain(project.figure_path(fig_id, ".html"), f"{fig_id}.html", "figure HTML")
        self.write({
            "status": "ok",
            "fig_id": fig_id,
            "src": target.name,
            "field": result.get("field", ""),
            "fields": result.get("fields", []),
            "retained_figure": retained.name,
        })


def _quick_document(body: dict, src: str, fig_id: str) -> str:
    """The one-figure ``.qmd`` a Quick Export renders."""
    title = str(body.get("title") or "").strip()
    author = str(body.get("author") or "").strip()
    description = str(body.get("description") or "").strip()
    field = str(body.get("field") or "").strip()
    fields = body.get("fields") if isinstance(body.get("fields"), list) else []
    clean_fields = [str(value).strip() for value in fields if str(value).strip()]

    attributes = [_shortcode_attribute("src", src), _shortcode_attribute("id", fig_id)]
    if field:
        attributes.append(_shortcode_attribute("field", field))
    if clean_fields:
        attributes.append(_shortcode_attribute("fields", ",".join(clean_fields)))

    lines: list[str] = []
    if title or author:
        lines.append("---")
        if title:
            lines.append("title: " + json.dumps(title))
        if author:
            lines.append("author: " + json.dumps(author))
        lines += ["---", ""]
    if description:
        lines += [description, ""]
    lines += ["{{< 4d-image " + " ".join(attributes) + " >}}", ""]
    return "\n".join(lines)


class QuickExportHandler(QuickHandler):
    """Render a standalone HTML document for an initialized figure."""

    async def post(self) -> None:
        body = self.json_body()
        fig_id = body.get("fig_id", "")
        if not is_valid_fig_id(fig_id):
            raise ApiError(400, "Missing or invalid fig_id")
        project = self.cfg.project
        target = self.target()
        src = target.resolve().relative_to(project.root.resolve()).as_posix()
        try:
            document = _quick_document(body, src, fig_id)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc

        qmd_path = project.root / f"quick-export-{int(time.time() * 1000)}.qmd"
        qmd_path.write_text(document, encoding="utf-8")
        builds: Builds = self.services.builds
        job = builds.create("html")
        publish = functools.partial(
            self.services.publish, project, qmd_path.name, "html", None, job.log
        )
        try:
            result = await builds.run(job, publish)
        except PublishError as exc:
            raise ApiError(500, f"Quick Export HTML render failed: {exc}") from exc
        finally:
            qmd_path.unlink(missing_ok=True)

        title = str(body.get("title") or "").strip()
        retained = self.retain(
            result.path, f"{_safe_html_stem(title or fig_id)}-standalone.html", "standalone HTML"
        )
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_header("Content-Disposition", f'attachment; filename="{retained.name}"')
        self.set_header("X-4D-Retained-HTML", retained.name)
        self.write(retained.read_bytes())


ROUTES = [
    (r"/quick.html", QuickPageHandler, {"path": str(_DEV_ROOT)}),
    (r"/quick-assets/(relay\.js)", PublicAssetHandler, {"path": str(extension_dir() / "assets")}),
    (r"/api/quick-target", QuickTargetHandler),
    (r"/api/quick-init", QuickInitHandler),
    (r"/api/quick-export", QuickExportHandler),
]
