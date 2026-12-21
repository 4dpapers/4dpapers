"""Per-format reader behaviour, exercised against real files."""
from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

import h5py
import meshio
import numpy as np
import pytest
import pyvista as pv

from fourdpapers.readers import Fields, ReaderError, open_dataset

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

HEX_POINTS = np.array(
    [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]],
    dtype=float,
)
HEX_CELLS = [("hexahedron", np.array([[0, 1, 2, 3, 4, 5, 6, 7]]))]


def hexahedron() -> pv.UnstructuredGrid:
    mesh = pv.read(str(DATA / "test_data.vtu"))
    mesh.clear_data()
    return mesh


def stepped(value: float) -> pv.UnstructuredGrid:
    """A hexahedron whose `step` point field is `value` everywhere."""
    mesh = hexahedron()
    mesh.point_data["step"] = np.full(mesh.n_points, value)
    return mesh


def step_values(ds) -> list[float]:
    return [float(ds.mesh(i).point_data["step"][0]) for i in range(ds.n_steps)]


# ── static single files ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("empty.vtu", b""),
        ("garbage.vtu", b"\x00\x01garbage not xml"),
        ("garbage.vtp", b"\x00\x01garbage not xml"),
        ("garbage.vtk", b"hello world\n"),
        *((f"garbage.{kind}", b"\x00\x01garbage not xml") for kind in ("vti", "vtr", "vts", "vtm", "pvtu", "pvti", "pvtr", "pvtp", "pvts")),
        ("empty.stl", b"solid\nendsolid\n"),
        ("garbage.stl", b"\x00\x01garbage"),
        ("garbage.obj", b"this is not an obj\n"),
        ("empty.obj", b""),
        ("garbage.inp", b"nope"),
        ("garbage.med", b"nope"),
        ("garbage.msh", b"nope"),
        ("garbage.exo", b"nope"),
        ("garbage.cgns", b"nope"),
        ("garbage.case", b"nope"),
        ("garbage.hdf5", b"nope"),
        ("garbage.ply", b"hello"),
        ("garbage.ply.gz", b"not gzip"),
    ],
)
def test_unreadable_file_raises_reader_error_instead_of_an_empty_mesh(tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(ReaderError), open_dataset(path) as ds:
        ds.mesh(0)


def test_abaqus_inp_written_by_meshio_loads_its_mesh(tmp_path):
    path = tmp_path / "block.inp"
    meshio.Mesh(HEX_POINTS, HEX_CELLS).write(str(path))
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
    assert (mesh.n_points, mesh.n_cells) == (8, 1)


PLY_HEADER = "ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\n"
TRIANGLE = "0 0 0\n1 0 0\n0 1 0\n"


def _ply(tmp_path: Path, text: str, name: str = "shape.ply") -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def test_ply_face_list_after_a_scalar_face_property(tmp_path):
    path = _ply(
        tmp_path,
        PLY_HEADER
        + "element face 1\nproperty uchar material_id\nproperty list uchar int vertex_indices\nend_header\n"
        + TRIANGLE
        + "7 3 0 1 2\n",
    )
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
    assert (mesh.n_points, mesh.n_cells) == (3, 1)


def test_ply_faces_named_vertex_index_are_kept(tmp_path):
    path = _ply(
        tmp_path,
        PLY_HEADER + "element face 1\nproperty list uchar int vertex_index\nend_header\n" + TRIANGLE + "3 0 1 2\n",
    )
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
    assert (mesh.n_points, mesh.n_cells) == (3, 1)
    assert mesh.faces.tolist() == [3, 0, 1, 2]


def test_ply_vertex_colours_are_kept(tmp_path):
    path = _ply(
        tmp_path,
        PLY_HEADER
        + "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        + "element face 1\nproperty list uchar int vertex_indices\nend_header\n"
        + "0 0 0 255 0 0\n1 0 0 0 255 0\n0 1 0 0 0 255\n3 0 1 2\n",
    )
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
    assert mesh.point_data["RGB"].tolist() == [[255, 0, 0], [0, 255, 0], [0, 0, 255]]


@pytest.mark.parametrize(
    "text",
    [
        PLY_HEADER + "element face 1\nproperty list uchar int vertex_indices\nend_header\n" + TRIANGLE + "3 0 1 999\n",
        PLY_HEADER.replace("vertex 3", "vertex 10") + "end_header\n0 0 0\n",
        PLY_HEADER.replace("vertex 3", "vertex -5") + "end_header\n",
        PLY_HEADER.replace("vertex 3", "vertex 0") + "end_header\n",
        PLY_HEADER.replace("ascii", "binary_little_endian").replace("vertex 3", "vertex 100000") + "end_header\nabc",
        PLY_HEADER + "element face 400000000000\nproperty list uchar int vertex_indices\nend_header\n" + TRIANGLE,
        "ply\nformat ascii 1.0\nelement vertex 3\n",
    ],
    ids=["face-index-out-of-range", "truncated", "negative-count", "no-vertices", "binary-truncated", "huge-face-count", "no-end-header"],
)
def test_implausible_ply_is_rejected(tmp_path, text):
    path = _ply(tmp_path, text)
    with pytest.raises(ReaderError), open_dataset(path) as ds:
        ds.mesh(0)


def test_gzipped_ply_matches_the_plain_file(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    packed = tmp_path / "airplane.ply.gz"
    with open(DATA / "airplane.ply", "rb") as src, gzip.open(packed, "wb") as dst:
        shutil.copyfileobj(src, dst)

    with open_dataset(packed) as ds, open_dataset(DATA / "airplane.ply") as plain:
        mesh = ds.mesh(0)
        assert (mesh.n_points, mesh.n_cells) == (1335, 2452)
        assert np.array_equal(mesh.points, plain.mesh(0).points)
    assert list(scratch.iterdir()) == []


# ── file series: .series, directories, .pvd ────────────────────────────────


def _series(directory: Path, payload, name: str = "run.vtk.series") -> Path:
    path = directory / name
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload))
    return path


@pytest.fixture
def frames(tmp_path) -> Path:
    for i in range(3):
        stepped(float(i)).save(str(tmp_path / f"f{i}.vtu"))
    return tmp_path


def test_series_is_sorted_by_time(tmp_path):
    shutil.copy(DATA / "hexbeam.vtk", tmp_path / "a.vtk")
    shutil.copy(DATA / "rectilinear.vtk", tmp_path / "b.vtk")
    series = _series(tmp_path, {"files": [{"name": "b.vtk", "time": 2.0}, {"name": "a.vtk", "time": 1.0}]})
    with open_dataset(series) as ds:
        assert ds.time_steps == (1.0, 2.0)
        assert [ds.mesh(i).n_points for i in range(2)] == [99, 18144]


@pytest.mark.parametrize("name", ["run.vtu.series", "run.vtp.series", "run.vtk.series"])
def test_series_index_of_any_vtk_flavour_is_accepted(frames, name):
    series = _series(frames, {"files": [{"name": f"f{i}.vtu", "time": i} for i in range(3)]}, name)
    with open_dataset(series) as ds:
        assert step_values(ds) == [0.0, 1.0, 2.0]


def test_series_reads_frames_lazily(frames, monkeypatch):
    series = _series(frames, {"files": [{"name": f"f{i}.vtu", "time": i} for i in range(3)]})
    reads = []
    real_read = pv.read

    def counting_read(*args, **kwargs):
        reads.append(args[0])
        return real_read(*args, **kwargs)

    monkeypatch.setattr(pv, "read", counting_read)
    with open_dataset(series) as ds:
        assert ds.n_steps == 3
        assert reads == []
        ds.mesh(1)
        ds.mesh(1)
        assert len(reads) == 1


def test_series_string_times_sort_numerically(frames):
    series = _series(frames, {"files": [{"name": "f0.vtu", "time": "10"}, {"name": "f1.vtu", "time": "9"}, {"name": "f2.vtu", "time": 9.5}]})
    with open_dataset(series) as ds:
        assert ds.time_steps == (9.0, 9.5, 10.0)
        assert step_values(ds) == [1.0, 2.0, 0.0]


@pytest.mark.parametrize(
    "name",
    [str(DATA / "hexbeam.vtk"), "../outside.vtu", "sub/../../outside.vtu"],
    ids=["absolute", "parent", "nested-parent"],
)
def test_series_entry_outside_its_directory_is_rejected(tmp_path, name):
    inner = tmp_path / "inner"
    inner.mkdir()
    stepped(0.0).save(str(tmp_path / "outside.vtu"))
    series = _series(inner, {"files": [{"name": name, "time": 0}]})
    with pytest.raises(ReaderError, match="outside"):
        open_dataset(series)


def test_series_entry_in_a_subdirectory_is_allowed(tmp_path):
    (tmp_path / "frames").mkdir()
    stepped(4.0).save(str(tmp_path / "frames" / "f.vtu"))
    series = _series(tmp_path, {"files": [{"name": "frames/f.vtu", "time": 0}]})
    with open_dataset(series) as ds:
        assert step_values(ds) == [4.0]


@pytest.mark.parametrize(
    "payload",
    [
        "{not json",
        [1, 2],
        {},
        {"files": []},
        {"files": "f0.vtu"},
        {"files": [{"name": "f0.vtu"}]},
        {"files": [{"time": 1}]},
        {"files": ["f0.vtu"]},
        {"files": [{"name": "f0.vtu", "time": "soon"}]},
        {"files": [{"name": "f0.vtu", "time": None}]},
        {"files": [{"name": 3, "time": 0}]},
        {"files": [{"name": "f0.vtu", "time": 0}, {"name": "gone.vtu", "time": 1}]},
        "[" * 100_000 + "]" * 100_000,
        '{"files": ' + "[" * 100_000 + "]" * 100_000 + "}",
        '{"files": [{"name": "f0.vtu", "time": ' + "9" * 400 + "}]}",
        '{"files": [{"name": "f0.vtu", "time": "' + "9" * 400 + '"}]}',
    ],
    ids=[
        "bad-json", "list", "no-files", "empty-files", "files-not-list", "no-time", "no-name", "entry-not-object",
        "time-not-number", "time-null", "name-not-string", "missing-frame",
        "nested-top-level", "nested-files", "time-too-big-for-a-float", "time-string-too-big-for-a-float",
    ],
)
def test_malformed_series_index_raises_reader_error(frames, payload):
    series = _series(frames, payload)
    with pytest.raises(ReaderError):
        open_dataset(series)


def test_directory_frames_are_ordered_naturally(tmp_path):
    for i in (1, 2, 10):
        stepped(float(i)).save(str(tmp_path / f"step_{i}.vtu"))
    (tmp_path / "notes.txt").write_text("not a frame")
    with open_dataset(tmp_path) as ds:
        assert ds.time_steps == (0.0, 1.0, 2.0)
        assert step_values(ds) == [1.0, 2.0, 10.0]


def test_directory_without_mesh_files_raises(tmp_path):
    (tmp_path / "notes.txt").write_text("nothing here")
    with pytest.raises(ReaderError, match="no mesh files"):
        open_dataset(tmp_path)


def test_directory_mixing_mesh_types_is_ambiguous():
    with pytest.raises(ReaderError, match="mixes"):
        open_dataset(DATA)


PVD = '<?xml version="1.0"?><VTKFile type="Collection" version="0.1"><Collection>{}</Collection></VTKFile>'


def _pvd(directory: Path, entries: list[tuple[float, int, str]], name: str = "run.pvd") -> Path:
    body = "".join(f'<DataSet timestep="{t}" part="{part}" file="{file}"/>' for t, part, file in entries)
    path = directory / name
    path.write_text(PVD.format(body))
    return path


def test_pvd_three_steps_keep_their_own_data(frames):
    pvd = _pvd(frames, [(0.5, 0, "f1.vtu"), (0.0, 0, "f0.vtu"), (1.0, 0, "f2.vtu")])
    with open_dataset(pvd) as ds:
        assert ds.time_steps == (0.0, 0.5, 1.0)
        meshes = [ds.mesh(i) for i in range(3)]
        assert [m.n_points for m in meshes] == [8, 8, 8]
        assert [float(m.point_data["step"][0]) for m in meshes] == [0.0, 1.0, 2.0]


def test_pvd_without_datasets_raises(tmp_path):
    with pytest.raises(ReaderError, match="no datasets"):
        open_dataset(_pvd(tmp_path, []))


@pytest.mark.parametrize("file", [str(DATA / "test_data.vtu"), "../outside.vtu"], ids=["absolute", "parent"])
def test_pvd_entry_outside_its_directory_is_rejected(tmp_path, file):
    inner = tmp_path / "inner"
    inner.mkdir()
    stepped(0.0).save(str(tmp_path / "outside.vtu"))
    with pytest.raises(ReaderError, match="outside"):
        open_dataset(_pvd(inner, [(0.0, 0, file)]))


def test_pvd_missing_frame_and_broken_xml_raise(tmp_path):
    with pytest.raises(ReaderError, match="gone.vtu"):
        open_dataset(_pvd(tmp_path, [(0.0, 0, "gone.vtu")]))
    broken = tmp_path / "broken.pvd"
    broken.write_text("<VTKFile><Collection>")
    with pytest.raises(ReaderError):
        open_dataset(broken)


def test_pvd_parts_with_different_arrays_keep_all_of_them(tmp_path):
    shutil.copy(DATA / "test_data.vtu", tmp_path / "p0.vtu")
    shutil.copy(DATA / "ref_block.vtu", tmp_path / "p1.vtu")
    pvd = _pvd(tmp_path, [(t, part, f"p{part}.vtu") for t in (0.0, 1.0) for part in (0, 1)])
    with open_dataset(pvd) as ds:
        assert ds.n_steps == 2
        mesh = ds.mesh(1)
        # One corner of the hexahedron is a node of the block: shared, so 8 + 27 - 1.
        assert (mesh.n_points, mesh.n_cells) == (8 + 27 - 1, 1 + 40)
        assert ds.fields(1) == Fields(
            point=("random_scalar", "velocity_vector"),
            cell=("elemTag", "fiber", "pressure", "sheet"),
        )
        pressure = mesh.cell_data["pressure"]
        assert np.isfinite(pressure).sum() == 1
        assert np.isnan(pressure).sum() == 40
        assert np.isfinite(mesh.cell_data["fiber"]).all(axis=1).sum() == 40
        assert mesh.point_data["velocity_vector"].shape == (34, 3)


# ── XDMF ───────────────────────────────────────────────────────────────────


def _temporal_xdmf(directory: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # meshio writes the HDF5 companion relative to the working directory.
    monkeypatch.chdir(directory)
    path = directory / "ts.xdmf"
    with meshio.xdmf.TimeSeriesWriter(path.name) as writer:
        writer.write_points_cells(HEX_POINTS, HEX_CELLS)
        for t in (0.0, 0.5, 1.0):
            writer.write_data(t, point_data={"u": np.full(8, t)}, cell_data={"c": [np.full(1, 10 * t)]})
    return path


def test_static_xdmf_values_match_the_vtu_twin():
    with open_dataset(DATA / "test_data.xdmf") as ds, open_dataset(DATA / "test_data.vtu") as twin:
        assert ds.time_steps == (0.0,)
        for name in ("random_scalar", "velocity_vector"):
            assert np.allclose(ds.mesh(0).point_data[name], twin.mesh(0).point_data[name])


def test_xmf_suffix_is_xdmf(tmp_path):
    shutil.copy(DATA / "test_data.xdmf", tmp_path / "test_data.xmf")
    shutil.copy(DATA / "test_data.h5", tmp_path / "test_data.h5")
    with open_dataset(tmp_path / "test_data.xmf") as ds:
        assert ds.mesh(0).n_points == 8


def test_temporal_xdmf_written_by_meshio_reads_one_mesh_per_step(tmp_path, monkeypatch):
    with open_dataset(_temporal_xdmf(tmp_path, monkeypatch)) as ds:
        assert ds.time_steps == (0.0, 0.5, 1.0)
        meshes = [ds.mesh(i) for i in range(3)]
        assert [(m.n_points, m.n_cells) for m in meshes] == [(8, 1)] * 3
        assert [m.point_data["u"].tolist() for m in meshes] == [[0.0] * 8, [0.5] * 8, [1.0] * 8]
        assert [m.cell_data["c"].tolist() for m in meshes] == [[0.0], [5.0], [10.0]]
        assert ds.field_range("u") == (0.0, 1.0)


def test_xdmf_with_missing_hdf5_companion_raises(tmp_path):
    shutil.copy(DATA / "fiber_directions.xdmf", tmp_path / "fiber_directions.xdmf")
    with pytest.raises(ReaderError, match="fiber_directions.h5"):
        open_dataset(tmp_path / "fiber_directions.xdmf")


def test_xdmf_hdf5_reference_outside_its_directory_is_rejected(tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    shutil.copy(DATA / "test_data.h5", tmp_path / "test_data.h5")
    text = (DATA / "test_data.xdmf").read_text().replace("test_data.h5:", "../test_data.h5:")
    (inner / "escape.xdmf").write_text(text)
    with pytest.raises(ReaderError, match="outside"):
        open_dataset(inner / "escape.xdmf")


def test_xdmf_that_is_not_xml_raises(tmp_path):
    path = tmp_path / "junk.xdmf"
    path.write_text("not xml at all")
    with pytest.raises(ReaderError):
        open_dataset(path)


# ── EnSight, CGNS, Exodus II ───────────────────────────────────────────────


def _write_ensight(directory: Path, meshes: list[pv.DataSet]) -> Path:
    """Write one EnSight Gold step per mesh with VTK's writer; return its static case file."""
    from vtkmodules.vtkIOParallel import vtkEnSightWriter

    for step, mesh in enumerate(meshes):
        writer = vtkEnSightWriter()
        writer.SetFileName(str(directory / "run.case"))
        writer.SetPath(f"{directory}/")
        writer.SetBaseName("run")
        writer.SetInputData(mesh)
        writer.SetTimeStep(step)
        writer.Write()
        if step == 0:
            writer.WriteCaseFile(1)
    return directory / "run.0.case"


def test_static_ensight_case_loads(tmp_path):
    case = _write_ensight(tmp_path, [pv.read(str(DATA / "test_data.vtu"))])
    with open_dataset(case) as ds:
        assert ds.time_steps == (0.0,)
        mesh = ds.mesh(0)
        assert (mesh.n_points, mesh.n_cells) == (8, 1)
        assert ds.fields(0) == Fields(point=("random_scalar_n", "velocity_vector_n"), cell=("pressure_c",))


def test_transient_ensight_case_keeps_each_step(tmp_path):
    meshes = [stepped(float(i)) for i in range(3)]
    for i, mesh in enumerate(meshes):
        mesh.cell_data["c"] = np.full(mesh.n_cells, 10.0 * i)
    _write_ensight(tmp_path, meshes)
    # VTK's writer emits no TIME section, so the transient case file is written here.
    case = tmp_path / "transient.case"
    case.write_text(
        "FORMAT\ntype: ensight gold\nGEOMETRY\nmodel: run.0.00000.geo\nVARIABLE\n"
        "scalar per node: 1 step run.0.*****_n.step\n"
        "scalar per element: 1 c run.0.*****_c.c\n"
        "TIME\ntime set: 1\nnumber of steps: 3\nfilename start number: 0\n"
        "filename increment: 1\ntime values: 0.0 0.5 1.0\n"
    )
    with open_dataset(case) as ds:
        assert ds.time_steps == (0.0, 0.5, 1.0)
        loaded = [ds.mesh(i) for i in range(3)]
        assert [(m.n_points, m.n_cells) for m in loaded] == [(8, 1)] * 3
        assert [m.point_data["step"].tolist() for m in loaded] == [[0.0] * 8, [1.0] * 8, [2.0] * 8]
        assert [m.cell_data["c"].tolist() for m in loaded] == [[0.0], [10.0], [20.0]]


def test_static_cgns_loads():
    with open_dataset(DATA / "hex_static.cgns") as ds:
        assert ds.time_steps == (0.0,)
        mesh = ds.mesh(0)
        assert (mesh.n_points, mesh.n_cells) == (8, 1)
        assert mesh.point_data["Pressure"].tolist() == [100.0] * 8
        assert np.allclose(sorted(mesh.points.tolist()), sorted(HEX_POINTS.tolist()))


def test_transient_cgns_keeps_each_step():
    with open_dataset(DATA / "hex_transient.cgns") as ds:
        assert ds.time_steps == (0.0, 0.5, 1.0)
        loaded = [ds.mesh(i) for i in range(3)]
        assert [(m.n_points, m.n_cells) for m in loaded] == [(8, 1)] * 3
        assert [m.point_data["Pressure"].tolist() for m in loaded] == [[100.0] * 8, [101.0] * 8, [102.0] * 8]
        assert ds.field_range("Pressure") == (100.0, 102.0)


def test_transient_exodus_keeps_each_step():
    with open_dataset(DATA / "hex_transient.exo") as ds:
        assert ds.time_steps == (0.0, 0.5, 1.0)
        loaded = [ds.mesh(i) for i in range(3)]
        assert [(m.n_points, m.n_cells) for m in loaded] == [(8, 1)] * 3
        assert [m.point_data["temperature"].tolist() for m in loaded] == [[300.0] * 8, [310.0] * 8, [320.0] * 8]
        assert [m.cell_data["stress"].tolist() for m in loaded] == [[0.0], [5.0], [10.0]]


@pytest.mark.parametrize("suffix", [".e", ".ex2"])
def test_exodus_suffix_aliases(tmp_path, suffix):
    shutil.copy(DATA / "hex_transient.exo", tmp_path / f"copy{suffix}")
    with open_dataset(tmp_path / f"copy{suffix}") as ds:
        assert ds.n_steps == 3


def test_truncated_exodus_raises(tmp_path):
    payload = (DATA / "hex_transient.exo").read_bytes()
    (tmp_path / "cut.exo").write_bytes(payload[: len(payload) // 2])
    with pytest.raises(ReaderError), open_dataset(tmp_path / "cut.exo") as ds:
        ds.mesh(0)


# ── generic HDF5 point clouds ──────────────────────────────────────────────

CLOUD = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0], [0.0, 1.0, 2.0]])


def _hdf5(tmp_path: Path, **datasets) -> Path:
    path = tmp_path / "cloud.hdf5"
    with h5py.File(path, "w") as handle:
        for name, data in datasets.items():
            handle.create_dataset(name, data=data)
    return path


def test_hdf5_points_become_a_point_cloud(tmp_path):
    with open_dataset(_hdf5(tmp_path, points=CLOUD)) as ds:
        assert ds.time_steps == (0.0,)
        assert np.array_equal(ds.mesh(0).points, CLOUD)


def test_hdf5_attaches_per_point_scalars_and_vectors_only(tmp_path):
    path = _hdf5(
        tmp_path,
        points=CLOUD,
        temperature=[300.0, 310.0, 320.0, 330.0],
        velocity=np.arange(12.0).reshape(4, 3),
        stress=np.zeros((4, 3, 3)),
        label=np.array([b"a", b"b", b"c", b"d"]),
        unrelated=np.zeros((100, 5)),
    )
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
        assert ds.fields(0) == Fields(point=("temperature", "velocity"), cell=())
        assert mesh.point_data["temperature"].tolist() == [300.0, 310.0, 320.0, 330.0]
        assert mesh.point_data["velocity"].shape == (4, 3)


@pytest.mark.parametrize(
    ("datasets", "message"),
    [
        ({"other": [1, 2, 3]}, "points"),
        ({"points": np.empty((0, 3))}, "empty"),
        ({"points": [0.0, 0.0, 0.0]}, r"\(N, 3\)"),
        ({"points": [[0.0, 0.0], [1.0, 1.0]]}, r"\(N, 3\)"),
        ({"points": np.full((4, 3), np.nan)}, "finite"),
        ({"points": np.array([[b"a", b"b", b"c"]])}, "numeric"),
    ],
    ids=["no-points", "zero-rows", "one-dimensional", "two-columns", "nan", "strings"],
)
def test_hdf5_with_unusable_points_raises(tmp_path, datasets, message):
    path = _hdf5(tmp_path, **datasets)
    with pytest.raises(ReaderError, match=message), open_dataset(path) as ds:
        ds.mesh(0)


def test_hdf5_points_group_is_not_a_dataset(tmp_path):
    path = tmp_path / "group.hdf5"
    with h5py.File(path, "w") as handle:
        handle.create_group("points")
    with pytest.raises(ReaderError, match="points"), open_dataset(path) as ds:
        ds.mesh(0)


# ── VTK XML flavours beyond .vtu/.vtp ──────────────────────────────────────

PVT_PIECES = {"pvtu": ("UnstructuredGrid", "vtu"), "pvtp": ("PolyData", "vtp")}
XML_KINDS = ["vti", "vts", "vtr", "vtm", "pvtu", "pvtp", "pvts", "pvti", "pvtr"]


def _grid27() -> pv.ImageData:
    image = pv.ImageData(dimensions=(3, 3, 3))
    image.point_data["v"] = np.arange(27.0)
    return image


def _xml_member(kind: str, directory: Path) -> tuple[Path, int]:
    """One file of VTK XML flavour `kind` with a `v` point field, and its point count."""
    from vtkmodules import vtkIOParallelXML as parallel

    path = directory / f"member.{kind}"
    image = _grid27()
    if kind in PVT_PIECES:
        # Two pieces written by hand: unlike VTK's writers this has a known point count.
        flavour, suffix = PVT_PIECES[kind]
        piece = hexahedron() if kind == "pvtu" else pv.Triangle()
        n_points = 2 * piece.n_points
        piece.point_data["v"] = np.arange(float(piece.n_points))
        sources = []
        for number in range(2):
            piece.save(str(directory / f"piece{number}.{suffix}"))
            sources.append(f'<Piece Source="piece{number}.{suffix}"/>')
        path.write_text(
            f'<?xml version="1.0"?><VTKFile type="P{flavour}" version="0.1" byte_order="LittleEndian">'
            f'<P{flavour} GhostLevel="0"><PPointData><PDataArray type="Float64" Name="v"/></PPointData>'
            f'<PPoints><PDataArray type="Float32" NumberOfComponents="3"/></PPoints>{"".join(sources)}</P{flavour}></VTKFile>'
        )
        return path, n_points
    if kind == "vtm":
        pv.MultiBlock([image.cast_to_structured_grid()]).save(str(path))
    elif kind in ("vti", "vts", "vtr"):
        {"vti": lambda: image, "vts": image.cast_to_structured_grid, "vtr": image.cast_to_rectilinear_grid}[kind]().save(str(path))
    else:
        data, writer_class = {
            "pvts": (image.cast_to_structured_grid(), parallel.vtkXMLPStructuredGridWriter),
            "pvti": (image, parallel.vtkXMLPImageDataWriter),
            "pvtr": (image.cast_to_rectilinear_grid(), parallel.vtkXMLPRectilinearGridWriter),
        }[kind]
        writer = writer_class()
        writer.SetFileName(str(path))
        writer.SetInputData(data)
        writer.SetNumberOfPieces(2)
        writer.SetStartPiece(0)
        writer.SetEndPiece(1)
        assert writer.Write()
    return path, 27


@pytest.mark.parametrize("kind", XML_KINDS)
def test_vtk_xml_flavours_open_as_a_single_file(tmp_path, kind):
    path, n_points = _xml_member(kind, tmp_path)
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
        assert ds.n_steps == 1
        assert mesh.n_points == n_points
        assert "v" in ds.fields(0).point
        assert mesh.extract_surface(algorithm="dataset_surface").n_cells > 0


@pytest.mark.parametrize("kind", XML_KINDS)
def test_vtk_xml_flavours_are_series_and_pvd_members(tmp_path, kind):
    path, n_points = _xml_member(kind, tmp_path)
    series = _series(tmp_path, {"files": [{"name": path.name, "time": 0}, {"name": path.name, "time": 1}]})
    pvd = _pvd(tmp_path, [(0.0, 0, path.name), (1.0, 0, path.name)])
    for index in (series, pvd):
        with open_dataset(index) as ds:
            assert ds.n_steps == 2
            assert [ds.mesh(i).n_points for i in range(2)] == [n_points, n_points]
            assert all("v" in ds.fields(i).point for i in range(2))


@pytest.mark.parametrize("kind", ["vti", "vts", "vtr"])
def test_directory_of_structured_xml_files_is_a_series(tmp_path, kind):
    for step in range(2):
        shutil.copy(_xml_member(kind, tmp_path)[0], tmp_path / f"step{step}.{kind}")
    (tmp_path / f"member.{kind}").unlink()
    with open_dataset(tmp_path) as ds:
        assert [ds.mesh(i).n_points for i in range(ds.n_steps)] == [27, 27]


def test_pvd_parts_may_mix_composite_and_plain_members(tmp_path):
    vtm, n_block = _xml_member("vtm", tmp_path)
    shutil.copy(DATA / "test_data.vtu", tmp_path / "plain.vtu")
    pvd = _pvd(tmp_path, [(0.0, 0, vtm.name), (0.0, 1, "plain.vtu")])
    with open_dataset(pvd) as ds:
        # The hexahedron's corners are nodes of the 3x3x3 block, so the parts share them.
        assert (ds.mesh(0).n_points, ds.mesh(0).n_cells) == (n_block, 8 + 1)


COMPOSITES_OUTSIDE = {
    "vtm": (
        '<VTKFile type="vtkMultiBlockDataSet" version="1.0"><vtkMultiBlockDataSet>'
        '<DataSet index="0" file="{}"/></vtkMultiBlockDataSet></VTKFile>'
    ),
    "pvtu": (
        '<VTKFile type="PUnstructuredGrid" version="0.1"><PUnstructuredGrid GhostLevel="0">'
        '<PPoints><PDataArray type="Float32" NumberOfComponents="3"/></PPoints>'
        '<Piece Source="{}"/></PUnstructuredGrid></VTKFile>'
    ),
}


@pytest.mark.parametrize("kind", sorted(COMPOSITES_OUTSIDE))
@pytest.mark.parametrize("reference", ["../outside.vtu", "ABSOLUTE"])
def test_composite_xml_reference_outside_its_directory_is_rejected(tmp_path, kind, reference):
    inner = tmp_path / "inner"
    inner.mkdir()
    stepped(0.0).save(str(tmp_path / "outside.vtu"))
    reference = str(tmp_path / "outside.vtu") if reference == "ABSOLUTE" else reference
    path = inner / f"escape.{kind}"
    path.write_text(COMPOSITES_OUTSIDE[kind].format(reference))
    with pytest.raises(ReaderError, match="outside"), open_dataset(path) as ds:
        ds.mesh(0)


# ── cells that name points the mesh does not have ──────────────────────────


def _tetra(last_point: int) -> pv.UnstructuredGrid:
    """One tetrahedron whose fourth vertex is point `last_point` of its four."""
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    return pv.UnstructuredGrid(np.array([4, 0, 1, 2, last_point]), np.array([pv.CellType.TETRA]), points)


def test_a_cell_past_the_last_point_is_rejected_in_every_container(tmp_path):
    _tetra(5).save(str(tmp_path / "bad.vtu"))
    _tetra(3).save(str(tmp_path / "good.vtu"))
    pv.MultiBlock([_tetra(3), _tetra(5)]).save(str(tmp_path / "blocks.vtm"))
    # Two parts of one frame: merged, the bad index would land on the other part's points.
    pvd = _pvd(tmp_path, [(0.0, 0, "bad.vtu"), (0.0, 1, "good.vtu")])
    for path in (tmp_path / "bad.vtu", tmp_path / "blocks.vtm", pvd):
        with pytest.raises(ReaderError, match="point that does not exist"), open_dataset(path) as ds:
            ds.mesh(0)
    with open_dataset(tmp_path / "good.vtu") as ds:
        assert ds.mesh(0).n_cells == 1


def test_a_polyhedron_face_past_the_last_point_is_rejected(tmp_path):
    from vtkmodules.util.numpy_support import vtk_to_numpy

    cube = pv.ImageData(dimensions=(2, 2, 2)).cast_to_unstructured_grid()
    faces = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [1, 3, 7, 5], [3, 2, 6, 7], [2, 0, 4, 6]]
    stream = [len(faces)] + [i for face in faces for i in (len(face), *face)]
    polyhedron = pv.UnstructuredGrid([len(stream), *stream], [pv.CellType.POLYHEDRON], np.asarray(cube.points))
    polyhedron.save(str(tmp_path / "good.vtu"))
    vtk_to_numpy(polyhedron.GetPolyhedronFaces().GetConnectivityArray())[3] = 4000
    polyhedron.save(str(tmp_path / "bad.vtu"))
    with open_dataset(tmp_path / "good.vtu") as ds:
        assert ds.mesh(0).n_cells == 1
    with pytest.raises(ReaderError, match="point that does not exist"), open_dataset(tmp_path / "bad.vtu") as ds:
        ds.mesh(0)


# ── directory ordering and hidden files ────────────────────────────────────


def test_directory_ignores_hidden_files(tmp_path):
    for i in range(2):
        stepped(float(i)).save(str(tmp_path / f"a_{i}.vtu"))
    # What macOS leaves next to files copied to a non-HFS volume, plus a stray dotfile.
    (tmp_path / "._a_0.vtu").write_bytes(b"\x00\x05\x16\x07 AppleDouble resource fork")
    (tmp_path / ".hidden.vtu").write_bytes(b"not a mesh")
    with open_dataset(tmp_path) as ds:
        assert ds.n_steps == 2
        assert step_values(ds) == [0.0, 1.0]


def test_directory_of_only_hidden_files_has_no_mesh_files(tmp_path):
    (tmp_path / "._a_0.vtu").write_bytes(b"junk")
    with pytest.raises(ReaderError, match="no mesh files"):
        open_dataset(tmp_path)


def test_directory_orders_decimal_numbers_by_value(tmp_path):
    for name in ("t10", "t1.5", "t2", "t1.25", "t1.125"):
        stepped(float(name[1:])).save(str(tmp_path / f"{name}.vtu"))
    with open_dataset(tmp_path) as ds:
        assert step_values(ds) == [1.125, 1.25, 1.5, 2.0, 10.0]


# ── PVD and .series reference details ──────────────────────────────────────


def test_pvd_and_series_accept_an_absolute_path_inside_their_directory(tmp_path):
    (tmp_path / "sub").mkdir()
    stepped(4.0).save(str(tmp_path / "sub" / "f.vtu"))
    absolute = str(tmp_path / "sub" / "f.vtu")
    for index in (_pvd(tmp_path, [(0.0, 0, absolute)]), _series(tmp_path, {"files": [{"name": absolute, "time": 0}]})):
        with open_dataset(index) as ds:
            assert step_values(ds) == [4.0]


def test_absolute_path_through_a_symlinked_directory_is_accepted(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    stepped(2.0).save(str(real / "f.vtu"))
    (tmp_path / "alias").symlink_to(real, target_is_directory=True)
    pvd = _pvd(real, [(0.0, 0, str(real / "f.vtu"))])
    with open_dataset(tmp_path / "alias" / pvd.name) as ds:
        assert step_values(ds) == [2.0]


@pytest.mark.parametrize(
    "reference", ["/", "/etc/hosts", "{inner}/../outside.vtu", "{root}/inner-sibling/f.vtu", "{root}/f.vtu"]
)
def test_absolute_paths_that_leave_the_directory_are_still_rejected(tmp_path, reference):
    inner = tmp_path / "inner"
    inner.mkdir()
    pvd = _pvd(inner, [(0.0, 0, reference.format(inner=inner, root=tmp_path))])
    with pytest.raises(ReaderError, match="outside"):
        open_dataset(pvd)


def test_pvd_with_a_default_xml_namespace_lists_its_datasets(frames):
    body = "".join(f'<DataSet timestep="{i}" file="f{i}.vtu"/>' for i in range(3))
    pvd = frames / "ns.pvd"
    pvd.write_text(
        '<?xml version="1.0"?><VTKFile xmlns="http://www.example.org/vtk" type="Collection" version="0.1">'
        f"<Collection>{body}</Collection></VTKFile>"
    )
    with open_dataset(pvd) as ds:
        assert step_values(ds) == [0.0, 1.0, 2.0]
