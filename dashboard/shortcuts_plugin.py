"""Shortcuts: named data directories (``@name/sub/path``) kept in ``_shortcuts.yml``.

The file itself is not readable or writable through ``/api/file``; these
routes are the API for it.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

import yaml

from dashboard.http import ApiError, ApiHandler
from fourdpapers.figures.shortcuts import ShortcutResolver

_NAME = re.compile(r"[a-z_][a-z0-9_]*")


def _read_config(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        # The parser's message quotes the offending line, and this file is hidden.
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        raise ApiError(500, f"_shortcuts.yml is not valid YAML{where}") from exc
    if not isinstance(config, dict) or not isinstance(config.get("shortcuts", {}), dict):
        raise ApiError(500, "_shortcuts.yml must contain a 'shortcuts' mapping")
    return config


def _write_config(path: Path, config: dict) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            yaml.safe_dump(config, stream, default_flow_style=False, sort_keys=False)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class ShortcutsHandler(ApiHandler):
    def get(self) -> None:
        project = self.cfg.project
        resolver = ShortcutResolver(config_path=project.shortcuts_path, project_root=project.root)
        descriptions = resolver.list_shortcuts()
        self.write({
            "shortcuts": list(descriptions),
            "descriptions": descriptions,
            "count": len(descriptions),
        })

    def post(self) -> None:
        """Create or replace one shortcut: ``{"name", "path", "description"?}``."""
        body = self.json_body()
        name = body.get("name")
        target = body.get("path")
        description = body.get("description", "")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ApiError(400, "name must match [a-z_][a-z0-9_]*")
        if not isinstance(target, str) or not target.strip():
            raise ApiError(400, "Missing 'path'")
        if not isinstance(description, str):
            raise ApiError(400, "description must be a string")

        project = self.cfg.project
        resolved = project.resolve(target.strip())
        if not resolved.exists():
            raise ApiError(400, "Path does not exist")

        config = _read_config(project.shortcuts_path)
        config.setdefault("shortcuts", {})[name] = {
            "path": str(resolved),
            "description": description.strip(),
        }
        _write_config(project.shortcuts_path, config)
        self.write({"status": "ok", "name": name, "path": str(resolved)})


class ShortcutHandler(ApiHandler):
    def delete(self, name: str) -> None:
        project = self.cfg.project
        config = _read_config(project.shortcuts_path)
        shortcuts = config.get("shortcuts", {})
        if name not in shortcuts:
            raise ApiError(404, f"Shortcut '{name}' not found")
        del shortcuts[name]
        _write_config(project.shortcuts_path, config)
        self.write({"status": "ok", "deleted": name})


ROUTES = [
    (r"/api/shortcuts", ShortcutsHandler),
    (r"/api/shortcuts/([a-z_][a-z0-9_]*)", ShortcutHandler),
]
