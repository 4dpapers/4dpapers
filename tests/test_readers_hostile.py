"""Inputs that used to kill the interpreter.

Each case runs in a child process: if the guard in front of the native
reader regresses, the child dies and the test fails, instead of the crash
taking pytest down with it.
"""
from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest
import pyvista as pv

from fourdpapers.readers import open_dataset

PROBE = """
import sys
from fourdpapers.readers import ReaderError, open_dataset
try:
    with open_dataset(sys.argv[1]) as ds:
        ds.mesh(0)
except ReaderError as exc:
    print("READER_ERROR", exc)
else:
    print("LOADED")
"""

XDMF_GEOMETRY = (
    "<Geometry GeometryType='XYZ'><DataItem Dimensions='4 3' Format='XML'>"
    "0 0 0 1 0 0 0 1 0 0 0 1</DataItem></Geometry>"
)
XDMF_TOPOLOGY = (
    "<Topology TopologyType='Tetrahedron' NumberOfElements='1'>"
    "<DataItem Dimensions='1 4' Format='XML'>0 1 2 3</DataItem></Topology>"
)

VTK_HEADER = "# vtk DataFile Version 3.0\nbad connectivity\nASCII\n"
VTK_POINTS = "POINTS 4 float\n0 0 0\n1 0 0\n0 1 0\n0 0 1\n"
VTK_TETRA = "CELL_TYPES 1\n10\n"


def _xml_grid(flavour: str, connectivity: str) -> str:
    """A one-tetrahedron .vtu or one-triangle .vtp whose connectivity is `connectivity`."""
    points = (
        '<Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">'
        "0 0 0 1 0 0 0 1 0 0 0 1</DataArray></Points>"
    )
    cells = (
        f'<DataArray type="Int64" Name="connectivity" format="ascii">{connectivity}</DataArray>'
        '<DataArray type="Int64" Name="offsets" format="ascii">3</DataArray>'
    )
    if flavour == "UnstructuredGrid":
        cells += '<DataArray type="UInt8" Name="types" format="ascii">5</DataArray>'
        body = f"{points}<Cells>{cells}</Cells>"
        counts = 'NumberOfPoints="4" NumberOfCells="1"'
    else:
        body = f"{points}<Polys>{cells}</Polys>"
        counts = 'NumberOfPoints="4" NumberOfVerts="0" NumberOfLines="0" NumberOfStrips="0" NumberOfPolys="1"'
    return (
        f'<VTKFile type="{flavour}" version="1.0" byte_order="LittleEndian">'
        f"<{flavour}><Piece {counts}>{body}</Piece></{flavour}></VTKFile>"
    )


PLY_HUGE = (
    "ply\nformat ascii 1.0\nelement vertex 400000000000\n"
    "property float x\nproperty float y\nproperty float z\nend_header\n0 0 0\n"
)

KILLERS = {
    "xdmf-empty-domain.xdmf": "<Xdmf><Domain></Domain></Xdmf>",
    "xdmf-no-domain.xdmf": "<Xdmf></Xdmf>",
    "xdmf-empty-grid.xdmf": "<Xdmf><Domain><Grid Name='g'/></Domain></Xdmf>",
    "xdmf-no-geometry.xdmf": f"<Xdmf><Domain><Grid Name='g'>{XDMF_TOPOLOGY}</Grid></Domain></Xdmf>",
    "xdmf-no-topology.xdmf": f"<Xdmf><Domain><Grid Name='g'>{XDMF_GEOMETRY}</Grid></Domain></Xdmf>",
    "xdmf-empty-temporal.xdmf": (
        "<Xdmf><Domain><Grid Name='t' GridType='Collection' CollectionType='Temporal'/></Domain></Xdmf>"
    ),
    "xdmf-wrong-root.xdmf": f"<Foo><Domain><Grid Name='g'>{XDMF_GEOMETRY}{XDMF_TOPOLOGY}</Grid></Domain></Foo>",
    "ply-huge-vertex-count.ply": PLY_HUGE,
    "gmsh-garbage.msh": "nope",
    # A cell naming a point the mesh lacks loads fine and then crashes extract_surface().
    "cell-past-the-last-point.vtk": (
        VTK_HEADER + "DATASET UNSTRUCTURED_GRID\n" + VTK_POINTS + "CELLS 1 5\n4 0 1 2 9\n" + VTK_TETRA
    ),
    "polygon-past-the-last-point.vtk": (
        VTK_HEADER + "DATASET POLYDATA\n" + VTK_POINTS + "POLYGONS 1 4\n3 0 1 7\n"
    ),
    "negative-point-index.vtk": (
        VTK_HEADER + "DATASET UNSTRUCTURED_GRID\n" + VTK_POINTS + "CELLS 1 5\n4 0 1 2 -3\n" + VTK_TETRA
    ),
    "cell-past-the-last-point.vtu": _xml_grid("UnstructuredGrid", "0 1 9"),
    "negative-point-index.vtu": _xml_grid("UnstructuredGrid", "0 1 -1"),
    "polygon-past-the-last-point.vtp": _xml_grid("PolyData", "0 1 4000"),
    "cell-past-the-last-point.xdmf": (
        "<Xdmf><Domain><Grid Name='g'>" + XDMF_GEOMETRY
        + "<Topology TopologyType='Tetrahedron' NumberOfElements='1'>"
        "<DataItem Dimensions='1 4' Format='XML'>0 1 2 9</DataItem></Topology></Grid></Domain></Xdmf>"
    ),
}


def _probe(path: Path, timeout: float = 60) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [sys.executable, "-c", PROBE, str(path)], capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"reader hung on {path.name} (no answer within {timeout} s)")


@pytest.mark.parametrize("name", sorted(KILLERS))
def test_hostile_file_raises_reader_error_without_killing_the_process(tmp_path, name):
    path = tmp_path / name
    path.write_text(KILLERS[name])
    result = _probe(path)
    assert result.returncode == 0, f"reader process died ({result.returncode}): {result.stderr[-400:]}"
    # meshio prints its own complaint to stdout before our line.
    assert "READER_ERROR" in result.stdout, result.stdout


def test_the_probe_itself_can_load_a_valid_inline_xdmf(tmp_path):
    path = tmp_path / "ok.xdmf"
    path.write_text(f"<Xdmf Version='3.0'><Domain><Grid Name='g'>{XDMF_GEOMETRY}{XDMF_TOPOLOGY}</Grid></Domain></Xdmf>")
    result = _probe(path)
    assert (result.returncode, result.stdout.strip()) == (0, "LOADED"), result.stderr[-400:]


# ── native readers that trusted what the file declares ─────────────────────
#
# Every file below is a few hundred bytes that claims to hold far more, or
# whose lists, counts or references do not match its own contents. Each used
# to end in a signal, a hang or gigabytes of memory inside VTK. The files are
# built in `tmp_path`, so nothing here lands in the fixture directory.


def _refused(path: Path, fragment: str) -> None:
    """The reader raises `ReaderError` naming the file and the problem, in a process that survives."""
    result = _probe(path)
    assert result.returncode == 0, f"reader process died ({result.returncode}): {result.stderr[-400:]}"
    lines = [line for line in result.stdout.splitlines() if line.startswith("READER_ERROR")]
    assert lines, f"not refused: {result.stdout.strip()[-300:]}"
    assert path.name in lines[0], lines[0]
    assert fragment in lines[0], lines[0]


# ── binary PLY: a list is as long as its own count says, not as long as the header hopes ──

PLY_HEADER = (
    "ply\nformat {fmt} 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\n"
    "element face {faces}\n{face_properties}\n{after}end_header\n"
)
EDGE_LIST = "element edge 1\nproperty list uchar int vertex_indices\n"
TRIANGLE = bytes([3]) + struct.pack("<3i", 0, 1, 2)


def _binary_ply(
    tmp_path: Path,
    faces: bytes,
    *,
    n_faces: int = 1,
    count: str = "uchar",
    fmt: str = "binary_little_endian",
    face_properties: str | None = None,
    after: str = "",
) -> Path:
    """Three vertices, then `n_faces` faces whose bytes are `faces` (then whatever `after` declares)."""
    header = PLY_HEADER.format(
        fmt=fmt,
        faces=n_faces,
        face_properties=face_properties or f"property list {count} int vertex_indices",
        after=after,
    )
    path = tmp_path / "mesh.ply"
    path.write_bytes(header.encode() + struct.pack("<9f" if "little" in fmt else ">9f", *range(9)) + faces)
    return path


@pytest.mark.parametrize(
    ("faces", "count", "n_faces", "after"),
    [
        (bytes([255]) + struct.pack("<3i", 0, 1, 2), "uchar", 1, ""),
        (struct.pack("<i3i", 2_000_000_000, 0, 1, 2), "int", 1, ""),
        (struct.pack("<I3i", 4_000_000_000, 0, 1, 2), "uint", 1, ""),
        (TRIANGLE + bytes([200]) + struct.pack("<3i", 0, 1, 2), "uchar", 2, ""),
        (struct.pack("<b3i", -1, 0, 1, 2), "char", 1, ""),
        (TRIANGLE + bytes([250]) + struct.pack("<2i", 0, 1), "uchar", 1, EDGE_LIST),
    ],
    ids=["count-255-body-short", "int-count-2e9", "uint-count-4e9", "second-face-lies", "negative-count", "list-in-a-later-element"],
)
def test_binary_ply_whose_list_outruns_the_file_is_refused(tmp_path, faces, count, n_faces, after):
    path = _binary_ply(tmp_path, faces, count=count, n_faces=n_faces, after=after)
    _refused(path, "'edge'" if after else "'face'")


@pytest.mark.parametrize(
    ("kwargs", "n_cells"),
    [
        ({"faces": TRIANGLE * 4, "n_faces": 4}, 4),
        ({"faces": TRIANGLE + bytes([4]) + struct.pack("<4i", 0, 1, 2, 0), "n_faces": 2}, 2),
        ({"faces": struct.pack(">H3i", 3, 0, 1, 2) * 2, "n_faces": 2, "count": "ushort", "fmt": "binary_big_endian"}, 2),
        (
            {
                "faces": (struct.pack("<B", 9) + TRIANGLE + struct.pack("<f", 0.5)) * 3,
                "n_faces": 3,
                "face_properties": "property uchar flag\nproperty list uchar int vertex_indices\nproperty float quality",
            },
            3,
        ),
        ({"faces": TRIANGLE + bytes([2]) + struct.pack("<2i", 0, 1), "after": EDGE_LIST}, 1),
    ],
    ids=["uniform-triangles", "triangle-then-quad", "big-endian-ushort-counts", "scalars-around-the-list", "list-in-a-later-element"],
)
def test_valid_binary_ply_is_not_refused(tmp_path, kwargs, n_cells):
    with open_dataset(_binary_ply(tmp_path, **kwargs)) as ds:
        mesh = ds.mesh(0)
    assert (mesh.n_points, mesh.n_cells) == (3, n_cells)


# ── XDMF: every DataItem and topology must agree with the data behind it ───

XINCLUDE = " xmlns:xi='http://www.w3.org/2001/XInclude'"


def _xdmf(tmp_path: Path, body: str, *, root: str = "") -> Path:
    path = tmp_path / "doc.xdmf"
    path.write_text(f"<Xdmf Version='3.0'{root}><Domain><Grid Name='g'>{body}</Grid></Domain></Xdmf>")
    return path


def _h5_geometry(tmp_path: Path, dimensions: str, *, rows: int = 4) -> str:
    """A Geometry whose points live in `d.h5` (`rows` of them) and which claims `dimensions`."""
    with h5py.File(tmp_path / "d.h5", "w") as handle:
        handle["pts"] = np.arange(3.0 * rows).reshape(rows, 3)
    return f"<Geometry GeometryType='XYZ'><DataItem Dimensions='{dimensions}' Format='HDF'>d.h5:/pts</DataItem></Geometry>"


# name -> (builder(tmp_path) -> the document, what the error has to say)
XDMF_HOSTILE = {
    "unknown-topology-type": (
        lambda d: _xdmf(d, XDMF_GEOMETRY + XDMF_TOPOLOGY.replace("Tetrahedron", "Bogus")), "TopologyType"
    ),
    "topology-without-a-type": (
        lambda d: _xdmf(d, XDMF_GEOMETRY + XDMF_TOPOLOGY.replace(" TopologyType='Tetrahedron'", "")), "TopologyType"
    ),
    "topology-of-type-no-topology": (
        lambda d: _xdmf(d, XDMF_GEOMETRY + XDMF_TOPOLOGY.replace("Tetrahedron", "NoTopology")), "TopologyType"
    ),
    "hdf-dimensions-larger-than-the-dataset": (
        lambda d: _xdmf(d, _h5_geometry(d, "4000 3") + XDMF_TOPOLOGY), "Dimensions"
    ),
    "hdf-dimensions-smaller-than-the-dataset": (
        lambda d: _xdmf(d, _h5_geometry(d, "2 3") + XDMF_TOPOLOGY), "Dimensions"
    ),
    "xinclude-of-a-file": (
        lambda d: (
            (d / "part.xml").write_text(XDMF_GEOMETRY),
            _xdmf(d, "<xi:include href='part.xml'/>" + XDMF_TOPOLOGY, root=XINCLUDE),
        )[1],
        "XInclude",
    ),
    "xinclude-of-an-absolute-file": (
        lambda d: (
            (d / "part.xml").write_text(XDMF_GEOMETRY),
            _xdmf(d, f"<xi:include href='{d / 'part.xml'}'/>" + XDMF_TOPOLOGY, root=XINCLUDE),
        )[1],
        "XInclude",
    ),
    "xinclude-pointing-nowhere": (
        lambda d: _xdmf(d, "<xi:include xpointer='element(/1/1/1/9)'/>" + XDMF_TOPOLOGY, root=XINCLUDE),
        "XInclude",
    ),
    "xinclude-by-xpath-pointing-nowhere": (
        lambda d: _xdmf(
            d,
            "<xi:include xpointer=\"xpointer(/Xdmf/Domain/Grid[@Name='absent']/Geometry)\"/>" + XDMF_TOPOLOGY,
            root=XINCLUDE,
        ),
        "XInclude",
    ),
    "xinclude-with-nothing-to-include": (
        lambda d: _xdmf(d, "<xi:include/>" + XDMF_TOPOLOGY, root=XINCLUDE), "XInclude"
    ),
    "dimensions-4e11": (
        lambda d: _xdmf(d, XDMF_GEOMETRY.replace("4 3", "400000000000 3") + XDMF_TOPOLOGY), "Dimensions"
    ),
    "dimensions-beyond-the-listed-values": (
        lambda d: _xdmf(d, XDMF_GEOMETRY.replace("4 3", "6 3") + XDMF_TOPOLOGY), "Dimensions"
    ),
    "number-of-elements-4e11": (
        lambda d: _xdmf(
            d, XDMF_GEOMETRY + XDMF_TOPOLOGY.replace("NumberOfElements='1'", "NumberOfElements='400000000000'")
        ),
        "NumberOfElements",
    ),
    "number-of-elements-beyond-the-connectivity": (
        lambda d: _xdmf(d, XDMF_GEOMETRY + XDMF_TOPOLOGY.replace("NumberOfElements='1'", "NumberOfElements='100'")),
        "NumberOfElements",
    ),
}


@pytest.mark.parametrize("name", sorted(XDMF_HOSTILE))
def test_xdmf_that_misdescribes_its_own_data_is_refused(tmp_path, name):
    build, fragment = XDMF_HOSTILE[name]
    _refused(build(tmp_path), fragment)


def test_xdmf_hdf_dataset_may_be_flattened_by_its_dimensions(tmp_path):
    """Dimensions and dataset only have to agree on how many values there are."""
    with open_dataset(_xdmf(tmp_path, _h5_geometry(tmp_path, "24", rows=8) + XDMF_TOPOLOGY)) as ds:
        assert ds.mesh(0).n_points == 8


@pytest.mark.parametrize(
    "topology",
    [
        XDMF_TOPOLOGY.replace("Tetrahedron", "tetrahedron"),
        XDMF_TOPOLOGY.replace("TopologyType", "Type"),
        XDMF_TOPOLOGY.replace("Dimensions='1 4'", "Dimensions='2 4'").replace("0 1 2 3<", "0 1 2 3 3 2 1 0<"),
    ],
    ids=["lower-case-type", "Type-attribute", "connectivity-longer-than-needed"],
)
def test_xdmf_spellings_vtk_accepts_are_not_refused(tmp_path, topology):
    with open_dataset(_xdmf(tmp_path, XDMF_GEOMETRY + topology)) as ds:
        mesh = ds.mesh(0)
    assert (mesh.n_points, mesh.n_cells) == (4, 1)


def test_xdmf_empty_compound_attribute_as_written_by_vtk_is_dropped(tmp_path):
    """vtkXdmfWriter leaves arrays of a type it cannot serialise empty. VTK's reader
    then returns uninitialised memory for them (zeros on macOS, garbage on Linux),
    so the file loads and the empty attribute is left out."""
    attribute = (
        "<Attribute Name='extra' AttributeType='None' Center='Node'>"
        "<DataItem Dimensions='4' NumberType='Compound' Format='XML'>\n\n</DataItem></Attribute>"
    )
    with open_dataset(_xdmf(tmp_path, XDMF_GEOMETRY + XDMF_TOPOLOGY + attribute)) as ds:
        mesh = ds.mesh(0)
        assert (mesh.n_points, mesh.n_cells) == (4, 1)
        assert "extra" not in mesh.point_data and "extra" not in ds.fields(0).point


def test_xdmf_empty_compound_attribute_cannot_ask_for_gigabytes(tmp_path):
    attribute = (
        "<Attribute Name='extra' AttributeType='None' Center='Node'>"
        "<DataItem Dimensions='4000000000' NumberType='Compound' Format='XML'></DataItem></Attribute>"
    )
    _refused(_xdmf(tmp_path, XDMF_GEOMETRY + XDMF_TOPOLOGY + attribute), "Dimensions")


def test_xdmf_xinclude_by_xpath_of_a_grid_in_the_same_file_loads(tmp_path):
    """FEniCS style: later steps point at the first grid's topology and geometry."""
    pointers = "".join(
        f"<xi:include xpointer=\"xpointer(/Xdmf/Domain/Grid/Grid[@Name='mesh']/{part})\"/>"
        for part in ("Topology", "Geometry")
    )
    path = tmp_path / "series.xdmf"
    path.write_text(
        f"<Xdmf Version='3.0'{XINCLUDE}><Domain><Grid Name='ts' GridType='Collection' CollectionType='Temporal'>"
        f"<Grid Name='mesh'><Time Value='0.0'/>{XDMF_GEOMETRY}{XDMF_TOPOLOGY}</Grid>"
        f"<Grid Name='again'><Time Value='1.0'/>{pointers}</Grid>"
        "</Grid></Domain></Xdmf>"
    )
    with open_dataset(path) as ds:
        assert ds.time_steps == (0.0, 1.0)
        assert [ds.mesh(i).n_points for i in range(2)] == [4, 4]


# ── EnSight Gold: the TIME section must hold what it announces ─────────────

ENSIGHT_GEOMETRY = (
    "geometry\nof one tetrahedron\nnode id off\nelement id off\npart\n         1\ntetra\ncoordinates\n         4\n"
    + "".join(f" {value:.5e}\n" for axis in zip((0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)) for value in axis)
    + "tetra4\n         1\n         1         2         3         4\n"
)
ENSIGHT_HEAD = "FORMAT\ntype: ensight gold\nGEOMETRY\nmodel: run.geo\n"
ENSIGHT_VARIABLE = "VARIABLE\nscalar per node: 1 step run.*****_n.step\n"
ENSIGHT_FILES = "filename start number: 0\nfilename increment: 1\n"


def _ensight(tmp_path: Path, text: str) -> Path:
    (tmp_path / "run.geo").write_text(ENSIGHT_GEOMETRY)
    path = tmp_path / "run.case"
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    ("time_section", "fragment"),
    [
        (f"TIME\ntime set: 1\nnumber of steps: 2000000000\n{ENSIGHT_FILES}time values: 0.0\n", "number of steps"),
        (f"TIME\ntime set: 1\nnumber of steps: 5\n{ENSIGHT_FILES}time values: 0.0 0.5 1.0\n", "number of steps"),
        (f"TIME\ntime set: 1\nnumber of steps: 3\n{ENSIGHT_FILES}", "time values"),
        (f"TIME\ntime set: 1\nnumber of steps: 0\n{ENSIGHT_FILES}time values:\n", "number of steps"),
        (f"TIME\ntime set: 1\nnumber of steps: -4\n{ENSIGHT_FILES}time values: 0.0 1.0\n", "number of steps"),
        (f"TIME\ntime set: 1\nnumber of steps: many\n{ENSIGHT_FILES}time values: 0.0 1.0\n", "number of steps"),
        (f"TIME\ntime set: 1\nnumber of steps: 3\n{ENSIGHT_FILES}time values: a b c\n", "time values"),
        (f"TIME\ntime set: 2\nnumber of steps: 2\n{ENSIGHT_FILES}time values: 0.0 1.0\n", "time set 1"),
    ],
    ids=[
        "2e9-steps",
        "more-steps-than-values",
        "no-values",
        "zero-steps",
        "negative-steps",
        "steps-not-a-number",
        "values-not-numbers",
        "variable-names-an-undefined-time-set",
    ],
)
def test_ensight_case_with_an_inconsistent_time_section_is_refused(tmp_path, time_section, fragment):
    _refused(_ensight(tmp_path, ENSIGHT_HEAD + ENSIGHT_VARIABLE + time_section), fragment)


@pytest.mark.parametrize(
    ("time_section", "times"),
    [
        (f"TIME\ntime set: 1\nnumber of steps: 3\n{ENSIGHT_FILES}time values: 0.0 0.5 1.0\n", (0.0, 0.5, 1.0)),
        (f"TIME\ntime set: 1\nnumber of steps: 3\n{ENSIGHT_FILES}time values: 0.0\n 0.5\n 1.0\n", (0.0, 0.5, 1.0)),
        (f"TIME\ntime set: 1\nnumber of steps: 2\n{ENSIGHT_FILES}time values: 0.0 0.5 1.0\n", (0.0, 0.5)),
        ("TIME\ntime set: 1\nnumber of steps: 3\nfilename numbers: 0 1 2\ntime values: 0.0 0.5 1.0\n", (0.0, 0.5, 1.0)),
        (
            # The layout foamToEnsight writes: padded columns, the values on the line after their key, a closing comment.
            "TIME\ntime set:               1\nnumber of steps:        3\nfilename start number:  0\n"
            "filename increment:     1\ntime values:\n 0.00000e+00  5.00000e-01  1.00000e+00 \n# end\n",
            (0.0, 0.5, 1.0),
        ),
    ],
    ids=["one-line", "values-on-several-lines", "fewer-steps-than-values", "filename-numbers", "foamToEnsight-layout"],
)
def test_consistent_ensight_time_sections_are_not_refused(tmp_path, time_section, times):
    with open_dataset(_ensight(tmp_path, ENSIGHT_HEAD + ENSIGHT_VARIABLE + time_section)) as ds:
        assert ds.time_steps == times


# ── legacy .vtk: POINTS and CELLS counts against the bytes that follow ─────


def _legacy(tmp_path: Path, header: str, payload: bytes = b"", *, binary: bool = False) -> Path:
    path = tmp_path / "mesh.vtk"
    path.write_bytes(f"# vtk DataFile Version 3.0\nhostile\n{'BINARY' if binary else 'ASCII'}\n{header}".encode() + payload)
    return path


_POINT = struct.pack(">3f", 0, 0, 0)

# name -> (builder(tmp_path) -> the file, what the error has to say)
LEGACY_HOSTILE = {
    "binary-points-4e9": (
        lambda d: _legacy(d, "DATASET POLYDATA\nPOINTS 4000000000 float\n", b"\0" * 12, binary=True),
        "POINTS",
    ),
    "binary-points-longer-than-the-file": (
        lambda d: _legacy(d, "DATASET POLYDATA\nPOINTS 5 float\n", b"\0" * 12, binary=True),
        "POINTS",
    ),
    "ascii-points-4e11": (
        lambda d: _legacy(d, "DATASET UNSTRUCTURED_GRID\nPOINTS 400000000000 float\n0 0 0\n"),
        "POINTS",
    ),
    "ascii-cells-4e11": (
        lambda d: _legacy(
            d,
            "DATASET UNSTRUCTURED_GRID\nPOINTS 4 float\n0 0 0 1 0 0 0 1 0 0 0 1\n"
            "CELLS 1 400000000000\n4 0 1 2 3\nCELL_TYPES 1\n10\n",
        ),
        "CELLS",
    ),
    "binary-cells-4e9": (
        lambda d: _legacy(
            d,
            "DATASET UNSTRUCTURED_GRID\nPOINTS 1 float\n",
            _POINT + b"\nCELLS 1 4000000000\n" + struct.pack(">5i", 4, 0, 1, 2, 3),
            binary=True,
        ),
        "CELLS",
    ),
    "binary-cell-types-4e9": (
        lambda d: _legacy(
            d,
            "DATASET UNSTRUCTURED_GRID\nPOINTS 1 float\n",
            _POINT + b"\nCELLS 1 2\n" + struct.pack(">2i", 1, 0) + b"\nCELL_TYPES 4000000000\n" + struct.pack(">i", 1),
            binary=True,
        ),
        "CELL_TYPES",
    ),
    "ascii-polygons-4e11": (
        lambda d: _legacy(d, "DATASET POLYDATA\nPOINTS 3 float\n0 0 0 1 0 0 0 1 0\nPOLYGONS 1 400000000000\n3 0 1 2\n"),
        "POLYGONS",
    ),
}


@pytest.mark.parametrize("name", sorted(LEGACY_HOSTILE))
def test_legacy_vtk_that_declares_more_than_the_file_holds_is_refused(tmp_path, name):
    build, fragment = LEGACY_HOSTILE[name]
    _refused(build(tmp_path), fragment)


def _legacy_meshes() -> dict[str, pv.DataSet]:
    sphere = pv.Sphere(theta_resolution=6, phi_resolution=6)
    sphere.point_data["height"] = sphere.points[:, 2]
    sphere.cell_data["area"] = np.ones(sphere.n_cells)
    beam = pv.examples.load_hexbeam()
    beam.point_data["x"] = beam.points[:, 0]
    image = pv.ImageData(dimensions=(3, 4, 2))
    image.point_data["id"] = np.arange(image.n_points, dtype=float)
    return {
        "polydata": sphere,
        "unstructured": beam,
        "structured": pv.StructuredGrid(*np.meshgrid(np.arange(3.0), np.arange(4.0), np.arange(2.0), indexing="ij")),
        "rectilinear": pv.RectilinearGrid(np.arange(3.0), np.arange(4.0), np.arange(2.0)),
        "image": image,
    }


@pytest.mark.parametrize("binary", [False, True], ids=["ascii", "binary"])
@pytest.mark.parametrize("kind", ["polydata", "unstructured", "structured", "rectilinear", "image"])
def test_legacy_vtk_files_written_by_vtk_are_not_refused(tmp_path, kind, binary):
    mesh = _legacy_meshes()[kind]
    path = tmp_path / "mesh.vtk"
    mesh.save(path, binary=binary)
    with open_dataset(path) as ds:
        loaded = ds.mesh(0)
    assert (loaded.n_points, loaded.n_cells) == (mesh.n_points, mesh.n_cells)
    assert set(loaded.array_names) == set(mesh.array_names)


@pytest.mark.parametrize("binary", [False, True], ids=["ascii", "binary"])
def test_legacy_vtk_in_the_old_4_2_layout_is_not_refused(tmp_path, binary):
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridWriter

    mesh = _legacy_meshes()["unstructured"]
    path = tmp_path / "old.vtk"
    writer = vtkUnstructuredGridWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(mesh)
    writer.SetFileVersion(42)
    if binary:
        writer.SetFileTypeToBinary()
    writer.Write()
    assert path.read_bytes().startswith(b"# vtk DataFile Version 4.2")
    with open_dataset(path) as ds:
        assert (ds.mesh(0).n_points, ds.mesh(0).n_cells) == (mesh.n_points, mesh.n_cells)


# ── HDF5 point cloud: a dataset has to be backed by bytes that are stored ──


def test_hdf5_point_cloud_declaring_far_more_points_than_it_stores_is_refused(tmp_path):
    path = tmp_path / "cloud.hdf5"
    with h5py.File(path, "w") as handle:
        # 30 million points, none ever written: a file of about a kilobyte.
        handle.create_dataset("points", shape=(30_000_000, 3), dtype="u1", chunks=(1 << 16, 3))
    assert path.stat().st_size < 4096
    _refused(path, "points")


def test_hdf5_point_cloud_written_compressed_is_not_refused(tmp_path):
    path = tmp_path / "packed.hdf5"
    with h5py.File(path, "w") as handle:
        handle.create_dataset("points", data=np.zeros((200_000, 3)), compression="gzip", chunks=(1 << 14, 3))
        handle.create_dataset("pressure", data=np.zeros(200_000), compression="gzip")
    with open_dataset(path) as ds:
        mesh = ds.mesh(0)
    assert (mesh.n_points, "pressure" in mesh.point_data) == (200_000, True)
