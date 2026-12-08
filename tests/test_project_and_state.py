"""Project layout and per-figure state: the seam shared by renderer and server."""
import json

import pytest

from fourdpapers.figure_state import FigureState, InvalidState, normalize_camera
from fourdpapers.project import Project, current_project, is_valid_fig_id

CAMERA = {"position": [1, 2, 3], "focal_point": [0, 0, 0], "view_up": [0, 0, 1]}


@pytest.fixture
def state(tmp_path):
    return FigureState(Project(tmp_path))


class TestProjectRoot:
    def test_quarto_dir_wins_over_project_root(self, monkeypatch, tmp_path):
        monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path / "quarto"))
        monkeypatch.setenv("PROJECT_ROOT", str(tmp_path / "server"))
        assert current_project().root == tmp_path / "quarto"

    def test_project_root_used_when_quarto_dir_absent(self, monkeypatch, tmp_path):
        monkeypatch.delenv("QUARTO_PROJECT_DIR", raising=False)
        monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
        assert current_project().root == tmp_path

    def test_falls_back_to_default_then_cwd(self, monkeypatch, tmp_path):
        monkeypatch.delenv("QUARTO_PROJECT_DIR", raising=False)
        monkeypatch.delenv("PROJECT_ROOT", raising=False)
        assert current_project(default=tmp_path / "d").root == tmp_path / "d"
        monkeypatch.chdir(tmp_path)
        assert current_project().root.resolve() == tmp_path.resolve()

    def test_root_is_read_on_every_call(self, monkeypatch, tmp_path):
        monkeypatch.delenv("QUARTO_PROJECT_DIR", raising=False)
        monkeypatch.setenv("PROJECT_ROOT", str(tmp_path / "a"))
        first = current_project().root
        monkeypatch.setenv("PROJECT_ROOT", str(tmp_path / "b"))
        assert (first, current_project().root) == (tmp_path / "a", tmp_path / "b")


class TestPaths:
    def test_layout(self, tmp_path):
        project = Project(tmp_path)
        assert project.camera_path("fig-1") == tmp_path / "state" / "camera_fig-1.json"
        assert project.camera_lock_path("fig-1") == tmp_path / "state" / "camera_fig-1_lock.json"
        assert project.field_path("fig-1") == tmp_path / "state" / "field_fig-1.json"
        assert project.figure_path("fig-1", ".png") == tmp_path / "state" / "figures" / "fig-1.png"

    @pytest.mark.parametrize("bad", ["../x", "a/b", "", "a b", "a.b", None, 3, "é"])
    def test_unsafe_fig_ids_are_rejected(self, tmp_path, bad):
        assert not is_valid_fig_id(bad)
        with pytest.raises(ValueError):
            Project(tmp_path).camera_path(bad)

    def test_resolve_keeps_absolute_paths(self, tmp_path):
        project = Project(tmp_path)
        assert project.resolve("data/x.vtu") == tmp_path / "data" / "x.vtu"
        assert project.resolve("/abs/x.vtu").as_posix() == "/abs/x.vtu"


class TestCamera:
    def test_round_trip(self, state):
        assert state.load_camera("f") is None
        assert state.save_camera("f", {**CAMERA, "parallel_scale": 2, "parallel_projection": 1})
        assert state.load_camera("f") == {
            "position": [1.0, 2.0, 3.0],
            "focal_point": [0.0, 0.0, 0.0],
            "view_up": [0.0, 0.0, 1.0],
            "parallel_scale": 2.0,
            "parallel_projection": 1,
        }

    def test_identical_save_does_not_touch_the_file(self, state):
        state.save_camera("f", CAMERA)
        path = state.project.camera_path("f")
        before = path.stat().st_mtime_ns
        assert state.save_camera("f", CAMERA) is False
        assert path.stat().st_mtime_ns == before

    @pytest.mark.parametrize(
        "payload",
        [
            None,
            [],
            {"position": [1, 2, 3]},
            {**CAMERA, "view_up": None},
            {**CAMERA, "position": [1, 2]},
            {**CAMERA, "position": [1, 2, "3"]},
            {**CAMERA, "position": [1, 2, float("nan")]},
            {**CAMERA, "parallel_scale": "big"},
            {**CAMERA, "parallel_projection": 7},
        ],
    )
    def test_malformed_camera_is_rejected_and_nothing_is_written(self, state, payload):
        with pytest.raises(InvalidState):
            state.save_camera("f", payload)
        assert not state.project.camera_path("f").exists()

    def test_corrupt_file_reads_as_no_camera(self, state):
        path = state.project.camera_path("f")
        path.parent.mkdir(parents=True)
        path.write_text("{not json")
        assert state.load_camera("f") is None
        path.write_text(json.dumps({"position": "oops"}))
        assert state.load_camera("f") is None

    def test_normalize_drops_unknown_keys(self):
        assert "evil" not in normalize_camera({**CAMERA, "evil": "x"})


class TestLockAndField:
    def test_lock_defaults_to_unlocked(self, state):
        assert state.is_locked("f") is False
        state.set_locked("f", True)
        assert state.is_locked("f") is True

    def test_field_updates_merge(self, state):
        assert state.load_field("f") == {}
        state.update_field("f", {"field": "Vm"})
        assert state.update_field("f", {"time": 3}) == {"field": "Vm", "time": "3"}
        assert state.load_field("f") == {"field": "Vm", "time": "3"}

    def test_field_ignores_unknown_keys_and_rejects_non_objects(self, state):
        assert state.update_field("f", {"field": "p", "junk": 1}) == {"field": "p"}
        with pytest.raises(InvalidState):
            state.update_field("f", ["field"])

    def test_clear_removes_all_state_for_one_figure_only(self, state):
        for fig in ("a", "b"):
            state.save_camera(fig, CAMERA)
            state.set_locked(fig, True)
            state.update_field(fig, {"field": "Vm"})
        assert len(state.clear("a")) == 3
        assert state.load_camera("a") is None and state.load_field("a") == {}
        assert state.load_camera("b") is not None and state.load_field("b") == {"field": "Vm"}
