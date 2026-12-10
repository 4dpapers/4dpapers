"""Multi-block datasets are joined at the nodes their blocks share (issue 22).

Each case is two unit hexahedra side by side, sharing the face x = 1: 12
distinct nodes, 10 boundary faces. Written as two Exodus element blocks, two
CGNS zones and two parts of a PVD step.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv

from fourdpapers.readers import open_dataset
from fourdpapers.readers._blocks import MERGE_TOLERANCE, combine

sys.path.insert(0, str(Path(__file__).parent / "data"))
from handbuilt_generation import Zone, write_cgns, write_exodus  # noqa: E402

UNIT = np.array(
    [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=float
)
INTERFACE = {(1.0, y, z) for y in (0.0, 1.0) for z in (0.0, 1.0)}


def hexahedron(offset: float = 0.0, scale: float = 1.0) -> pv.UnstructuredGrid:
    points = (UNIT + [offset, 0, 0]) * scale
    return pv.UnstructuredGrid({pv.CellType.HEXAHEDRON: np.arange(8).reshape(1, 8)}, points)


def surface(mesh: pv.DataSet) -> pv.PolyData:
    return mesh.extract_surface(algorithm="dataset_surface")


def by_position(mesh: pv.DataSet, name: str, digits: int = 9) -> dict[tuple, list]:
    """Every value of point field `name`, keyed by the rounded position of its point."""
    found: dict[tuple, list] = {}
    for point, value in zip(np.asarray(mesh.points), np.asarray(mesh.point_data[name])):
        found.setdefault(tuple(np.round(point, digits).tolist()), []).append(np.asarray(value).tolist())
    return found


def assert_joined(mesh: pv.DataSet, scale: float = 1.0) -> None:
    """12 nodes, each once; 10 boundary faces, none of them on the interface."""
    assert mesh.n_points == 12
    assert len({tuple(p) for p in np.round(np.asarray(mesh.points) / scale, 9).tolist()}) == 12
    faces = surface(mesh)
    assert faces.n_cells == 10
    centres = faces.cell_centers().points / scale
    assert not np.any(np.isclose(centres[:, 0], 1.0)), "a face between the blocks is in the surface"
    assert mesh.volume == pytest.approx(2.0 * scale**3)


# ── the three families ─────────────────────────────────────────────────────

GRID = np.array([[x, y, z] for z in (0, 1) for y in (0, 1) for x in (0, 1, 2)], dtype=float)


def _hex_ids(x0: int) -> list[int]:
    at = {tuple(p): i for i, p in enumerate(GRID.astype(int).tolist())}
    return [at[(x0 + x, y, z)] for x, y, z in UNIT.astype(int).tolist()]


@pytest.fixture
def two_block_exodus(tmp_path) -> Path:
    path = tmp_path / "two_blocks.exo"
    blocks = [np.array([_hex_ids(0)]) + 1, np.array([_hex_ids(1)]) + 1]
    write_exodus(str(path), [0.0, 1.0], points=GRID, blocks=blocks)
    return path


def _zones(pressure) -> list[Zone]:
    """Two CGNS zones; `pressure(points, zone, step)` gives a zone's vertex values."""
    zones = []
    for k in range(2):
        points = UNIT + [k, 0, 0]
        zones.append(Zone(f"Zone{k + 1}", points, np.arange(1, 9).reshape(1, 8),
                          [pressure(points, k, step) for step in range(2)]))
    return zones


def _two_zone_cgns(directory: Path, pressure) -> Path:
    path = directory / "two_zones.cgns"
    write_cgns(str(path), [0.0, 1.0], _zones(pressure))
    return path


def _pvd(directory: Path, steps: list[list[pv.DataSet]], suffix: str = ".vtu") -> Path:
    """A PVD collection whose step i is made of the parts in steps[i]."""
    entries = []
    for i, parts in enumerate(steps):
        for k, part in enumerate(parts):
            name = f"s{i}_p{k}{suffix}"
            part.save(str(directory / name))
            entries.append(f'<DataSet timestep="{float(i)}" part="{k}" file="{name}"/>')
    path = directory / "run.pvd"
    path.write_text(
        '<?xml version="1.0"?><VTKFile type="Collection" version="0.1"><Collection>'
        + "".join(entries) + "</Collection></VTKFile>"
    )
    return path


def _with_point_field(mesh: pv.DataSet, name: str, values) -> pv.DataSet:
    mesh.point_data[name] = values
    return mesh


def test_exodus_element_blocks_share_their_interface_nodes(two_block_exodus):
    with open_dataset(two_block_exodus) as ds:
        for step in range(ds.n_steps):
            mesh = ds.mesh(step)
            assert_joined(mesh)
            assert np.asarray(mesh.point_data["temperature"]).tolist() == [300.0 + 10 * step] * 12
            # Cell data stays with its cell: block 2 carries 100 more than block 1.
            by_cell = dict(zip(np.round(mesh.cell_centers().points[:, 0], 9), mesh.cell_data["stress"]))
            assert by_cell == {0.5: 5.0 * step, 1.5: 5.0 * step + 100.0}


def test_cgns_zones_share_their_interface_nodes(tmp_path):
    path = _two_zone_cgns(tmp_path, lambda points, zone, step: 10 * points[:, 0] + step)
    with open_dataset(path) as ds:
        for step in range(ds.n_steps):
            mesh = ds.mesh(step)
            assert_joined(mesh)
            for (x, _, _), values in by_position(mesh, "Pressure").items():
                assert values == [10 * x + step]


def test_pvd_parts_share_their_interface_nodes(tmp_path):
    steps = [
        [_with_point_field(hexahedron(k), "p", (UNIT[:, 0] + k) * 10 + i) for k in range(2)]
        for i in range(2)
    ]
    with open_dataset(_pvd(tmp_path, steps)) as ds:
        for step in range(ds.n_steps):
            mesh = ds.mesh(step)
            assert_joined(mesh)
            assert {key: v for key, v in by_position(mesh, "p").items() if key in INTERFACE} == {
                key: [10.0 + step] for key in INTERFACE
            }


# ── point and cell data through the merge ──────────────────────────────────


def test_vector_and_integer_point_fields_keep_their_values(tmp_path):
    def part(k):
        mesh = hexahedron(k)
        points = np.asarray(mesh.points)
        mesh.point_data["U"] = np.column_stack([points[:, 0], -points[:, 1], points[:, 2] * 2])
        mesh.point_data["node"] = (points @ [100, 10, 1]).astype(np.int32)
        mesh.cell_data["block"] = np.array([k * 7], dtype=np.int32)
        return mesh

    with open_dataset(_pvd(tmp_path, [[part(0), part(1)]])) as ds:
        mesh = ds.mesh(0)
        assert_joined(mesh)
        points = np.asarray(mesh.points)
        assert np.array_equal(mesh.point_data["U"], np.column_stack([points[:, 0], -points[:, 1], points[:, 2] * 2]))
        assert np.asarray(mesh.point_data["node"]).dtype.kind == "i"
        assert np.array_equal(mesh.point_data["node"], (points @ [100, 10, 1]).astype(np.int32))
        assert np.asarray(mesh.cell_data["block"]).tolist() == [0, 7]


def test_a_field_one_block_lacks_takes_the_other_blocks_value_on_the_interface(tmp_path):
    first = _with_point_field(hexahedron(0), "only_first", UNIT[:, 0] + 1.0)
    second = hexahedron(1)
    with open_dataset(_pvd(tmp_path, [[first, second]])) as ds:
        mesh = ds.mesh(0)
        assert_joined(mesh)
        values = by_position(mesh, "only_first")
        assert all(values[key] == [2.0] for key in INTERFACE)
        far = [v for (x, _, _), v in values.items() if x == 2.0]
        assert len(far) == 4 and all(np.isnan(v[0]) for v in far)


@pytest.mark.parametrize("kind", ["float", "integer"])
def test_a_field_discontinuous_across_the_interface_keeps_both_values(tmp_path, kind):
    """Neither copy of an interface node is averaged away or dropped: the
    blocks stay apart, each with its own values."""
    dtype = np.float64 if kind == "float" else np.int32
    parts = [_with_point_field(hexahedron(k), "material", np.full(8, k + 1, dtype=dtype)) for k in range(2)]
    with open_dataset(_pvd(tmp_path, [parts])) as ds:
        mesh = ds.mesh(0)
        assert mesh.n_points == 16
        values = by_position(mesh, "material")
        assert all(sorted(values[key]) == [1, 2] for key in INTERFACE)


def test_a_discontinuous_cgns_zone_interface_is_kept_as_stored(tmp_path):
    path = _two_zone_cgns(tmp_path, lambda points, zone, step: np.full(8, 100.0 * zone + step))
    with open_dataset(path) as ds:
        mesh = ds.mesh(1)
        assert mesh.n_points == 16
        assert all(sorted(by_position(mesh, "Pressure")[key]) == [1.0, 101.0] for key in INTERFACE)


def test_values_within_the_value_tolerance_are_one_node(tmp_path):
    parts = [_with_point_field(hexahedron(k), "p", np.full(8, 1000.0 + k * 1e-7)) for k in range(2)]
    with open_dataset(_pvd(tmp_path, [parts])) as ds:
        mesh = ds.mesh(0)
        assert_joined(mesh)
        assert all(by_position(mesh, "p")[key] == [1000.0] for key in INTERFACE)


# ── across time steps ──────────────────────────────────────────────────────


def _stepped_parts(jump_at: int | None, n_steps: int = 3) -> list[list[pv.DataSet]]:
    """Two hexahedra per step with point field p = 10 x; from step `jump_at`
    on, the second block carries 50 more, so p differs across the interface."""
    def part(k, step):
        jump = 50 if jump_at is not None and step >= jump_at else 0
        return _with_point_field(hexahedron(k), "p", (UNIT[:, 0] + k) * 10 + k * jump)

    return [[part(0, step), part(1, step)] for step in range(n_steps)]


@pytest.mark.parametrize("first_read", [0, 2])
def test_a_field_that_differs_at_any_step_leaves_every_step_unjoined(tmp_path, first_read):
    """The field agrees at steps 0 and 1 and differs at step 2: no step is
    joined, every step has the same 16 points, and both values are kept."""
    with open_dataset(_pvd(tmp_path, _stepped_parts(jump_at=2)), cache_size=0) as ds:
        ds.mesh(first_read)
        meshes = [ds.mesh(step) for step in range(ds.n_steps)]
        assert [m.n_points for m in meshes] == [16, 16, 16]
        assert all(np.array_equal(m.points, meshes[0].points) for m in meshes)
        assert all(sorted(by_position(meshes[0], "p")[key]) == [10.0, 10.0] for key in INTERFACE)
        assert all(sorted(by_position(meshes[2], "p")[key]) == [10.0, 60.0] for key in INTERFACE)
        assert surface(meshes[0]).n_cells == 12
        assert ds.field_range("p") == (0.0, 70.0)


def test_a_field_that_agrees_at_every_step_joins_every_step(tmp_path):
    with open_dataset(_pvd(tmp_path, _stepped_parts(jump_at=None)), cache_size=0) as ds:
        meshes = [ds.mesh(step) for step in (2, 0, 1)]
        for mesh in meshes:
            assert_joined(mesh)
            assert np.array_equal(mesh.points, meshes[0].points)
            assert all(by_position(mesh, "p")[key] == [10.0] for key in INTERFACE)


def test_the_decision_reads_every_step_once_then_reads_stay_lazy(tmp_path):
    with open_dataset(_pvd(tmp_path, _stepped_parts(jump_at=None, n_steps=5)), cache_size=0) as ds:
        reads: list[int] = []
        original = ds._read
        ds._read = lambda step: reads.append(step) or original(step)
        ds.mesh(3)
        assert sorted(reads) == [0, 1, 2, 3, 4]
        reads.clear()
        ds.mesh(1)
        assert reads == [1]


def test_blocks_that_slide_apart_later_are_never_joined(tmp_path):
    """The interface nodes coincide at step 0 only: one map does not fit every
    step, so no step is joined, and the point count never changes."""
    steps = []
    for step in range(3):
        second = hexahedron(1)
        second.points = np.asarray(second.points) + [0, 0.25 * step, 0]
        steps.append([hexahedron(0), second])
    with open_dataset(_pvd(tmp_path, steps)) as ds:
        assert [ds.mesh(step).n_points for step in range(3)] == [16, 16, 16]


def test_each_block_layout_of_a_changing_topology_has_its_own_map(tmp_path):
    """Step 1 refines the second block (12 points instead of 8): both steps
    are joined, each with the map of its own layout."""
    refined = pv.merge([hexahedron(1), hexahedron(2)])
    assert refined.n_points == 12
    steps = [[hexahedron(0), hexahedron(1)], [hexahedron(0), refined]]
    with open_dataset(_pvd(tmp_path, steps)) as ds:
        assert_joined(ds.mesh(0))
        mesh = ds.mesh(1)
        assert mesh.n_points == 16 and surface(mesh).n_cells == 14


def test_every_step_of_a_static_mesh_has_the_same_points_in_the_same_order(two_block_exodus):
    with open_dataset(two_block_exodus) as ds:
        first, last = ds.mesh(0), ds.mesh(ds.n_steps - 1)
        assert np.array_equal(first.points, last.points)
        assert np.array_equal(first.GetCells().GetConnectivityArray(), last.GetCells().GetConnectivityArray())


def test_a_moving_two_block_mesh_moves_point_for_point(tmp_path):
    def moved(points, step):
        x, y, z = points.T
        return np.column_stack([x + 0.1 * step * y, y * (1 + 0.2 * step), z + 0.05 * step * x * x])

    steps = []
    for step in range(3):
        parts = []
        for k in range(2):
            mesh = hexahedron(k)
            mesh.points = moved(np.asarray(mesh.points), step)
            parts.append(_with_point_field(mesh, "p", np.full(8, float(step))))
        steps.append(parts)
    with open_dataset(_pvd(tmp_path, steps)) as ds:
        rest = np.asarray(ds.mesh(0).points)
        connectivity = np.asarray(ds.mesh(0).GetCells().GetConnectivityArray())
        for step in range(3):
            mesh = ds.mesh(step)
            assert mesh.n_points == 12
            assert np.allclose(mesh.points, moved(rest, step))
            assert np.array_equal(mesh.GetCells().GetConnectivityArray(), connectivity)
            assert surface(mesh).n_cells == 10


# ── what is left alone ─────────────────────────────────────────────────────


def test_a_single_block_with_coincident_points_is_unchanged(tmp_path):
    """Two hexahedra in one file, each with its own nodes: one block, as stored."""
    apart = pv.merge([hexahedron(0), hexahedron(1)], merge_points=False)
    apart.point_data["p"] = np.arange(16.0)
    apart.save(str(tmp_path / "one.vtu"))
    pv.MultiBlock([apart]).save(str(tmp_path / "one.vtm"))
    for name in ("one.vtu", "one.vtm"):
        with open_dataset(tmp_path / name) as ds:
            mesh = ds.mesh(0)
            assert mesh.n_points == 16
            assert np.array_equal(mesh.points, apart.points)
            assert np.array_equal(mesh.point_data["p"], apart.point_data["p"])
    assert combine([apart]) is apart


def test_coincident_points_inside_one_block_of_many_stay_apart(tmp_path):
    doubled = pv.merge([hexahedron(0), hexahedron(0)], merge_points=False)
    with open_dataset(_pvd(tmp_path, [[doubled, hexahedron(1)]])) as ds:
        # The interface nodes are doubled in the first block: which copy the
        # second block's node belongs to is ambiguous, so none is fused.
        assert ds.mesh(0).n_points == 24


@pytest.mark.parametrize("scale", [1e-6, 1.0, 1e6])
def test_the_tolerance_follows_the_size_of_the_dataset(tmp_path, scale):
    """Coordinates a few ulps apart are one node at any scale."""
    second = hexahedron(1, scale)
    second.points = np.asarray(second.points) * (1 + 4 * np.finfo(float).eps)
    with open_dataset(_pvd(tmp_path, [[hexahedron(0, scale), second]])) as ds:
        assert_joined(ds.mesh(0), scale)


@pytest.mark.parametrize("scale", [1e-6, 1.0, 1e6])
def test_blocks_that_touch_at_distinct_close_nodes_are_not_fused(tmp_path, scale):
    """A gap of 10x the tolerance, far below any edge of this coarse mesh: two
    nodes, not one."""
    diagonal = np.sqrt(4 + 1 + 1)
    gap = 10 * MERGE_TOLERANCE * diagonal
    second = hexahedron(1 + gap, scale)
    with open_dataset(_pvd(tmp_path, [[hexahedron(0, scale), second]])) as ds:
        assert ds.mesh(0).n_points == 16


def test_polydata_parts_share_their_edge(tmp_path):
    square = pv.PolyData(np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float), faces=[4, 0, 1, 2, 3])
    other = square.translate((1, 0, 0), inplace=False)
    with open_dataset(_pvd(tmp_path, [[square, other]], suffix=".vtp")) as ds:
        mesh = ds.mesh(0)
        assert isinstance(mesh, pv.PolyData)
        assert mesh.n_points == 6 and mesh.n_cells == 2
        assert mesh.area == pytest.approx(2.0)
        # The shared edge is interior: the boundary is the outline of a 2x1 rectangle.
        edges = mesh.extract_feature_edges(boundary_edges=True, feature_edges=False, manifold_edges=False)
        assert edges.n_cells == 6


def test_polyhedral_parts_share_their_faces(tmp_path):
    def polyhedron(offset):
        faces = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]
        cell = [len(faces)] + [v for face in faces for v in (len(face), *face)]
        stream = [len(cell)] + cell
        return pv.UnstructuredGrid(stream, [pv.CellType.POLYHEDRON], UNIT + [offset, 0, 0])

    with open_dataset(_pvd(tmp_path, [[polyhedron(0), polyhedron(1)]])) as ds:
        assert_joined(ds.mesh(0))
