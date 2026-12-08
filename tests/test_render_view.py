"""The view resolver: which timestep a figure shows and on what colour range."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv

from fourdpapers.figures import view as view_mod
from fourdpapers.figures.render import generate_html_figure, generate_png_figure
from fourdpapers.figures.view import (
    as_point_scalar, cap_frames, finite_range, open_session, resolve_multi_view,
    resolve_time_index, resolve_view, timeline_steps,
)
from tests.fixtures.figures import read_figure_html

DATA = Path(__file__).parent / "data"


def write_series(directory: Path, meshes: list, times: list[float] | None = None) -> Path:
    """A `.vtk.series` of the given meshes, one file per step."""
    directory.mkdir(parents=True, exist_ok=True)
    files = []
    for index, mesh in enumerate(meshes):
        name = f"step_{index:03d}.{'vtp' if isinstance(mesh, pv.PolyData) else 'vtu'}"
        mesh.save(directory / name)
        files.append({"name": name, "time": float(times[index] if times else index)})
    series = directory / "case.vtk.series"
    series.write_text(json.dumps({"file-series-version": "1.0", "files": files}))
    return series


def plane(**point_arrays) -> pv.PolyData:
    mesh = pv.Plane(i_resolution=3, j_resolution=3).triangulate()
    for name, values in point_arrays.items():
        mesh.point_data[name] = values
    return mesh


@pytest.fixture(autouse=True)
def _project_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path / "project"))


class TestTimeIndex:
    @pytest.mark.parametrize("spec, n_steps, expected", [
        ("first", 8, 0), ("last", 8, 7), ("mid", 8, 4), ("mid", 7, 3), ("3", 8, 3),
        ("99", 8, 7), ("-2", 8, 0), (" Last ", 8, 7), ("", 8, 4), (None, 8, 4),
        ("soon", 8, 4), (3, 8, 3), ("last", 1, 0), ("last", 0, 0),
    ])
    def test_resolution(self, spec, n_steps, expected):
        assert resolve_time_index(spec, n_steps) == expected


class TestScalars:
    def test_vectors_are_measured_by_magnitude(self):
        values = as_point_scalar(np.array([[3.0, 4.0, 0.0], [0.0, 0.0, 2.0]]))
        assert values.tolist() == [5.0, 2.0]
        assert values.dtype == np.float32

    def test_single_component_2d_array_is_flattened(self):
        assert as_point_scalar(np.array([[1.0], [2.0]])).tolist() == [1.0, 2.0]

    def test_range_ignores_nan_and_inf(self):
        assert finite_range(np.array([np.nan, 2.0, -1.0, np.inf])) == (-1.0, 2.0)

    def test_range_of_nothing_finite_is_none(self):
        assert finite_range(np.array([np.nan, np.nan])) is None
        assert finite_range(np.array([])) is None


class TestResolveView:
    def test_range_spans_the_timeline_not_just_the_shown_step(self, niederer_case, niederer_sim):
        view = resolve_view(niederer_case, field="Vm", time_spec="first")
        per_step = [np.asarray(niederer_sim.mesh(i).point_data["Vm"], dtype=np.float32) for i in range(8)]
        assert view.step == 0
        assert view.clim() == pytest.approx([min(a.min() for a in per_step), max(a.max() for a in per_step)])
        assert view.clim()[1] > per_step[0].max()

    def test_same_request_gives_the_same_answer(self, niederer_case):
        a = resolve_view(niederer_case, field="Vm", time_spec="mid", stride=3)
        b = resolve_view(niederer_case, field="Vm", time_spec="mid", stride=3)
        assert (a.step, a.steps, a.ranges) == (b.step, b.steps, b.ranges)

    @pytest.mark.parametrize("time, stride, steps, frame", [
        ("first", 1, tuple(range(8)), 0),
        ("last", 3, (0, 3, 6, 7), 3),
        ("mid", 3, (0, 3, 4, 6, 7), 2),
        ("3", 5, (0, 3, 5, 7), 1),
        ("first", 50, (0, 7), 0),
    ])
    def test_timeline_contains_the_shown_and_the_final_step(self, niederer_case, time, stride, steps, frame):
        view = resolve_view(niederer_case, field="Vm", time_spec=time, stride=stride)
        assert view.steps == steps
        assert view.frame == frame
        assert view.steps[view.frame] == view.step

    def test_active_field_joins_the_switchable_fields(self, niederer_case):
        view = resolve_view(niederer_case, field="Vm", fields=["activationTime", "Jsi"])
        assert view.fields == ("Vm", "activationTime", "Jsi")
        assert set(view.ranges) == {"Vm", "activationTime", "Jsi"}

    def test_unknown_field_renders_geometry_and_says_so(self, niederer_case, capsys):
        view = resolve_view(niederer_case, field="Vn", label="fig-typo")
        assert view.values() is None
        assert view.clim() is None
        assert not view.has_timeline
        err = capsys.readouterr().err
        assert "fig-typo" in err and "'Vn'" in err and "activationTime" in err

    def test_vector_field_by_magnitude(self, tmp_path):
        rng = np.random.default_rng(0)
        vectors = [rng.normal(size=(16, 3)) * scale for scale in (1.0, 3.0)]
        series = write_series(tmp_path / "vec", [plane(U=v) for v in vectors])

        view = resolve_view(series, field="U", time_spec="first")

        magnitudes = [np.linalg.norm(v, axis=1) for v in vectors]
        assert view.values().shape == (16,)
        assert np.allclose(view.values(), magnitudes[0], rtol=1e-6)
        assert view.clim() == pytest.approx([min(m.min() for m in magnitudes), max(m.max() for m in magnitudes)], rel=1e-6)

    def test_nan_values_do_not_poison_the_range_or_the_page(self, tmp_path):
        values = np.linspace(0.0, 1.0, 16)
        values[3] = np.nan
        series = write_series(tmp_path / "nan", [plane(T=values), plane(T=np.full(16, np.nan))])

        view = resolve_view(series, field="T", time_spec="first")
        out = tmp_path / "project" / "state" / "figures" / "fig.html"
        generate_html_figure(view, out, fig_id="fig")

        assert view.clim() == [0.0, 1.0]
        html = read_figure_html(out)
        assert html.range_on_load == [0.0, 1.0]
        assert np.isnan(html.values_on_load()[3])

    def test_field_that_is_never_finite_has_no_range(self, tmp_path):
        series = write_series(tmp_path / "allnan", [plane(T=np.full(16, np.nan))])
        view = resolve_view(series, field="T")
        assert view.clim() is None
        assert view.fields == ("T",)

    def test_cell_data_is_shown_on_points(self):
        view = resolve_view(DATA / "ref_block.vtu", field="elemTag")
        assert view.values().shape == (view.reference.n_points,)
        assert view.clim() is not None

    def test_cell_only_field_survives_decimation_in_both_outputs(self, tmp_path, screenshots):
        sphere = pv.Sphere(theta_resolution=40, phi_resolution=40)
        sphere.cell_data["pressure"] = sphere.cell_centers().points[:, 2]
        series = write_series(tmp_path / "cells", [sphere])
        figures = tmp_path / "project" / "state" / "figures"

        view = resolve_view(series, field="pressure", decimate="0.5")
        generate_html_figure(view, figures / "fig.html", fig_id="fig")
        generate_png_figure(view, figures / "fig.png", fig_id="fig")

        shot = screenshots.for_file("fig.png")
        html = read_figure_html(figures / "fig.html")
        assert shot.mesh["n_points"] < sphere.n_points
        assert shot.mesh["scalars_name"] == "pressure"
        assert np.allclose(html.values_on_load(), shot.mesh["scalars"])
        assert list(shot.mesh["clim"]) == pytest.approx(html.range_on_load)
        assert shot.mesh["clim"][0] < -0.4 and shot.mesh["clim"][1] > 0.4

    def test_steps_missing_the_field_are_left_out_of_the_timeline(self, tmp_path):
        setup = plane(conductivity=np.ones(16))
        solved = [plane(Vm=np.full(16, float(i))) for i in (1, 2, 3)]
        series = write_series(tmp_path / "setup", [setup, *solved])

        late = resolve_view(series, field="Vm", time_spec="last")
        early = resolve_view(series, field="Vm", time_spec="first")

        assert late.steps == (1, 2, 3)
        # The shown step is always displayable, even when it lacks the field.
        assert early.steps == (0, 1, 2, 3)
        assert early.values() is None
        assert early.clim() == [1.0, 3.0]

    def test_no_timesteps_is_an_error_that_names_the_source(self, tmp_path):
        series = tmp_path / "empty.vtk.series"
        series.write_text(json.dumps({"file-series-version": "1.0", "files": []}))
        with pytest.raises(Exception, match="empty.vtk.series"):
            resolve_view(series, field="Vm")


class TestFrameBudget:
    def test_small_timelines_are_untouched(self):
        assert cap_frames([0, 8, 16, 24], 10_000) == [0, 8, 16, 24]

    @pytest.mark.parametrize("values_per_frame, frames", [(10_000, 20), (40_000, 12), (90_000, 8), (150_000, 5)])
    def test_cap_depends_on_frame_size_and_keeps_both_ends(self, values_per_frame, frames):
        steps = list(range(0, 400, 4))
        capped = cap_frames(steps, values_per_frame)
        assert len(capped) == frames
        assert (capped[0], capped[-1]) == (steps[0], steps[-1])
        assert capped == sorted(set(capped))

    def test_shown_step_survives_the_cap(self, tmp_path):
        series = write_series(tmp_path / "long", [plane(T=np.full(16, float(i))) for i in range(30)])
        session = open_session(series)

        steps = timeline_steps(session, ("T",), 1, shown_step=13, values_per_frame=150_000)

        assert 13 in steps and steps[0] == 0 and steps[-1] == 29
        assert len(steps) == 6

    def test_capped_figure_still_opens_on_the_step_the_png_shows(self, tmp_path, monkeypatch, screenshots):
        monkeypatch.setattr(view_mod, "_FRAME_BUDGETS", ((0, 4),))
        series = write_series(tmp_path / "long", [plane(T=np.arange(16.0) + i) for i in range(12)])
        figures = tmp_path / "project" / "state" / "figures"

        view = resolve_view(series, field="T", time_spec="5")
        generate_html_figure(view, figures / "fig.html", fig_id="fig")
        generate_png_figure(view, figures / "fig.png", fig_id="fig")

        html = read_figure_html(figures / "fig.html")
        shot = screenshots.for_file("fig.png")
        assert html.time_indices == [0, 4, 5, 7, 11]
        assert html.step_on_load == 5
        assert np.allclose(html.values_on_load(), shot.mesh["scalars"])
        assert np.allclose(shot.mesh["scalars"], np.arange(16.0) + 5)
        assert list(shot.mesh["clim"]) == pytest.approx(html.range_on_load)


class TestVolumetricSource:
    def test_surface_of_a_volume_is_rendered_identically_in_html_and_png(self, tmp_path, screenshots):
        figures = tmp_path / "project" / "state" / "figures"
        view = resolve_view(DATA / "hexbeam.vtk", field="sample_point_scalars")
        generate_html_figure(view, figures / "beam.html", fig_id="beam")
        generate_png_figure(view, figures / "beam.png", fig_id="beam")

        html = read_figure_html(figures / "beam.html")
        shot = screenshots.for_file("beam.png")
        assert html.time_indices == []
        assert shot.mesh["n_points"] < 99, "expected the boundary surface, not the volume"
        assert np.allclose(html.values_on_load(), shot.mesh["scalars"])
        assert list(shot.mesh["clim"]) == pytest.approx(html.range_on_load)

    def test_rendering_does_not_add_arrays_to_the_loaded_dataset(self, tmp_path):
        rng = np.random.default_rng(1)
        series = write_series(tmp_path / "vec", [plane(U=rng.normal(size=(16, 3)))])
        view = resolve_view(series, field="U")
        before = sorted(view.session.dataset.mesh(0).point_data.keys())

        generate_png_figure(view, tmp_path / "project" / "state" / "figures" / "u.png", fig_id="u")

        assert sorted(view.session.dataset.mesh(0).point_data.keys()) == before


class TestMultiView:
    def test_overlay_follows_the_primary_in_time(self, tmp_path):
        primary = write_series(tmp_path / "a", [plane(T=np.full(16, float(i))) for i in range(4)], [0.0, 1.0, 2.0, 3.0])
        overlay = write_series(tmp_path / "b", [plane(W=np.full(16, 10.0 * i)) for i in range(2)], [0.0, 2.9])

        multi = resolve_multi_view(
            [{"src": primary, "field": "T"}, {"src": overlay, "field": "W"}], time_spec="last",
        )

        assert multi.primary.steps == (0, 1, 2, 3)
        assert multi.overlay_steps == ((0, 0, 1, 1),)
        assert multi.overlays[0].step == 1
        assert multi.overlays[0].clim() == [0.0, 10.0]

    def test_needs_a_source(self):
        with pytest.raises(ValueError):
            resolve_multi_view([])


class TestSessions:
    def test_a_source_is_loaded_once(self, niederer_case):
        assert open_session(niederer_case) is open_session(niederer_case)

    def test_a_changed_source_is_reloaded(self, tmp_path):
        series = write_series(tmp_path / "s", [plane(T=np.zeros(16))])
        first = open_session(series)
        stat = series.stat()
        os.utime(series, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        assert open_session(series) is not first

    def test_open_sessions_are_bounded(self, tmp_path):
        paths = [write_series(tmp_path / f"s{i}", [plane(T=np.zeros(16))]) for i in range(view_mod._MAX_OPEN_SESSIONS + 1)]
        sessions = [open_session(path) for path in paths]
        assert open_session(paths[-1]) is sessions[-1]
        assert open_session(paths[0]) is not sessions[0]

    def test_surfaces_stay_tied_to_their_step_when_the_cache_turns_over(self, tmp_path):
        count = view_mod._MAX_CACHED_SURFACES * 3
        series = write_series(tmp_path / "many", [plane(T=np.full(16, float(i))) for i in range(count)])
        session = open_session(series)
        for _ in range(2):
            for step in list(range(count)) + list(reversed(range(count))):
                assert session.fields_at(step).get("T")[0] == float(step)
        assert len(session._surfaces._items) <= view_mod._MAX_CACHED_SURFACES
