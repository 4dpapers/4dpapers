"""Camera, camera-lock and field routes: HTTP in, ``FigureState`` files out."""
from __future__ import annotations

import json

from fourdpapers.figure_state import FigureState
from tests.test_server_support import ServerTestCase

CAMERA = {
    "position": [1, 2, 3],
    "focal_point": [0, 0, 0],
    "view_up": [0, 0, 1],
    "parallel_scale": 0.5,
    "parallel_projection": 1,
}


class CameraTest(ServerTestCase):
    def test_saved_camera_is_what_the_renderer_loads(self):
        response = self.post("/camera/fig-1", CAMERA)
        assert response.code == 200
        assert self.data(response) == {"status": "ok", "changed": True}
        assert FigureState(self.project).load_camera("fig-1") == {
            "position": [1.0, 2.0, 3.0],
            "focal_point": [0.0, 0.0, 0.0],
            "view_up": [0.0, 0.0, 1.0],
            "parallel_scale": 0.5,
            "parallel_projection": 1,
        }

    def test_unchanged_camera_does_not_rewrite_the_file(self):
        self.post("/camera/fig-1", CAMERA)
        path = self.project.camera_path("fig-1")
        before = path.stat().st_mtime_ns
        response = self.post("/camera/fig-1", CAMERA)
        assert self.data(response) == {"status": "ok", "changed": False}
        assert path.stat().st_mtime_ns == before

    def test_malformed_cameras_are_400_not_500(self):
        bad_payloads = [
            {**CAMERA, "view_up": None},
            {**CAMERA, "position": [1, 2]},
            {**CAMERA, "position": ["a", "b", "c"]},
            {**CAMERA, "parallel_scale": "big"},
            {**CAMERA, "parallel_projection": 7},
            {"position": [1, 2, 3]},
            {},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                response = self.post("/camera/fig-1", payload)
                assert response.code == 400, response.body
                assert "error" in self.data(response)
        for raw in ("[1, 2, 3]", "null", "{broken"):
            with self.subTest(raw=raw):
                response = self.request(
                    "POST", "/camera/fig-1", body=raw, headers={"Content-Type": "application/json"}
                )
                assert response.code == 400
        assert not self.project.camera_path("fig-1").exists()

    def test_invalid_figure_ids_are_rejected(self):
        for fig_id in ("fig.1", "fig%201", "..%2f..%2fetc", "fig$"):
            with self.subTest(fig_id=fig_id):
                assert self.post(f"/camera/{fig_id}", CAMERA).code == 400
                assert self.get(f"/camera-lock/{fig_id}").code == 400
                assert self.post(f"/field/{fig_id}", {"field": "U"}).code == 400
        assert list(self.project.state_dir.glob("*.json")) == []


class CameraLockTest(ServerTestCase):
    def test_lock_defaults_to_unlocked(self):
        assert self.data(self.get("/camera-lock/fig-1")) == {"locked": False}

    def test_lock_round_trip(self):
        assert self.data(self.post("/camera-lock/fig-1", {"locked": True})) == {"status": "ok", "locked": True}
        assert self.data(self.get("/camera-lock/fig-1")) == {"locked": True}
        assert FigureState(self.project).is_locked("fig-1") is True
        self.post("/camera-lock/fig-1", {"locked": False})
        assert self.data(self.get("/camera-lock/fig-1")) == {"locked": False}

    def test_lock_must_be_a_boolean(self):
        for payload in ({}, {"locked": "yes"}, {"locked": 1}, {"locked": None}):
            with self.subTest(payload=payload):
                assert self.post("/camera-lock/fig-1", payload).code == 400
        assert self.data(self.get("/camera-lock/fig-1")) == {"locked": False}

    def test_corrupt_lock_file_reads_as_unlocked(self):
        self.write("state/camera_fig-1_lock.json", "{not json")
        assert self.data(self.get("/camera-lock/fig-1")) == {"locked": False}


class FieldTest(ServerTestCase):
    def test_field_defaults_to_empty(self):
        assert self.data(self.get("/field/fig-1")) == {"field": "", "time": ""}

    def test_field_and_time_merge_across_updates(self):
        assert self.data(self.post("/field/fig-1", {"field": "U"})) == {"status": "ok", "field": "U"}
        assert self.data(self.post("/field/fig-1", {"time": 3})) == {"status": "ok", "field": "U", "time": "3"}
        assert self.data(self.get("/field/fig-1")) == {"field": "U", "time": "3"}
        on_disk = json.loads(self.project.field_path("fig-1").read_text())
        assert on_disk == {"field": "U", "time": "3"}
        assert FigureState(self.project).load_field("fig-1") == {"field": "U", "time": "3"}

    def test_unknown_keys_are_not_stored(self):
        self.post("/field/fig-1", {"field": "p", "colormap": "jet"})
        assert json.loads(self.project.field_path("fig-1").read_text()) == {"field": "p"}

    def test_non_object_body_is_400(self):
        response = self.request("POST", "/field/fig-1", body='"U"', headers={"Content-Type": "application/json"})
        assert response.code == 400
