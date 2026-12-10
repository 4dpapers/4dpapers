"""The readers contract: what every dataset promises, whatever its format."""
from __future__ import annotations

import gc
import shutil
import weakref
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pytest
import pyvista as pv

from fourdpapers import readers
from fourdpapers.readers import (
    Dataset,
    Fields,
    ReaderError,
    UnsupportedFormat,
    open_dataset,
)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"
NIEDERER_DATA = REPO / "examples" / "niederer" / "data"
NIEDERER_SERIES = NIEDERER_DATA / "niederer" / "niederer.vtk.series"

NIEDERER_FIELDS = ("Jsi", "Vm", "activationTime", "externalStimulusCurrent", "ionicCurrent")
HEX_POINT = ("random_scalar", "velocity_vector")
SLAB_CELL = (
    "Epicardium-Endocardium-Front wall-Back wall-Base up-Base down-Myocardium-gmsh:bounding_entities",
    "gmsh:geometrical",
    "gmsh:physical",
)


class Case(NamedTuple):
    path: str
    n_steps: int
    n_points: int
    n_cells: int
    point: tuple[str, ...]
    cell: tuple[str, ...]


# Measured from the committed files; counts and names are for step 0.
CASES = [
    Case("tests/data/airplane.ply", 1, 1335, 2452, (), ()),
    Case("tests/data/base.stl", 1, 49, 47, (), ()),
    Case("tests/data/fiber_directions.xdmf", 1, 11444, 45304, ("fiber", "sheet", "sheet_normal"), ()),
    Case("tests/data/hex_static.cgns", 1, 8, 1, ("Pressure",), ()),
    Case("tests/data/hex_transient.cgns", 3, 8, 1, ("Pressure",), ()),
    Case("tests/data/hex_transient.exo", 3, 8, 1, ("temperature",), ("ObjectId", "stress")),
    Case("tests/data/hexbeam.vtk", 1, 99, 40, ("VTKorigID", "sample_point_scalars"), ("sample_cell_scalars",)),
    Case("tests/data/openfoam_tiny/decomposed/tiny.foam", 3, 12, 2, ("T",), ("T",)),
    Case("tests/data/openfoam_tiny/reconstructed/tiny.foam", 3, 12, 2, ("T",), ("T",)),
    Case("tests/data/openfoam_real/decomposed/case.foam", 4, 125, 64, ("T", "U"), ("T", "U")),
    Case("tests/data/openfoam_real/reconstructed/case.foam", 4, 125, 64, ("T", "U"), ("T", "U")),
    # The volume part and the three patch parts share their boundary nodes: the 125 of the case.
    Case("tests/data/openfoam_real/ensight/case.case", 4, 125, 160, (), ("T", "U")),
    Case("tests/data/real_formats/box.cgns", 1, 62, 184, (), ()),
    Case("tests/data/pvd_example", 1, 11444, 45304, ("fiber",), ()),
    Case("tests/data/pvd_example/bi_ventricular_fiber.pvd", 1, 11444, 45304, ("fiber",), ()),
    Case("tests/data/pvd_example/bi_ventricular_fiber000000.vtu", 1, 11444, 45304, ("fiber",), ()),
    Case("tests/data/rectilinear.vtk", 1, 18144, 16146, (), ("Random Data",)),
    Case("tests/data/ref_block.vtu", 1, 27, 40, (), ("elemTag", "fiber", "sheet")),
    Case("tests/data/slab_cubic.msh", 1, 589, 2856, ("gmsh:dim_tags",), SLAB_CELL),
    Case("tests/data/sphere.obj", 1, 2562, 5120, ("Normals",), ("GroupIds",)),
    Case("tests/data/test_data.hdf5", 1, 8, 8, ("pressure", "temperature"), ()),
    Case("tests/data/test_data.med", 1, 8, 1, HEX_POINT, ("pressure",)),
    Case("tests/data/test_data.msh", 1, 8, 1, ("gmsh:dim_tags", *HEX_POINT), ("gmsh:geometrical", "pressure")),
    Case("tests/data/test_data.vtk", 1, 8, 1, HEX_POINT, ("pressure",)),
    Case("tests/data/test_data.vtu", 1, 8, 1, HEX_POINT, ("pressure",)),
    Case("tests/data/test_data.xdmf", 1, 8, 1, HEX_POINT, ("pressure",)),
    Case("tests/data/test_geo.ply", 1, 8, 8, (), ()),
    Case("tests/data/track0.vtp", 1, 36, 20, ("U", "k", "p"), ()),
    Case("examples/niederer/data/niederer", 8, 11052, 11050, NIEDERER_FIELDS, NIEDERER_FIELDS),
    Case("examples/niederer/data/niederer/niederer.vtk.series", 8, 11052, 11050, NIEDERER_FIELDS, NIEDERER_FIELDS),
    *(
        Case(f"examples/niederer/data/niederer/niederer_00{i}.vtp", 1, 11052, 11050, NIEDERER_FIELDS, NIEDERER_FIELDS)
        for i in range(8)
    ),
]

# Committed next to the datasets but not datasets themselves.
NOT_DATASETS = [
    "tests/data/dataset_generation.py",
    "tests/data/example_graph.json",
    "tests/data/fiber_directions.h5",
    "tests/data/handbuilt_generation.py",
    "tests/data/real_formats/README.md",
    "tests/data/real_formats/box.geo",
    "tests/data/test_data.h5",
    "examples/niederer/data/niederer/README.md",
    "examples/niederer/data/plots/README.md",
    "examples/niederer/data/plots/niederer_signal.json",
]


@pytest.mark.parametrize("case", CASES, ids=[c.path for c in CASES])
def test_committed_fixture_loads_exactly(case: Case):
    with open_dataset(REPO / case.path) as ds:
        mesh = ds.mesh(0)
        assert ds.n_steps == case.n_steps
        assert len(ds.time_steps) == case.n_steps
        assert (mesh.n_points, mesh.n_cells) == (case.n_points, case.n_cells)
        assert ds.fields(0) == Fields(point=case.point, cell=case.cell)


@pytest.mark.parametrize("rel", NOT_DATASETS)
def test_non_dataset_file_is_an_unsupported_format(rel: str):
    with pytest.raises(UnsupportedFormat):
        open_dataset(REPO / rel)


def test_every_committed_fixture_is_accounted_for():
    known = {c.path for c in CASES} | set(NOT_DATASETS)
    unknown = []
    for root in (DATA, NIEDERER_DATA):
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(REPO).as_posix()
            # The files of a solver case are read through its marker (.foam, .case).
            inside_foam_case = (
                ("openfoam_tiny" in path.parts or "openfoam_real" in path.parts)
                and path.suffix not in (".foam", ".case")
            )
            if path.is_file() and not inside_foam_case and "__pycache__" not in path.parts:
                if rel not in known and path.name != ".DS_Store":
                    unknown.append(rel)
    assert unknown == []


def test_niederer_time_steps_are_an_immutable_tuple_of_floats():
    with open_dataset(NIEDERER_SERIES) as ds:
        assert isinstance(ds.time_steps, tuple)
        assert all(isinstance(t, float) for t in ds.time_steps)
        assert ds.time_steps[0] == pytest.approx(0.00499484)
        assert ds.time_steps[-1] == pytest.approx(0.0400007)
        assert list(ds.time_steps) == sorted(ds.time_steps)


def test_error_types_are_value_errors():
    assert issubclass(ReaderError, ValueError)
    assert issubclass(UnsupportedFormat, ReaderError)


ONE_PER_FAMILY = [
    "tests/data/hexbeam.vtk",
    "tests/data/test_data.hdf5",
    "tests/data/fiber_directions.xdmf",
    "tests/data/pvd_example/bi_ventricular_fiber.pvd",
    "tests/data/pvd_example",
    "tests/data/hex_transient.cgns",
    "tests/data/hex_transient.exo",
    "tests/data/openfoam_tiny/reconstructed/tiny.foam",
    "tests/data/openfoam_tiny/decomposed/tiny.foam",
    "examples/niederer/data/niederer/niederer.vtk.series",
]


@pytest.mark.parametrize("rel", ONE_PER_FAMILY)
def test_out_of_range_and_negative_steps_raise_index_error(rel: str):
    with open_dataset(REPO / rel) as ds:
        for step in (-1, ds.n_steps, ds.n_steps + 7):
            with pytest.raises(IndexError):
                ds.mesh(step)
            with pytest.raises(IndexError):
                ds.fields(step)


@pytest.mark.parametrize("rel", ONE_PER_FAMILY)
def test_reading_after_close_raises(rel: str):
    ds = open_dataset(REPO / rel)
    ds.mesh(0)
    ds.close()
    ds.close()
    with pytest.raises(ReaderError, match="closed"):
        ds.mesh(0)


def test_context_manager_closes_the_dataset():
    with open_dataset(DATA / "hexbeam.vtk") as ds:
        assert isinstance(ds, Dataset)
    with pytest.raises(ReaderError, match="closed"):
        ds.mesh(0)


def test_mesh_is_the_same_object_while_cached():
    with open_dataset(NIEDERER_SERIES) as ds:
        assert ds.mesh(3) is ds.mesh(3)


def test_cache_is_bounded_and_drops_the_least_recently_used_step():
    with open_dataset(NIEDERER_SERIES, cache_size=2) as ds:
        first = ds.mesh(0)
        second = weakref.ref(ds.mesh(1))
        assert ds.mesh(0) is first  # touch 0, so 1 is now the oldest
        ds.mesh(2)
        gc.collect()
        assert second() is None, "the evicted mesh is still referenced by the dataset"
        assert ds.mesh(0) is first


def test_unbounded_cache_keeps_every_mesh_alive():
    with open_dataset(NIEDERER_SERIES, cache_size=None) as ds:
        meshes = [ds.mesh(i) for i in range(ds.n_steps)]
        assert all(ds.mesh(i) is m for i, m in enumerate(meshes))


def test_fields_reports_point_and_cell_names_separately():
    with open_dataset(DATA / "hexbeam.vtk") as ds:
        fields = ds.fields(0)
    assert fields.point == ("VTKorigID", "sample_point_scalars")
    assert fields.cell == ("sample_cell_scalars",)


def _write_series(directory: Path, frames: list[pv.DataSet], suffix: str = ".vtu") -> Path:
    import json

    entries = []
    for i, frame in enumerate(frames):
        name = f"frame_{i}{suffix}"
        frame.save(str(directory / name))
        entries.append({"name": name, "time": float(i)})
    series = directory / f"run{suffix}.series"
    series.write_text(json.dumps({"file-series-version": "1.0", "files": entries}))
    return series


@pytest.fixture
def late_field_series(tmp_path: Path) -> Path:
    """Three steps; `Vm` exists only from step 1 on, `setup` only at step 0."""
    base = pv.read(str(DATA / "test_data.vtu"))
    frames = []
    for i in range(3):
        frame = base.copy()
        frame.clear_data()
        if i == 0:
            frame.point_data["setup"] = np.ones(frame.n_points)
        else:
            frame.point_data["Vm"] = np.full(frame.n_points, 10.0 * i)
            frame.cell_data["Vm"] = np.full(frame.n_cells, 10.0 * i)
        frames.append(frame)
    return _write_series(tmp_path, frames)


def test_fields_without_a_step_is_the_union_over_all_steps(late_field_series: Path):
    with open_dataset(late_field_series) as ds:
        assert ds.fields(0) == Fields(point=("setup",), cell=())
        assert ds.fields(2) == Fields(point=("Vm",), cell=("Vm",))
        assert ds.fields() == Fields(point=("Vm", "setup"), cell=("Vm",))


def test_field_range_spans_all_steps_by_default():
    with open_dataset(NIEDERER_SERIES) as ds:
        lo, hi = ds.field_range("Vm")
        lo3, hi3 = ds.field_range("Vm", steps=[3])
    assert (lo, hi) == pytest.approx((-1.9636176128298103e-15, 1.4762599468231201))
    assert (lo3, hi3) == pytest.approx((-1.9636176128298103e-15, 1.4404425621032715))
    assert hi > hi3


def test_field_range_prefers_point_data_and_can_be_told_to_use_cells():
    with open_dataset(NIEDERER_SERIES) as ds:
        assert ds.field_range("Vm")[1] == pytest.approx(1.4762599468231201)
        assert ds.field_range("Vm", association="cell")[1] == pytest.approx(1.4770699739456177)


def test_field_range_skips_steps_that_lack_the_field(late_field_series: Path):
    with open_dataset(late_field_series) as ds:
        assert ds.field_range("Vm") == (10.0, 20.0)
        assert ds.field_range("Vm", steps=[0, 1]) == (10.0, 10.0)


def test_field_range_of_an_unknown_field_is_a_key_error(late_field_series: Path):
    with open_dataset(late_field_series) as ds:
        with pytest.raises(KeyError, match="nope"):
            ds.field_range("nope")
        with pytest.raises(KeyError, match="Vm"):
            ds.field_range("Vm", steps=[0])


def test_field_range_rejects_out_of_range_steps(late_field_series: Path):
    with open_dataset(late_field_series) as ds, pytest.raises(IndexError):
        ds.field_range("Vm", steps=[1, 3])


def test_field_range_uses_vector_magnitude_and_ignores_nan(tmp_path: Path):
    base = pv.read(str(DATA / "test_data.vtu"))
    base.clear_data()
    velocity = np.tile([3.0, 4.0, 0.0], (base.n_points, 1))
    velocity[0] = [0.0, 0.0, 2.0]
    velocity[1] = [np.nan, 1.0, 1.0]
    base.point_data["U"] = velocity
    scalar = np.arange(base.n_points, dtype=float)
    scalar[-1] = np.nan
    base.point_data["s"] = scalar
    base.point_data["hole"] = np.full(base.n_points, np.nan)
    path = tmp_path / "vec.vtu"
    base.save(str(path))

    with open_dataset(path) as ds:
        assert ds.field_range("U") == pytest.approx((2.0, 5.0))
        assert ds.field_range("s") == (0.0, float(base.n_points - 2))
        with pytest.raises(ReaderError, match="finite"):
            ds.field_range("hole")


def test_field_range_does_not_disturb_the_mesh_cache():
    with open_dataset(NIEDERER_SERIES, cache_size=1) as ds:
        mesh = ds.mesh(0)
        ds.field_range("Vm")
        assert ds.mesh(0) is mesh


def test_missing_path_is_file_not_found_whatever_its_suffix(tmp_path: Path):
    for name in ("nope", "nope.vtu", "nope.xyz", "nope.foam"):
        with pytest.raises(FileNotFoundError):
            open_dataset(tmp_path / name)


def test_unsupported_suffix_names_the_supported_ones(tmp_path: Path):
    path = tmp_path / "mesh.xyz"
    path.write_text("x")
    with pytest.raises(UnsupportedFormat, match=r"\.vtu") as excinfo:
        open_dataset(path)
    assert ".xyz" in str(excinfo.value)


def test_suffix_matching_ignores_case(tmp_path: Path):
    shutil.copy(DATA / "test_data.vtu", tmp_path / "UPPER.VTU")
    with open_dataset(tmp_path / "UPPER.VTU") as ds:
        assert ds.mesh(0).n_points == 8


def test_accepts_a_string_path():
    with open_dataset(str(DATA / "hexbeam.vtk")) as ds:
        assert ds.n_steps == 1


def test_a_new_format_only_has_to_register_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fourdpapers.readers import _registry

    monkeypatch.setattr(_registry, "_FORMATS", list(_registry._FORMATS))

    class OnePoint(Dataset):
        def _read(self, step: int) -> pv.DataSet:
            return pv.PolyData(np.array([[float(self.path.read_text()), 0.0, 0.0]]))

    readers.register(
        readers.Format(
            name="toy",
            suffixes=(".toy", ".big.toy"),
            open=lambda path, cache_size: OnePoint(path, (0.0,), cache_size=cache_size),
        )
    )
    path = tmp_path / "a.toy"
    path.write_text("7")
    with open_dataset(path) as ds:
        assert ds.mesh(0).points[0, 0] == 7.0


def test_the_longest_matching_suffix_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fourdpapers.readers import _registry

    monkeypatch.setattr(_registry, "_FORMATS", list(_registry._FORMATS))
    opened = []

    class Marker(Dataset):
        def _read(self, step: int) -> pv.DataSet:
            return pv.PolyData(np.zeros((1, 3)))

    def opener(name: str):
        def open_(path: Path, cache_size: int | None) -> Dataset:
            opened.append(name)
            return Marker(path, (0.0,), cache_size=cache_size)

        return open_

    readers.register(readers.Format(name="short", suffixes=(".toy",), open=opener("short")))
    readers.register(readers.Format(name="long", suffixes=(".big.toy",), open=opener("long")))
    for name in ("a.big.toy", "a.toy"):
        (tmp_path / name).write_text("")
        open_dataset(tmp_path / name).close()
    assert opened == ["long", "short"]


# ── meshes are the caller's: nothing a caller does may reach a later read ──

READER_BACKED = [
    "tests/data/hex_transient.exo",
    "tests/data/hex_transient.cgns",
    "tests/data/hex_static.cgns",
    "tests/data/test_data.xdmf",
    "tests/data/fiber_directions.xdmf",
    "tests/data/openfoam_tiny/reconstructed/tiny.foam",
    "tests/data/openfoam_tiny/decomposed/tiny.foam",
]


def _snapshot(mesh: pv.DataSet) -> dict[str, np.ndarray]:
    arrays = {"points": np.array(mesh.points)}
    arrays.update({f"point:{name}": np.array(mesh.point_data[name]) for name in mesh.point_data.keys()})
    arrays.update({f"cell:{name}": np.array(mesh.cell_data[name]) for name in mesh.cell_data.keys()})
    return arrays


def _scribble(mesh: pv.DataSet) -> None:
    mesh.points[:] += 1000.0
    for data in (mesh.point_data, mesh.cell_data):
        for name in data.keys():
            data[name][...] = 77


@pytest.mark.parametrize("rel", READER_BACKED)
def test_editing_a_mesh_in_place_does_not_change_a_later_read_of_that_step(rel: str):
    with open_dataset(REPO / rel, cache_size=0) as ds:
        first = ds.mesh(0)
        pristine = _snapshot(first)
        _scribble(first)
        again = ds.mesh(0)
        assert again is not first
        restored = _snapshot(again)
        assert restored.keys() == pristine.keys()
        assert all(np.array_equal(restored[key], pristine[key], equal_nan=True) for key in pristine)


@pytest.mark.parametrize("read_first", [True, False], ids=["others-already-read", "others-read-after"])
@pytest.mark.parametrize("rel", [r for r in READER_BACKED if "static" not in r and "test_data" not in r and "fiber" not in r])
def test_editing_one_steps_mesh_does_not_change_the_other_steps(rel: str, read_first: bool):
    with open_dataset(REPO / rel, cache_size=None) as reference:
        pristine = [_snapshot(reference.mesh(i)) for i in range(reference.n_steps)]
    assert len(pristine) > 1
    with open_dataset(REPO / rel, cache_size=None) as ds:
        others = {i: ds.mesh(i) for i in range(1, ds.n_steps)} if read_first else {}
        _scribble(ds.mesh(0))
        for i in range(1, ds.n_steps):
            seen = _snapshot(others.get(i) or ds.mesh(i))
            assert all(np.array_equal(seen[key], pristine[i][key], equal_nan=True) for key in seen), f"step {i}"
