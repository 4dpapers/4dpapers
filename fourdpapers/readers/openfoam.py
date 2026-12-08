"""OpenFOAM cases, reconstructed or decomposed, opened through a `.foam` marker.

Decomposed cases are read in place by VTK's parallel-aware reader, so nothing
is staged in a temporary directory.
"""
from __future__ import annotations

import gzip
import os
import re
from pathlib import Path

import numpy as np
import pyvista as pv
from vtkmodules.vtkIOParallel import vtkPOpenFOAMReader

from ._blocks import combine
from ._dataset import Fields, ReaderError
from ._registry import Format, register
from .pipeline import Algorithm, PipelineDataset

_PROCESSOR = re.compile(r"processor\d+")
_COLLATED = re.compile(r"processors\d+")
_TIME = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_VOL_FIELD = re.compile(rb"\bclass\s+vol\w*Field\s*;")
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


def _time_directories(directory: Path, *, with_files: bool = False) -> dict[float, Path]:
    """The numerically named sub-directories of `directory`, by time value.

    With `with_files`, only those holding at least one file: an empty time
    directory carries no data.
    """
    found: dict[float, Path] = {}
    with os.scandir(directory) as entries:
        for entry in entries:
            if _TIME.fullmatch(entry.name) and entry.is_dir() and (not with_files or _field_files(entry.path)):
                found[float(entry.name)] = Path(entry.path)
    return found


def _field_files(directory: str | Path) -> set[str]:
    """Names, without `.gz`, of the visible files in `directory`."""
    with os.scandir(directory) as entries:
        return {e.name.removesuffix(".gz") for e in entries if e.is_file() and not e.name.startswith(".")}


def _is_volume_field(directory: Path, name: str) -> bool:
    """Whether `directory/name` (or `name.gz`) is a volScalarField, volVectorField, ..."""
    for candidate, opener in ((directory / name, open), (directory / f"{name}.gz", gzip.open)):
        try:
            with opener(candidate, "rb") as stream:
                return _VOL_FIELD.search(stream.read(2048)) is not None
        except (OSError, EOFError):
            continue
    return False


def _prefers_reconstructed(case: Path, processors: list[Path]) -> bool:
    """A case with a whole mesh and at least as many times as any processor has is read whole."""
    if not (case / "constant" / "polyMesh").is_dir():
        return False
    whole = len(_time_directories(case, with_files=True))
    return all(len(_time_directories(p, with_files=True)) <= whole for p in processors)


def _merge_processors(mesh: pv.UnstructuredGrid) -> pv.UnstructuredGrid:
    """Join the per-processor meshes into one, with point data as in a serial read.

    Each processor carries its own copy of the points on processor boundaries;
    without merging them the interfaces render as walls. The reader also
    interpolates cell data to points one processor at a time, so a point
    on a seam only sees its own processor's cells (and the processor patch as
    if it were a wall). Those points are recomputed from the merged cells,
    which is what the reader does with a whole mesh at points that are not on
    a boundary patch. Seam points that are also on a boundary patch get the
    plain cell average, where a whole mesh would use the patch values, which
    differ for anything but zero-gradient patches.
    """
    merged = mesh.clean(tolerance=0.0, produce_merge_map=True, average_point_data=False)
    sources = merged.field_data["PointMergeMap"]
    del merged.field_data["PointMergeMap"]
    seam = np.bincount(sources, minlength=merged.n_points) > 1
    if seam.any():
        averaged = merged.cell_data_to_point_data()
        for name in merged.point_data.keys():
            values = np.array(merged.point_data[name])
            if name in merged.cell_data and name in averaged.point_data and values.dtype.kind == "f":
                values[seam] = averaged.point_data[name][seam]
                merged.point_data[name] = values
    return merged


class OpenFOAMDataset(PipelineDataset):
    def __init__(self, path: Path, cache_size: int | None) -> None:
        case = path.parent
        entries = [e for e in case.iterdir() if e.is_dir()]
        processors = sorted((e for e in entries if _PROCESSOR.fullmatch(e.name)), key=lambda e: int(e.name[9:]))
        collated = [e for e in entries if _COLLATED.fullmatch(e.name)]
        whole = _time_directories(case) if collated else {}
        for directory in collated:
            later = sorted(set(_time_directories(directory)) - set(whole))
            if later:
                raise ReaderError(
                    f"{path}: {directory.name}/ holds times {later} that the top level lacks; the collated "
                    "processorsN/ layout is not supported, run `reconstructPar` first"
                )
        self._decomposed = bool(processors) and not _prefers_reconstructed(case, processors)
        if not self._decomposed and not (case / "constant").is_dir():
            hint = "; the collated processorsN/ layout is not supported" if collated else ""
            raise ReaderError(f"{path}: case has no constant/ or processor<N>/ directory{hint}")
        reader = vtkPOpenFOAMReader()
        reader.SetCaseType(_DECOMPOSED if self._decomposed else _RECONSTRUCTED)
        reader.SetFileName(str(path))
        super().__init__(path, reader, cache_size, prepare=_enable_arrays, select=self._internal_mesh)
        self._processor_times = {p.name: _time_directories(p) for p in processors} if self._decomposed else {}
        if self._decomposed:
            # The reader lists the times of processor0 only; a time any processor has is a step.
            every = sorted({t for times in self._processor_times.values() for t in times})
            self._time_steps = tuple(every) or self._time_steps

    def _read(self, step: int) -> pv.DataSet | pv.MultiBlock | None:
        if self._decomposed:
            self._check_processors(self.time_steps[step])
        return super()._read(step)

    def _check_processors(self, time: float) -> None:
        """Raise unless every processor holds this time, with the same fields."""
        holders = {name: times[time] for name, times in self._processor_times.items() if time in times}
        if len(holders) < len(self._processor_times):
            label = next(iter(holders.values())).name if holders else f"{time:g}"
            absent = next(name for name in self._processor_times if name not in holders)
            raise ReaderError(f"{self.path}: {absent} has no time directory {label}/ (other processors do)")
        files = {name: _field_files(directory) for name, directory in holders.items()}
        everything = set().union(*files.values())
        for name, present in files.items():
            for field in sorted(everything - present):
                donor = next(other for other, names in files.items() if field in names)
                if _is_volume_field(holders[donor], field):
                    raise ReaderError(
                        f"{self.path}: {name} lacks field {field!r} at time {holders[donor].name} "
                        f"(present on {donor})"
                    )

    def _internal_mesh(self, output: pv.DataObject) -> pv.DataSet | None:
        mesh = output[_INTERNAL] if _INTERNAL in output.keys() else combine(output)
        if self._decomposed and isinstance(mesh, pv.UnstructuredGrid):
            mesh = _merge_processors(mesh)
        return mesh

    def _all_fields(self) -> Fields:
        reader = self._algorithm
        cell = set(_names(reader.GetNumberOfCellArrays(), reader.GetCellArrayName))
        point = set(_names(reader.GetNumberOfPointArrays(), reader.GetPointArrayName))
        if reader.GetCreateCellToPoint():
            point |= cell
        return Fields(point=tuple(sorted(point)), cell=tuple(sorted(cell)))


register(Format(name="openfoam", suffixes=(".foam", ".openfoam"), open=OpenFOAMDataset))
