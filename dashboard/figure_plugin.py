"""Per-figure UI state saved by the browser: camera, camera lock, field and timestep."""
from __future__ import annotations

from dashboard.http import ApiError, ApiHandler
from fourdpapers.figure_state import FigureState, InvalidState
from fourdpapers.project import is_valid_fig_id


class FigureStateHandler(ApiHandler):
    def state(self, fig_id: str) -> FigureState:
        if not is_valid_fig_id(fig_id):
            raise ApiError(400, "invalid fig_id")
        return FigureState(self.cfg.project)


class CameraHandler(FigureStateHandler):
    def post(self, fig_id: str) -> None:
        state = self.state(fig_id)
        try:
            changed = state.save_camera(fig_id, self.json_body())
        except InvalidState as exc:
            raise ApiError(400, str(exc)) from exc
        self.write({"status": "ok", "changed": changed})


class CameraLockHandler(FigureStateHandler):
    def get(self, fig_id: str) -> None:
        self.write({"locked": self.state(fig_id).is_locked(fig_id)})

    def post(self, fig_id: str) -> None:
        state = self.state(fig_id)
        locked = self.json_body().get("locked")
        if not isinstance(locked, bool):
            raise ApiError(400, "locked must be true or false")
        state.set_locked(fig_id, locked)
        self.write({"status": "ok", "locked": locked})


class FieldHandler(FigureStateHandler):
    def get(self, fig_id: str) -> None:
        saved = self.state(fig_id).load_field(fig_id)
        self.write({"field": saved.get("field", ""), "time": saved.get("time", "")})

    def post(self, fig_id: str) -> None:
        state = self.state(fig_id)
        try:
            saved = state.update_field(fig_id, self.json_body())
        except InvalidState as exc:
            raise ApiError(400, str(exc)) from exc
        self.write({"status": "ok", **saved})


ROUTES = [
    (r"/camera/([^/]+)", CameraHandler),
    (r"/camera-lock/([^/]+)", CameraLockHandler),
    (r"/field/([^/]+)", FieldHandler),
]
