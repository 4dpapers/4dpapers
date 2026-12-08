"""OpenFOAM cases, reconstructed or decomposed, opened through a `.foam` marker.

Decomposed cases are read in place by VTK's parallel-aware reader, so nothing
is staged in a temporary directory.
"""
from __future__ import annotations

import re
from pathlib import Path

import pyvista as pv
from vtkmodules.vtkIOParallel import vtkPOpenFOAMReader

from ._blocks import combine
from ._dataset import Fields, ReaderError
from ._registry import Format, register
from .pipeline import Algorithm, PipelineDataset

_PROCESSOR = re.compile(r"processor\d+")
_COLLATED = re.compile(r"processors\d+")
_DECOMPOSED, _RECONSTRUCTED = 0, 1
_INTERNAL = "internalMesh"


def _names(count: int, name_at) -> list[str]:
    return [name_at(i) for i in range(count)]


def _enable_arrays(reader: Algorithm) -> None:
    # Re-enabled before every read: fields first written at a later time are
    # listed by the reader but start out disabled.
    reader.EnableAllCellArrays()
    reader.EnableAllPointArrays()
    patches = _names(reader.GetNumberOfPatchArrays(), reader.GetPatchArrayName)
    if _INTERNAL in patches:
        for patch in patches:
            reader.SetPatchArrayStatus(patch, int(patch == _INTERNAL))


class OpenFOAMDataset(PipelineDataset):
    def __init__(self, path: Path, cache_size: int | None) -> None:
        entries = list(path.parent.iterdir())
        self._decomposed = any(_PROCESSOR.fullmatch(e.name) and e.is_dir() for e in entries)
        if not self._decomposed and not (path.parent / "constant").is_dir():
            collated = any(_COLLATED.fullmatch(e.name) and e.is_dir() for e in entries)
            hint = "; the collated processorsN/ layout is not supported" if collated else ""
            raise ReaderError(f"{path}: case has no constant/ or processor<N>/ directory{hint}")
        reader = vtkPOpenFOAMReader()
        reader.SetCaseType(_DECOMPOSED if self._decomposed else _RECONSTRUCTED)
        reader.SetFileName(str(path))
        super().__init__(path, reader, cache_size, prepare=_enable_arrays, select=self._internal_mesh)

    def _internal_mesh(self, output: pv.DataObject) -> pv.DataSet | None:
        mesh = output[_INTERNAL] if _INTERNAL in output.keys() else combine(output)
        if self._decomposed and isinstance(mesh, pv.UnstructuredGrid):
            # Each processor carries its own copy of the points on processor
            # boundaries; without merging them the interfaces render as walls.
            mesh = mesh.clean(tolerance=0.0, produce_merge_map=False)
        return mesh

    def _all_fields(self) -> Fields:
        reader = self._algorithm
        cell = set(_names(reader.GetNumberOfCellArrays(), reader.GetCellArrayName))
        point = set(_names(reader.GetNumberOfPointArrays(), reader.GetPointArrayName))
        if reader.GetCreateCellToPoint():
            point |= cell
        return Fields(point=tuple(sorted(point)), cell=tuple(sorted(cell)))


register(Format(name="openfoam", suffixes=(".foam", ".openfoam"), open=OpenFOAMDataset))
