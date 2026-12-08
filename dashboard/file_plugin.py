"""Workspace files: the visible tree, and reading and writing one text file."""
from __future__ import annotations

import asyncio

from dashboard.http import ApiError, ApiHandler
from fourdpapers import workspace

_MAX_READ_BYTES = 10 * 1024 * 1024


def save_files(root, files: object) -> list[str]:
    """Write a client's ``{path: text}`` map, translating refusals to HTTP errors."""
    if not isinstance(files, dict) or not all(
        isinstance(path, str) and isinstance(text, str) for path, text in files.items()
    ):
        raise ApiError(400, "files must be an object mapping paths to text")
    try:
        return workspace.write_text_files(root, files)
    except workspace.WriteRejected as exc:
        raise ApiError(413 if exc.too_large else 403, str(exc)) from exc


class FilesHandler(ApiHandler):
    async def get(self) -> None:
        loop = asyncio.get_running_loop()
        files = await loop.run_in_executor(None, workspace.list_files, self.cfg.project.root)
        self.write({"files": files, "count": len(files)})


class FileHandler(ApiHandler):
    def get(self) -> None:
        root = self.cfg.project.root
        path = workspace.resolve_user_path(root, self.get_argument("path", default=""))
        if path is None:
            raise ApiError(400, "path parameter must be a path relative to the workspace")
        if not workspace.check_read(root, path):
            raise ApiError(403, "Access denied")
        if not path.is_file():
            raise ApiError(404, "File not found")
        if path.stat().st_size > _MAX_READ_BYTES:
            raise ApiError(413, "File exceeds the 10 MB read limit")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(415, "File is not UTF-8 text") from exc
        self.set_header("Content-Type", "text/plain; charset=utf-8")
        self.write(text)

    def post(self) -> None:
        body = self.json_body()
        path = body.get("path")
        if not isinstance(path, str) or not path:
            raise ApiError(400, "path required")
        save_files(self.cfg.project.root, {path: body.get("content", "")})
        self.write({"status": "saved", "path": path})


ROUTES = [
    (r"/api/files", FilesHandler),
    (r"/api/file", FileHandler),
]
