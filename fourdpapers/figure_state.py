"""The one reader and writer of per-figure UI state.

Camera, camera-lock and field/timestep selections are saved by the browser
(through the dashboard server) and read back by the renderer. Both sides go
through ``FigureState`` so the file names, schema and validation exist once.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from .project import Project

_CAMERA_VECTORS = ("position", "focal_point", "view_up")


class InvalidState(ValueError):
    """A state payload from a client does not match the schema."""


def _vector3(name: str, value: Any) -> list[float]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 3
        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
        or not all(math.isfinite(v) for v in value)
    ):
        raise InvalidState(f"{name} must be a list of three finite numbers")
    return [float(v) for v in value]


def normalize_camera(payload: Any) -> dict[str, Any]:
    """Validate a camera payload and return it in its on-disk form."""
    if not isinstance(payload, dict):
        raise InvalidState("camera must be a JSON object")
    missing = [key for key in _CAMERA_VECTORS if key not in payload]
    if missing:
        raise InvalidState(f"missing keys: {missing}")
    camera: dict[str, Any] = {key: _vector3(key, payload[key]) for key in _CAMERA_VECTORS}
    scale = payload.get("parallel_scale")
    if scale is not None:
        if not isinstance(scale, (int, float)) or isinstance(scale, bool) or not math.isfinite(scale):
            raise InvalidState("parallel_scale must be a finite number")
        camera["parallel_scale"] = float(scale)
    projection = payload.get("parallel_projection")
    if projection is not None:
        if projection not in (0, 1, True, False):
            raise InvalidState("parallel_projection must be 0 or 1")
        camera["parallel_projection"] = int(projection)
    return camera


def _read_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def _write_json(path: Path, payload: Any) -> None:
    """Write atomically, so a concurrent render never reads a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, indent=2)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


class FigureState:
    def __init__(self, project: Project) -> None:
        self.project = project

    # Camera

    def load_camera(self, fig_id: str) -> dict[str, Any] | None:
        """The saved camera, or ``None`` when absent or unreadable."""
        data = _read_json(self.project.camera_path(fig_id))
        if data is None:
            return None
        try:
            return normalize_camera(data)
        except InvalidState:
            return None

    def save_camera(self, fig_id: str, payload: Any) -> bool:
        """Save a camera. Returns False when the file already held the same camera,
        so an unchanged view does not invalidate the figure cache."""
        camera = normalize_camera(payload)
        path = self.project.camera_path(fig_id)
        if _read_json(path) == camera:
            return False
        _write_json(path, camera)
        return True

    # Camera lock

    def is_locked(self, fig_id: str) -> bool:
        data = _read_json(self.project.camera_lock_path(fig_id))
        return bool(data.get("locked", False)) if isinstance(data, dict) else False

    def set_locked(self, fig_id: str, locked: bool) -> None:
        _write_json(self.project.camera_lock_path(fig_id), {"locked": bool(locked)})

    # Field and timestep selection

    def load_field(self, fig_id: str) -> dict[str, str]:
        """The saved selection: a dict with any of ``field`` and ``time``."""
        data = _read_json(self.project.field_path(fig_id))
        if not isinstance(data, dict):
            return {}
        selection = {}
        for key in ("field", "time"):
            value = data.get(key)
            # A step may have been saved as a number; anything else that is
            # not text (null, a list) is not a selection.
            if isinstance(value, str) or (key == "time" and isinstance(value, int) and not isinstance(value, bool)):
                selection[key] = str(value)
        return selection

    def update_field(self, fig_id: str, payload: Any) -> dict[str, str]:
        """Merge ``field`` and/or ``time`` into the saved selection."""
        if not isinstance(payload, dict):
            raise InvalidState("field state must be a JSON object")
        merged = self.load_field(fig_id)
        for key in ("field", "time"):
            if key in payload:
                merged[key] = str(payload[key])
        _write_json(self.project.field_path(fig_id), merged)
        return merged

    def clear(self, fig_id: str) -> list[Path]:
        """Delete all saved UI state for one figure. Returns the files removed."""
        removed = []
        for path in (
            self.project.camera_path(fig_id),
            self.project.camera_lock_path(fig_id),
            self.project.field_path(fig_id),
        ):
            if path.exists():
                path.unlink()
                removed.append(path)
        return removed
