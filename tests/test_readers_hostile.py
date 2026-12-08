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
