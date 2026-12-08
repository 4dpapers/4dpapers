"""Uploads: stream files into a staging directory, then install them under ``data/``.

``POST /upload/file`` is called once per file with the same ``X-Upload-Id``;
``POST /upload/finish`` installs what was staged. Existing data under
``data/`` is never overwritten or deleted unless the finish request says
``"replace": true``.
"""
from __future__ import annotations

import asyncio
import collections
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

import tornado.web

from dashboard.http import ApiError, ApiHandler
from dashboard.settings import APP_ROOT
from fourdpapers import workspace

_PREVIEW_SCRIPT = APP_ROOT / "scripts" / "render_case_preview.py"

# One preview render (HTML + PNG) of a 158-timestep cardiac case took ~90 s on
# an M-series laptop.
_PREVIEW_TIMEOUT_S = 300

# How long a rejected upload is still read (and discarded) so that the client
# finishes sending and can see the error.
_REJECTED_DRAIN_S = 30.0
_NO_TORNADO_CAP = 1 << 62
# Suffix of a file still being received (followed by a random token).
_PARTIAL_MARK = ".4dpart-"
# Uploads being received right now, per staging directory.
_IN_FLIGHT: collections.Counter[str] = collections.Counter()

_SAFE_UPLOAD_ID = re.compile(r"^[A-Za-z0-9_-]{4,128}$")

_ALLOWED_UPLOAD_EXTENSIONS = frozenset({
    ".foam", ".openfoam",
    ".vtu", ".vtp", ".vtk", ".pvd",
    ".stl", ".obj", ".ply",
    ".case",
    ".cgns",
    ".exo", ".e", ".ex2",
    ".xdmf", ".xmf", ".h5", ".hdf5",
    ".json",    # vtk.series + Plotly JSON
    ".series",
    ".bib", ".qmd", ".md", ".csv", ".txt",
})

_OPENFOAM_ONLY_FIGURE_ERROR = (
    "Figure upload currently supports OpenFOAM case folders only. "
    "No .foam file was found in the dropped folder."
)
_RAW_H5_UPLOAD_ERROR = (
    "Generic .h5 uploads are not supported. Use .hdf5 for generic HDF5 data, "
    "or upload .h5 only as a companion file alongside an .xdmf or .xmf dataset."
)


class DataConflict(Exception):
    """Installing an upload would overwrite existing entries under ``data/``."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(f"already exists under data/: {', '.join(names)}")
        self.names = names


def upload_root(project) -> Path:
    return project.state_dir / "upload_tmp"


def sweep_stale_uploads(root: Path, max_age_s: float, now: float | None = None) -> list[str]:
    """Delete staging directories nobody finished. Returns the ids removed."""
    now = time.time() if now is None else now
    removed = []
    if not root.is_dir():
        return removed
    for entry in root.iterdir():
        try:
            newest = max(
                (item.stat().st_mtime for item in entry.rglob("*")),
                default=entry.stat().st_mtime,
            )
        except OSError:
            continue
        if now - newest > max_age_s:
            shutil.rmtree(entry, ignore_errors=True)
            removed.append(entry.name)
    return removed


def generate_shortcode(
    *,
    src: str,
    field: str,
    fig_id: str,
    time: str,
    caption: str,
    fields: list[str] | None = None,
) -> str:
    """Build a default `4d-image` shortcode."""
    parts = [f'src="{src}"', f'field="{field}"', f'id="{fig_id}"']
    if fields and len(fields) > 1:
        # Persist the live field switcher across full Quarto recompiles.
        parts.append('fields="' + ",".join(fields) + '"')
    if time and time != "mid":
        parts.append(f'time="{time}"')
    if caption.strip():
        parts.append(f'caption="{caption.strip()}"')
    return "{{< 4d-image " + " ".join(parts) + " >}}"


def _slugify_fig_id(case_name: str) -> str:
    """Derive a figure id matching the shortcode id charset `[A-Za-z0-9_-]+`."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", case_name.lower()).strip("-")
    return f"fig-{slug}" if slug else "fig-case"


def _run_preview_subprocess(
    case_path: Path,
    fig_id: str,
    decimate: str,
    *,
    html_only: bool = False,
    project_root: Path | None = None,
) -> subprocess.CompletedProcess:
    """Render the HTML + PNG preview for one case in a subprocess.

    ``project_root`` tells the script which workspace receives the figure.
    """
    command = [
        sys.executable, str(_PREVIEW_SCRIPT),
        "--case", str(case_path),
        "--fig-id", fig_id,
        "--decimate", decimate,
    ]
    if html_only:
        command.append("--html-only")
    env = None
    if project_root is not None:
        env = {**os.environ, "PROJECT_ROOT": str(project_root)}
        env.pop("QUARTO_PROJECT_DIR", None)
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=_PREVIEW_TIMEOUT_S,
        env=env,
    )


def _parse_preview_stdout(stdout: str) -> dict | None:
    """Parse the JSON status line (last non-empty stdout line) or `None`."""
    for line in reversed((stdout or "").splitlines()):
        if not line.strip():
            continue
        try:
            result = json.loads(line)
        except json.JSONDecodeError:
            return None
        return result if isinstance(result, dict) else None
    return None


def install_case(foam_path: Path, data_dir: Path, log_lines: list[str], *, replace: bool = False) -> Path:
    """Copy a staged OpenFOAM case into ``data/<case>`` and return its ``.foam``."""
    destination = data_dir / foam_path.parent.name
    if destination.exists() or destination.is_symlink():
        if not replace:
            raise DataConflict([destination.name])
        if destination.is_symlink() or destination.is_file():
            destination.unlink()
        else:
            shutil.rmtree(destination)
        log_lines.append(f"  Replaced existing data/{destination.name}")
    return copy_case_data(foam_path, data_dir, log_lines)


def copy_case_data(foam_path: Path, dest_data_dir: Path, log_lines: list[str]) -> Path:
    """Copy the case files required for PyVista rendering."""
    case_root = foam_path.parent
    case_name = case_root.name
    dest_case = dest_data_dir / case_name
    dest_case.mkdir(parents=True, exist_ok=True)

    dest_foam = dest_case / foam_path.name
    shutil.copy2(foam_path, dest_foam)
    log_lines.append(f"  Copied {foam_path.name}")

    serial_mesh = case_root / "constant" / "polyMesh"
    if serial_mesh.exists():
        shutil.copytree(serial_mesh, dest_case / "constant" / "polyMesh", dirs_exist_ok=True)
        log_lines.append("  Copied constant/polyMesh/")

    # The VTK OpenFOAM reader expects system/controlDict to be present.
    system_dir = case_root / "system"
    if system_dir.exists():
        shutil.copytree(system_dir, dest_case / "system", dirs_exist_ok=True)
        log_lines.append("  Copied system/")

    # Serial (reconstructed) cases keep results in numeric time dirs at the
    # case root — without them the case loads with zero time steps.
    for item in case_root.iterdir():
        if item.is_dir() and _is_time_directory(item.name):
            shutil.copytree(item, dest_case / item.name, dirs_exist_ok=True)
            log_lines.append(f"  Copied {item.name}/")

    for proc_dir in sorted(case_root.glob("processor*")):
        if not proc_dir.is_dir():
            continue
        dest_proc = dest_case / proc_dir.name
        dest_proc.mkdir(exist_ok=True)
        proc_mesh = proc_dir / "constant" / "polyMesh"
        if proc_mesh.exists():
            shutil.copytree(proc_mesh, dest_proc / "constant" / "polyMesh", dirs_exist_ok=True)
        for item in proc_dir.iterdir():
            if item.is_dir() and _is_time_directory(item.name):
                shutil.copytree(item, dest_proc / item.name, dirs_exist_ok=True)
        log_lines.append(f"  Copied {proc_dir.name}/")

    return dest_foam


def _is_time_directory(name: str) -> bool:
    try:
        float(name)
    except ValueError:
        return False
    return True


def install_files(staged: list[Path], project_root: Path, *, replace: bool = False) -> list[str]:
    """Copy staged files into ``data/`` by base name. Returns project-relative paths."""
    data_dir = project_root / "data"
    names = [path.name for path in staged]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"upload contains several files named: {', '.join(duplicates)}")
    for name in names:
        # A link at the destination would send the copy somewhere else: the
        # write policy of that other place was never checked.
        if (data_dir / name).is_symlink() or not workspace.check_read(project_root, data_dir / name):
            raise ValueError(f"file name not permitted: {name}")
    conflicts = sorted(name for name in names if (data_dir / name).exists())
    if conflicts and not replace:
        raise DataConflict(conflicts)

    data_dir.mkdir(parents=True, exist_ok=True)
    installed = []
    for source in staged:
        destination = data_dir / source.name
        if destination.is_dir() and not destination.is_symlink():
            raise DataConflict([source.name])
        # Copy, never link: the staging directory is deleted afterwards.
        shutil.copy2(source, destination)
        installed.append(destination.relative_to(project_root).as_posix())
    return installed


def _safe_rel_path(rel_path: str) -> Path | None:
    """Return a safe relative path or `None`."""
    if not rel_path or "\x00" in rel_path or "\\" in rel_path:
        return None
    path = Path(rel_path)
    if path.is_absolute():
        return None
    parts = path.parts
    if not parts or any(part in ("..", "") for part in parts):
        return None
    if len(parts[0]) == 2 and parts[0][1] == ":":
        return None
    return Path(*parts)


@tornado.web.stream_request_body
class UploadFileHandler(ApiHandler):
    """POST /upload/file: the request body is the file; ``X-Upload-Id`` names
    the staging directory and ``X-Rel-Path`` (URL-encoded) the path inside it."""

    body_types = None  # the body is the file itself, of any media type

    def initialize(self, **kwargs) -> None:
        super().initialize(**kwargs)
        self._file = None
        self._destination: Path | None = None
        self._partial: Path | None = None
        self._staging_key: str | None = None
        self._complete = False
        self._received = 0
        self._rejection: ApiError | None = None
        self._drain_until = 0.0

    def max_body_bytes(self) -> int:
        return _NO_TORNADO_CAP  # this route enforces its own limit while streaming

    def after_gate(self) -> None:
        if self.request.method != "POST":
            return
        # No deadline: a multi-gigabyte upload over a slow link is legitimate.
        self.request.connection.set_body_timeout(None)

        upload_id = self.request.headers.get("X-Upload-Id", "")
        rel_path = urllib.parse.unquote(self.request.headers.get("X-Rel-Path", ""))
        if not upload_id or not rel_path:
            raise ApiError(400, "missing X-Upload-Id or X-Rel-Path header")
        if not _SAFE_UPLOAD_ID.fullmatch(upload_id):
            raise ApiError(400, "invalid upload_id format")
        safe_rel = _safe_rel_path(rel_path)
        if safe_rel is None:
            raise ApiError(400, "invalid rel_path")
        extension = safe_rel.suffix.lower()
        if extension and extension not in _ALLOWED_UPLOAD_EXTENSIONS:
            raise ApiError(400, f"file type '{extension}' is not permitted")

        # Tornado caps bodies at 100 MB and answers an oversized one by cutting
        # the connection. This route enforces its own limit in data_received.
        self.request.connection.set_max_body_size(_NO_TORNADO_CAP)
        declared = self.request.headers.get("Content-Length", "")
        if declared.isdigit() and int(declared) > self.cfg.max_upload_bytes:
            self._reject()
            return

        staging_dir = upload_root(self.cfg.project) / upload_id
        destination = (staging_dir / safe_rel).resolve()
        if not destination.is_relative_to(staging_dir.resolve()):
            raise ApiError(400, "path traversal detected")
        # Received under a name of its own and moved into place when complete:
        # a resend that breaks off must not destroy the copy already staged.
        partial = destination.with_name(f"{destination.name}{_PARTIAL_MARK}{uuid.uuid4().hex[:8]}")
        try:
            if destination.is_dir():
                raise IsADirectoryError(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            self._file = open(partial, "wb")
        except OSError as exc:
            raise ApiError(409, f"'{rel_path}' clashes with a file or folder already in this upload") from exc
        self._destination = destination
        self._partial = partial
        self._staging_key = str(staging_dir)
        _IN_FLIGHT[self._staging_key] += 1

    def _reject(self) -> None:
        limit_mb = self.cfg.max_upload_bytes // (1024 * 1024)
        self._rejection = ApiError(413, f"upload exceeds {limit_mb} MB limit")
        self._drain_until = time.monotonic() + _REJECTED_DRAIN_S
        self._discard_partial()

    def data_received(self, chunk: bytes) -> None:
        if self._rejection is None and self._file is not None:
            self._received += len(chunk)
            if self._received <= self.cfg.max_upload_bytes:
                self._file.write(chunk)
                return
            self._reject()
        # A client still sending cannot read a response, so a rejected body is
        # read and thrown away, for a bounded time, before the 413 is sent.
        if self._rejection is not None and time.monotonic() > self._drain_until and not self._finished:
            self.send_error(413, exc_info=(ApiError, self._rejection, None))

    def post(self) -> None:
        if self._rejection is not None:
            raise self._rejection
        if self._file is not None:
            self._file.close()
            self._file = None
        if self._partial is not None and self._destination is not None:
            os.replace(self._partial, self._destination)
            self._partial = None
        self._complete = True
        self.write({"status": "ok", "bytes": self._received})

    def on_finish(self) -> None:
        self._discard_partial()

    def on_connection_close(self) -> None:
        self._discard_partial()

    def _discard_partial(self) -> None:
        """Forget this upload: remove what was received of an incomplete file,
        and directories that existed only to hold it."""
        if self._staging_key is not None:
            _IN_FLIGHT[self._staging_key] -= 1
            if _IN_FLIGHT[self._staging_key] <= 0:
                del _IN_FLIGHT[self._staging_key]
            self._staging_key = None
        if self._file is not None:
            self._file.close()
            self._file = None
        partial, self._partial = self._partial, None
        if partial is None:
            return
        partial.unlink(missing_ok=True)
        staging_root = upload_root(self.cfg.project)
        for parent in partial.parents:
            if parent == staging_root or staging_root not in parent.parents:
                break
            try:
                parent.rmdir()
            except OSError:
                break


class UploadFinishHandler(ApiHandler):
    """POST /upload/finish ``{"upload_id", "mode": "figure"|"file", "replace"?}``."""

    async def post(self) -> None:
        body = self.json_body()
        upload_id = body.get("upload_id")
        mode = body.get("mode", "figure")
        replace = body.get("replace", False)
        if not isinstance(upload_id, str) or not upload_id:
            raise ApiError(400, "missing upload_id")
        if not _SAFE_UPLOAD_ID.fullmatch(upload_id):
            raise ApiError(400, "invalid upload_id format")
        if mode not in ("figure", "file"):
            raise ApiError(400, "mode must be 'figure' or 'file'")
        if not isinstance(replace, bool):
            raise ApiError(400, "replace must be true or false")

        root = upload_root(self.cfg.project)
        sweep_stale_uploads(root, self.cfg.upload_staging_max_age_s)
        staging_dir = root / upload_id
        if _IN_FLIGHT.get(str(staging_dir)):
            raise ApiError(409, "Files of this upload are still being received; finish it when they are done.")
        if not staging_dir.is_dir():
            raise ApiError(404, "upload not found")

        keep_staging = False
        try:
            if mode == "figure":
                payload = await self._finish_figure(staging_dir, replace)
            else:
                payload = self._finish_files(staging_dir, replace)
        except DataConflict as exc:
            # Nothing was changed; the client can confirm and retry with replace.
            keep_staging = True
            raise ApiError(
                409,
                f"{exc}. Resend with \"replace\": true to overwrite.",
                conflicts=exc.names,
            ) from exc
        except _RenderBusy as exc:
            keep_staging = True
            raise ApiError(503, "A compile is currently running; try again shortly.") from exc
        finally:
            if not keep_staging:
                shutil.rmtree(staging_dir, ignore_errors=True)
        self.write(payload)

    def _finish_files(self, staging_dir: Path, replace: bool) -> dict:
        staged = sorted(
            path for path in staging_dir.rglob("*") if path.is_file() and _PARTIAL_MARK not in path.name
        )
        if not staged:
            raise ApiError(400, "No files found")
        suffixes = {path.suffix.lower() for path in staged}
        if ".h5" in suffixes and not ({".xdmf", ".xmf"} & suffixes):
            raise ApiError(400, _RAW_H5_UPLOAD_ERROR)
        try:
            installed = install_files(staged, self.cfg.project.root, replace=replace)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return {
            "status": "ok",
            "shortcode": f"{{{{< include {installed[0]} >}}}}",
            "files": installed,
        }

    async def _finish_figure(self, staging_dir: Path, replace: bool) -> dict:
        foam_files = sorted(path for path in staging_dir.rglob("*.foam") if path.is_file())
        if not foam_files:
            raise ApiError(400, _OPENFOAM_ONLY_FIGURE_ERROR)
        staged_foam = foam_files[0]
        project_root = self.cfg.project.root
        fig_id = _slugify_fig_id(staged_foam.parent.name)
        log_lines: list[str] = []

        lock: asyncio.Lock = self.services.builds.lock
        try:
            await asyncio.wait_for(lock.acquire(), timeout=self.cfg.render_lock_wait_s)
        except asyncio.TimeoutError as exc:
            raise _RenderBusy() from exc
        try:
            case_dir = project_root / "data" / staged_foam.parent.name
            existed = case_dir.exists()
            foam = install_case(staged_foam, project_root / "data", log_lines, replace=replace)
            try:
                result = await self._render_preview(foam, fig_id, log_lines)
            except ApiError:
                # A case this request created must not block the retry with a conflict.
                if not existed:
                    shutil.rmtree(case_dir, ignore_errors=True)
                raise
        finally:
            lock.release()

        field = result.get("field") or ""
        fields = [name for name in (result.get("fields") or []) if isinstance(name, str)]
        log_lines.append(f"  Rendered preview figure '{fig_id}' (field: {field or 'none'})")
        src = foam.relative_to(project_root).as_posix()
        return {
            "status": "ok",
            "shortcode": generate_shortcode(
                src=src, field=field, fig_id=fig_id, time="mid", caption="", fields=fields
            ),
            "src": src,
            "fig_id": fig_id,
            "log": log_lines[-20:],
        }

    async def _render_preview(self, foam: Path, fig_id: str, log_lines: list[str]) -> dict:
        render = functools.partial(
            self.services.render_preview, foam, fig_id, "auto", project_root=self.cfg.project.root
        )
        try:
            process = await asyncio.get_running_loop().run_in_executor(None, render)
        except subprocess.TimeoutExpired as exc:
            raise ApiError(500, "Figure preview render timed out.", log=log_lines[-20:]) from exc
        if process.returncode != 0:
            detail = (process.stderr or "").strip()[-2000:] or "preview render failed"
            raise ApiError(500, f"Figure preview render failed: {detail}", log=log_lines[-20:])
        result = _parse_preview_stdout(process.stdout)
        if result is None or result.get("status") != "ok":
            raise ApiError(500, "Figure preview render returned an invalid status.", log=log_lines[-20:])
        return result


class _RenderBusy(Exception):
    pass


ROUTES = [
    (r"/upload/file", UploadFileHandler),
    (r"/upload/finish", UploadFinishHandler),
]
