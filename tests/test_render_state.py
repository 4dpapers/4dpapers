"""Saved state the renderer consumes: browser selections and cameras."""
from __future__ import annotations

import json

import pytest
import pyvista as pv

from fourdpapers.figures.state import apply_camera, load_camera, select_field_and_time
from fourdpapers.figure_state import FigureState
from fourdpapers.project import Project


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("FOURD_IGNORE_UI_STATE", raising=False)
    return Project(tmp_path)


class TestSelection:
    def test_no_saved_state_keeps_the_shortcode_values_silently(self, project, capsys):
        assert select_field_and_time("fig", "Vm", "last") == ("Vm", "last")
        assert capsys.readouterr().err == ""

    def test_saved_selection_wins_with_one_warning_line(self, project, capsys):
        FigureState(project).update_field("fig", {"field": "at", "time": "3"})

        assert select_field_and_time("fig", "Vm", "last", origin="main.qmd:12") == ("at", "3")

        lines = capsys.readouterr().err.splitlines()
        assert len(lines) == 1
        assert lines[0].startswith("WARNING: figure 'fig' (main.qmd:12)")
        assert 'field="Vm" → "at"' in lines[0] and 'time="last" → "3"' in lines[0]
        assert str(project.field_path("fig")) in lines[0]

    def test_saved_state_equal_to_the_shortcode_is_not_an_override(self, project, capsys):
        FigureState(project).update_field("fig", {"field": "Vm", "time": "3"})
        assert select_field_and_time("fig", "Vm", "3") == ("Vm", "3")
        assert capsys.readouterr().err == ""

    def test_partial_saved_state_overrides_only_what_it_holds(self, project, capsys):
        FigureState(project).update_field("fig", {"time": "2"})
        assert select_field_and_time("fig", "Vm", "last") == ("Vm", "2")
        assert "field=" not in capsys.readouterr().err

    def test_time_can_be_exempt(self, project, capsys):
        FigureState(project).update_field("ts-1", {"field": "at", "time": "7"})
        assert select_field_and_time("ts-1", "Vm", "2", use_saved_time=False) == ("at", "2")
        assert "time=" not in capsys.readouterr().err

    def test_field_can_be_exempt(self, project):
        FigureState(project).update_field("mi", {"field": "at", "time": "7"})
        assert select_field_and_time("mi", "", "mid", use_saved_field=False) == ("", "7")

    @pytest.mark.parametrize("value", ["1", "true", "YES"])
    def test_env_switch_makes_the_shortcode_win(self, project, monkeypatch, capsys, value):
        FigureState(project).update_field("fig", {"field": "at", "time": "3"})
        monkeypatch.setenv("FOURD_IGNORE_UI_STATE", value)
        assert select_field_and_time("fig", "Vm", "last") == ("Vm", "last")
        assert capsys.readouterr().err == ""

    def test_unreadable_state_file_is_no_state(self, project):
        project.state_dir.mkdir()
        project.field_path("fig").write_text("{not json")
        assert select_field_and_time("fig", "Vm", "last") == ("Vm", "last")

    def test_project_is_looked_up_when_called_not_when_imported(self, project, tmp_path, monkeypatch):
        other = tmp_path / "other"
        FigureState(Project(other)).update_field("fig", {"time": "5"})
        assert select_field_and_time("fig", "Vm", "last") == ("Vm", "last")
        monkeypatch.setenv("QUARTO_PROJECT_DIR", str(other))
        assert select_field_and_time("fig", "Vm", "last") == ("Vm", "5")


class TestCamera:
    CAMERA = {"position": [1.0, 2.0, 3.0], "focal_point": [0.0, 0.0, 0.5], "view_up": [0.0, 1.0, 0.0],
              "parallel_scale": 0.25, "parallel_projection": 1}

    def _plotter(self):
        pl = pv.Plotter(off_screen=True)
        pl.add_mesh(pv.Sphere())
        return pl

    def test_saved_camera_is_loaded_and_applied(self, project):
        FigureState(project).save_camera("fig", self.CAMERA)
        pl = self._plotter()
        try:
            apply_camera(pl, load_camera("fig"))
            assert pl.camera.position == pytest.approx((1.0, 2.0, 3.0))
            assert pl.camera.focal_point == pytest.approx((0.0, 0.0, 0.5))
            assert pl.camera.up == pytest.approx((0.0, 1.0, 0.0))
            assert pl.camera.parallel_scale == pytest.approx(0.25)
            assert pl.camera.parallel_projection is True
        finally:
            pl.close()

    def test_no_camera_means_the_isometric_view(self, project):
        assert load_camera("fig") is None
        pl = self._plotter()
        try:
            apply_camera(pl, None)
            direction = [p - f for p, f in zip(pl.camera.position, pl.camera.focal_point)]
            assert direction[0] == pytest.approx(direction[1]) == pytest.approx(direction[2])
            assert pl.camera.parallel_projection is False
        finally:
            pl.close()

    def test_invalid_camera_file_is_reported_and_ignored(self, project, capsys):
        project.state_dir.mkdir()
        project.camera_path("fig").write_text(json.dumps({"position": [1, 2, 3]}))
        assert load_camera("fig") is None
        assert str(project.camera_path("fig")) in capsys.readouterr().err
