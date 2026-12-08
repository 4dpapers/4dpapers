"""Surface preparation, polyline simplification and decimation."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv

from fourdpapers.figures import mesh as mesh_mod
from fourdpapers.figures.mesh import (
    SURFACE_POINT_IDS, decimate_surface, has_polygon_cells, parse_decimate_spec,
    prepare_surface, rdp_simplify_xy,
)
from fourdpapers.figures.view import PointFields, values_on_reference

DATA = Path(__file__).parent / "data"


def sphere() -> pv.PolyData:
    mesh = pv.Sphere(theta_resolution=40, phi_resolution=40)
    mesh.point_data["height"] = mesh.points[:, 2].copy()
    return mesh


class TestPolylineSimplification:
    def test_straight_line_collapses_to_its_ends(self):
        xs = np.linspace(0.0, 10.0, 200).tolist()
        assert rdp_simplify_xy(xs, [2 * x + 1 for x in xs]) == ([0.0, 10.0], [1.0, 21.0])

    def test_corners_are_kept(self):
        xs = [0, 1, 2, 3, 4, 5, 6]
        ys = [0, 0, 0, 5, 0, 0, 0]
        assert rdp_simplify_xy(xs, ys) == ([0.0, 2.0, 3.0, 4.0, 6.0], [0.0, 0.0, 5.0, 0.0, 0.0])

    def test_detail_below_the_tolerance_is_dropped(self):
        xs = np.linspace(0.0, 1.0, 1001)
        ys = np.sin(2 * np.pi * xs) + 1e-6 * np.cos(900 * xs)
        sx, sy = rdp_simplify_xy(xs.tolist(), ys.tolist())
        assert 10 < len(sx) < 200
        assert np.max(np.abs(np.interp(xs, sx, sy) - ys)) < 0.005

    def test_closed_loop_with_coincident_ends(self):
        angles = np.linspace(0.0, 2 * np.pi, 400)
        sx, sy = rdp_simplify_xy(np.cos(angles).tolist(), np.sin(angles).tolist())
        assert 8 < len(sx) < 400

    @pytest.mark.parametrize("xs, ys", [
        ([0, 1], [0, 1]),
        (["a", "b", "c"], [1, 2, 3]),
        ([0, 1, 2], [0, 1]),
        ([0.0, 1.0, float("nan"), 3.0], [0.0, 1.0, 2.0, 3.0]),
        ([[0, 1], [2, 3], [4, 5]], [[0, 1], [2, 3], [4, 5]]),
    ])
    def test_input_that_cannot_be_simplified_is_returned_unchanged(self, xs, ys):
        assert rdp_simplify_xy(xs, ys) == (xs, ys)


class TestPrepareSurface:
    def test_volume_becomes_its_boundary(self):
        surface = prepare_surface(pv.read(DATA / "hexbeam.vtk"))
        assert isinstance(surface, pv.PolyData)
        assert has_polygon_cells(surface)
        assert "sample_point_scalars" in surface.point_data

    def test_line_mesh_keeps_its_lines(self):
        lines = pv.read(DATA / "track0.vtp")
        assert prepare_surface(lines) is lines
        assert not has_polygon_cells(lines)

    def test_none_stays_none(self):
        assert prepare_surface(None) is None


class TestDecimateSpec:
    @pytest.mark.parametrize("spec, expected", [
        (None, ("auto", None)), ("", ("auto", None)), ("auto", ("auto", None)), ("AUTO ", ("auto", None)),
        ("none", ("off", None)), ("off", ("off", None)), ("0", ("off", None)), ("false", ("off", None)),
        ("0.0", ("off", None)), ("-1", ("off", None)),
        ("0.75", ("ratio", 0.75)), ("5", ("ratio", 0.99)), ("lots", ("auto", None)),
    ])
    def test_parsing(self, spec, expected):
        assert parse_decimate_spec(spec) == expected


class TestDecimation:
    def test_ratio_removes_triangles_and_keeps_a_map_to_the_source_points(self):
        source = sphere()
        result = decimate_surface(source, "0.5", label="t")

        assert result is not source
        assert result.n_cells < 0.6 * source.n_cells
        ids = np.asarray(result.point_data[SURFACE_POINT_IDS])
        assert np.allclose(source.points[ids], result.points)
        assert list(result.point_data.keys()) == [SURFACE_POINT_IDS]

    def test_values_of_any_step_are_read_through_the_map(self):
        source = sphere()
        reference = decimate_surface(source, "0.5", label="t")
        later = source.copy()
        later.points[:, 0] += 10.0  # a deforming mesh: same topology, moved points
        later.point_data["height"] = source.point_data["height"] * 3.0

        values = values_on_reference(reference, PointFields(later), "height")

        ids = np.asarray(reference.point_data[SURFACE_POINT_IDS])
        assert np.allclose(values, 3.0 * source.point_data["height"][ids])

    def test_values_are_interpolated_when_the_topology_changed(self):
        reference = sphere()
        finer = pv.Sphere(theta_resolution=80, phi_resolution=80)
        finer.point_data["height"] = finer.points[:, 2].copy()

        values = values_on_reference(reference, PointFields(finer), "height")

        assert values.shape == (reference.n_points,)
        assert np.allclose(values, reference.points[:, 2], atol=0.02)

    def test_quads_are_decimated_too(self, niederer_sim):
        quads = niederer_sim.mesh(0)
        result = decimate_surface(quads, "0.5", label="t")
        assert result.n_points < quads.n_points

    def test_off_and_small_meshes_are_returned_untouched(self):
        source = sphere()
        assert decimate_surface(source, "none") is source
        assert decimate_surface(source, "auto") is source

    def test_auto_reduces_to_the_face_target(self, monkeypatch):
        monkeypatch.setattr(mesh_mod, "DECIMATE_TARGET_FACES", 800)
        source = sphere()
        result = decimate_surface(source, "auto", label="t")
        assert 0 < result.n_cells <= 1.1 * 800

    def test_line_mesh_is_not_decimated(self):
        lines = pv.read(DATA / "track0.vtp")
        assert decimate_surface(lines, "0.9") is lines


class TestDecimationDiskCache:
    def test_only_real_decimation_is_cached(self, tmp_path):
        decimate_surface(sphere(), "none", cache_dir=tmp_path)
        decimate_surface(sphere(), "auto", cache_dir=tmp_path)
        assert not tmp_path.exists() or list(tmp_path.iterdir()) == []

        decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path)
        assert len(list(tmp_path.iterdir())) == 1

    def test_entry_is_keyed_on_geometry_not_on_field_values(self, tmp_path):
        first = sphere()
        second = sphere()
        second.point_data["height"] = second.point_data["height"] * -7.0

        a = decimate_surface(first, "0.5", label="t", cache_dir=tmp_path)
        b = decimate_surface(second, "0.5", label="t", cache_dir=tmp_path)

        assert len(list(tmp_path.iterdir())) == 1
        assert np.array_equal(a.points, b.points)
        ids = np.asarray(b.point_data[SURFACE_POINT_IDS])
        assert np.allclose(values_on_reference(b, PointFields(second), "height"), second.point_data["height"][ids])

    def test_hit_does_not_decimate_again(self, tmp_path, monkeypatch):
        decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path)

        def fail(*args, **kwargs):
            raise AssertionError("decimated again despite a cache entry")

        monkeypatch.setattr(mesh_mod, "_reduce_faces", fail)
        assert decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path).n_cells < sphere().n_cells

    def test_different_ratio_or_geometry_gets_its_own_entry(self, tmp_path):
        decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path)
        decimate_surface(sphere(), "0.8", label="t", cache_dir=tmp_path)
        moved = sphere()
        moved.points[:, 0] += 1.0
        decimate_surface(moved, "0.5", label="t", cache_dir=tmp_path)
        assert len(list(tmp_path.iterdir())) == 3

    def test_corrupt_entry_is_replaced(self, tmp_path):
        decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path)
        entry = next(tmp_path.iterdir())
        entry.write_text("not a mesh")

        result = decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path)

        assert result.n_cells < sphere().n_cells
        assert pv.read(next(tmp_path.iterdir())).n_points == result.n_points

    def test_cache_is_pruned_oldest_first(self, tmp_path, monkeypatch):
        decimate_surface(sphere(), "0.5", label="t", cache_dir=tmp_path)
        old_entry = next(tmp_path.iterdir())
        os.utime(old_entry, (1_000_000, 1_000_000))
        legacy = tmp_path / "0123abcd.vtk"
        legacy.write_text("entry of a previous cache layout")
        monkeypatch.setattr(mesh_mod, "_DISK_CACHE_MAX_BYTES", old_entry.stat().st_size + 10)

        decimate_surface(sphere(), "0.8", label="t", cache_dir=tmp_path)

        remaining = list(tmp_path.iterdir())
        assert len(remaining) == 1
        assert remaining[0] != old_entry and remaining[0] != legacy
