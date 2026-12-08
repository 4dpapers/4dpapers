"""Single-file meshes: one step, read whole."""
from __future__ import annotations

import gzip
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

import meshio
import pyvista as pv

from ._dataset import Dataset, ReaderError
from ._ply import check_ply
from ._registry import Format, register


def _read_meshio(path: Path) -> pv.DataSet:
    return pv.from_meshio(meshio.read(str(path)))


def _read_ply(path: Path) -> pv.DataSet:
    check_ply(path)
    mesh = pv.read(str(path))
    # vtkPLYReader stores face indices unchecked; rendering such a mesh crashes.
    if mesh.n_cells and mesh.GetPolys().GetConnectivityArray().GetRange()[1] >= mesh.n_points:
        raise ReaderError(f"{path.name}: a face refers to a vertex that does not exist")
    return mesh


def _read_ply_gz(path: Path) -> pv.DataSet:
    with tempfile.TemporaryDirectory(prefix="4dpapers-ply-") as scratch:
        plain = Path(scratch) / path.name[: -len(".gz")]
        with gzip.open(path, "rb") as packed, open(plain, "wb") as out:
            shutil.copyfileobj(packed, out)
        return _read_ply(plain)


def _read_vtk(path: Path) -> pv.DataSet:
    return pv.read(str(path))


_READERS: dict[str, Callable[[Path], pv.DataSet]] = {
    ".vtk": _read_vtk,
    ".vtu": _read_vtk,
    ".vtp": _read_vtk,
    ".stl": _read_vtk,
    ".obj": _read_vtk,
    ".ply": _read_ply,
    ".ply.gz": _read_ply_gz,
    ".med": _read_meshio,
    ".msh": _read_meshio,
    ".inp": _read_meshio,
}


def mesh_suffix(path: Path) -> str | None:
    """The single-file mesh suffix of `path`, if it has one."""
    name = path.name.lower()
    return max((s for s in _READERS if name.endswith(s)), key=len, default=None)


def read_mesh_file(path: Path) -> pv.DataSet:
    suffix = mesh_suffix(path)
    if suffix is None:
        raise ReaderError(f"{path.name}: not a single-file mesh format")
    return _READERS[suffix](path)


class StaticDataset(Dataset):
    def __init__(self, path: Path, cache_size: int | None) -> None:
        super().__init__(path, (0.0,), cache_size=cache_size)

    def _read(self, step: int) -> pv.DataSet:
        return read_mesh_file(self.path)


register(Format(name="static", suffixes=tuple(_READERS), open=StaticDataset))
