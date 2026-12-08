"""Build routes: preview compile, export, build log and health.

The rendering itself is ``fourdpapers.publish.publish``; this module turns
HTTP requests into publish calls, serialises them, and keeps one log per job.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from dashboard.file_plugin import save_files
from dashboard.http import ApiError, ApiHandler
from fourdpapers.publish import (
    InvalidRequest,
    PublishError,
    PublishResult,
    RenderFailed,
    TargetNotFound,
    Template,
    find_main_qmd,
    find_quarto,
)
from fourdpapers.publish.templates import TEMPLATES

_STATUS_TAIL = 100
_RESPONSE_TAIL = 50
_KEPT_JOBS = 20

# /api/compile builds a preview to look at in the browser.
_PREVIEW_FORMATS = {"interactive": "preview", "paperview": "paperview"}
# /api/export builds a file to download.
_EXPORT_FORMATS = ("pdf", "html")


@dataclass
class Job:
    id: str
    fmt: str
    state: str = "queued"  # queued | running | succeeded | failed
    log: list[str] = field(default_factory=list)

    def tail(self, lines: int) -> str:
        return "\n".join(self.log[-lines:])


class Builds:
    """Runs one render at a time and keeps each job's log separate."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._current: Job | None = None

    def create(self, fmt: str) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], fmt=fmt)
        self._jobs[job.id] = job
        while len(self._jobs) > _KEPT_JOBS:
            self._jobs.popitem(last=False)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    @property
    def current(self) -> Job | None:
        """The running job, or the most recently finished one."""
        return self._current

    async def run(self, job: Job, work: Callable[[], Any]) -> Any:
        """Run blocking ``work`` in a worker thread once the render lock is free."""
        async with self.lock:
            job.state = "running"
            self._current = job
            try:
                result = await asyncio.get_running_loop().run_in_executor(None, work)
            except BaseException:
                job.state = "failed"
                raise
            job.state = "succeeded"
            return result


def _publish_error(exc: PublishError, job: Job) -> ApiError:
    log = "\n".join(exc.log) if exc.log else job.tail(_RESPONSE_TAIL)
    if isinstance(exc, InvalidRequest):
        return ApiError(400, str(exc), job=job.id)
    if isinstance(exc, TargetNotFound):
        return ApiError(404, str(exc), job=job.id)
    if isinstance(exc, RenderFailed):
        # 127: Quarto is not installed, which no change to the document can fix.
        status = 503 if exc.exit_code == 127 else 422
        return ApiError(status, str(exc), exit_code=exc.exit_code, log=log, job=job.id)
    return ApiError(422, str(exc), log=log, job=job.id)


class BuildHandler(ApiHandler):
    async def build(
        self, body: dict, fmt: str, template: Template | None = None, *, read: bool = False
    ) -> tuple[Job, PublishResult, bytes]:
        """Save the client's unsaved files, then publish. With ``read`` the
        artifact's bytes are returned too, read before the next queued build
        can replace the file."""
        cfg = self.cfg
        save_files(cfg.project.root, body.get("files") or {})
        target = body.get("target")
        csl = body.get("csl")
        if target is not None and not isinstance(target, str):
            raise ApiError(400, "target must be a string")
        if csl is not None and not isinstance(csl, str):
            raise ApiError(400, "csl must be a string")

        builds: Builds = self.services.builds
        job = builds.create(fmt)
        publish = self.services.publish

        def work() -> tuple[PublishResult, bytes]:
            result = publish(
                cfg.project, target, fmt, csl, job.log,
                template=template, allow_remote=cfg.pdf_allow_remote,
            )
            return result, (result.path.read_bytes() if read else b"")

        try:
            result, data = await builds.run(job, work)
        except PublishError as exc:
            raise _publish_error(exc, job) from exc
        return job, result, data

    async def send_export(self, body: dict, fmt: str, template: Template | None = None) -> None:
        job, result, data = await self.build(body, fmt, template, read=True)
        charset = "" if result.fmt == "pdf" else "; charset=utf-8"
        self.set_header("Content-Type", result.media_type + charset)
        self.set_header("Content-Disposition", f'attachment; filename="{result.path.name}"')
        self.set_header("X-4D-Job", job.id)
        self.write(data)


class CompileHandler(BuildHandler):
    """POST /api/compile: build a preview and report where it is."""

    async def post(self) -> None:
        self.rate_limit(self.services.build_limiter)
        body = self.json_body()
        requested = body.get("format", "interactive")
        fmt = _PREVIEW_FORMATS.get(requested) if isinstance(requested, str) else None
        if fmt is None:
            raise ApiError(
                400,
                f"unknown preview format {requested!r}; expected 'interactive' or 'paperview' "
                "(use /api/export for pdf and standalone html)",
            )
        job, result, _ = await self.build(body, fmt)
        self.write({
            "status": "success",
            "filename": result.path.name,
            "format": "interactive" if fmt == "preview" else fmt,
            "job": job.id,
            "log": job.tail(_RESPONSE_TAIL),
        })


class ExportHandler(BuildHandler):
    """POST /api/export: build a PDF or standalone HTML and return the file."""

    async def post(self) -> None:
        self.rate_limit(self.services.build_limiter)
        body = self.json_body()
        fmt = body.get("format", "pdf")
        if fmt not in _EXPORT_FORMATS:
            raise ApiError(400, f"unknown export format {fmt!r}; expected one of {list(_EXPORT_FORMATS)}")
        await self.send_export(body, fmt)


class TemplateExportHandler(BuildHandler):
    """POST /api/export-with-template: standalone HTML styled with a preset."""

    async def post(self) -> None:
        self.rate_limit(self.services.build_limiter)
        body = self.json_body()
        name = body.get("template", "academic")
        if not isinstance(name, str) or name not in TEMPLATES:
            raise ApiError(400, f"Unknown template {name!r}; expected one of {sorted(TEMPLATES)}")
        custom_css = body.get("custom_css") or None
        if custom_css is not None and not isinstance(custom_css, str):
            raise ApiError(400, "custom_css must be a string")
        template = Template(
            name=name,
            custom_css=custom_css,
            add_index=body.get("add_index") is True,
            fonts_dir=self.cfg.static_dir / "vendor" / "fonts",
        )
        await self.send_export(body, "html", template)


class TemplateListHandler(ApiHandler):
    """GET /api/export-templates: preset names and their CSS."""

    def get(self) -> None:
        self.write({"templates": TEMPLATES})


class CompileStatusHandler(ApiHandler):
    """GET /api/compile/status: the log of the running (else latest) job, or of ``?job=<id>``."""

    def get(self) -> None:
        builds: Builds = self.services.builds
        job_id = self.get_argument("job", default="")
        job = builds.get(job_id) if job_id else builds.current
        if job_id and job is None:
            raise ApiError(404, "unknown job")
        if job is None:
            self.write({"job": None, "state": "idle", "format": None, "log": ""})
            return
        # The names /api/compile and /api/export accept, not publish()'s own.
        fmt = "interactive" if job.fmt == "preview" else job.fmt
        self.write({"job": job.id, "state": job.state, "format": fmt, "log": job.tail(_STATUS_TAIL)})


def health_payload(cfg) -> tuple[int, dict]:
    project = cfg.project
    quarto_available = find_quarto() is not None
    main_exists = find_main_qmd(project) is not None
    output = _directory_status(project.output_dir)
    state = _directory_status(project.state_dir)
    ready = quarto_available and main_exists and output["writable"] and state["writable"]
    return (200 if ready else 503), {
        "status": "ok" if ready else "degraded",
        "version": cfg.version,
        "backend_ready": ready,
        "quarto": {"available": quarto_available},
        "main_qmd": {"exists": main_exists},
        "output_dir": output,
        "state_dir": state,
    }


def _directory_status(path) -> dict[str, bool]:
    exists = path.is_dir()
    return {"exists": exists, "writable": exists and os.access(path, os.W_OK)}


class HealthHandler(ApiHandler):
    """GET /api/health: readiness for container health checks. Unauthenticated
    and reports no paths."""

    requires_auth = False

    def get(self) -> None:
        status, payload = health_payload(self.cfg)
        self.set_status(status)
        self.write(payload)


ROUTES = [
    (r"/api/compile", CompileHandler),
    (r"/api/compile/status", CompileStatusHandler),
    (r"/api/export", ExportHandler),
    (r"/api/export-with-template", TemplateExportHandler),
    (r"/api/export-templates", TemplateListHandler),
    (r"/api/health", HealthHandler),
]
