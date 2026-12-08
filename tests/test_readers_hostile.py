"""Inputs that used to kill the interpreter.

Each case runs in a child process: if the guard in front of the native
reader regresses, the child dies and the test fails, instead of the crash
taking pytest down with it.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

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


def _probe(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", PROBE, str(path)], capture_output=True, text=True, timeout=120
    )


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
