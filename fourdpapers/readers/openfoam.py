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
from vtkmodules.util.numpy_support import vtk_to_numpy
from vtkmodules.vtkIOParallel import vtkPOpenFOAMReader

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


def _enable_arrays(reader: Algorithm, *, with_patches: bool = False) -> None:
    # Re-enabled before every read: fields first written at a later time are
    # listed by the reader but start out disabled.
    reader.EnableAllCellArrays()
    reader.EnableAllPointArrays()
    patches = _names(reader.GetNumberOfPatchArrays(), reader.GetPatchArrayName)
    if _INTERNAL in patches:
        for patch in patches:
            # A decomposed case also reads its physical boundary patches: their
            # face values give the points on the boundary their values.
            wanted = patch == _INTERNAL or (with_patches and patch.startswith("patch/"))
            reader.SetPatchArrayStatus(patch, int(wanted))


def _enable_arrays_and_patches(reader: Algorithm) -> None:
    _enable_arrays(reader, with_patches=True)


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


def _merge_processors(mesh: pv.UnstructuredGrid, boundary: pv.MultiBlock | None) -> pv.UnstructuredGrid:
    """Join the per-processor meshes into one, with point data as in a serial read.

    Each processor carries its own copy of the points on processor boundaries;
    without merging them the interfaces render as walls. The reader also
    interpolates cell data to points one processor at a time, treating each
    processor boundary as a wall, so point values near the seams are wrong.

    For a whole case the reader gives a point the plain mean of the cells
    around it, and a point on the boundary the plain mean of the values on the
    boundary faces around it. Both are recomputed here on the merged mesh, so
    a decomposed case reads exactly like its reconstructed twin.
    """
    merged = mesh.clean(tolerance=0.0, produce_merge_map=False, average_point_data=False)
    fields = [
        name for name in merged.point_data.keys()
        if name in merged.cell_data and np.asarray(merged.point_data[name]).dtype.kind == "f"
    ]
    if not fields:
        return merged
    from_cells = merged.cell_data_to_point_data(pass_cell_data=False)
    sums, counts = _boundary_face_means(merged, boundary, fields)
    on_boundary = counts > 0
    for name in fields:
        values = np.array(from_cells.point_data[name], dtype=np.float64)
        if name in sums:
            shape = (-1,) + values.shape[1:]
            values[on_boundary] = (sums[name][on_boundary].reshape(shape)
                                   / counts[on_boundary].reshape((-1,) + (1,) * (values.ndim - 1)))
        merged.point_data[name] = values.astype(np.asarray(merged.point_data[name]).dtype)
    return merged


def _boundary_face_means(merged: pv.UnstructuredGrid, boundary: pv.MultiBlock | None, fields: list[str]):
    """Per merged point: the sum of each field over the boundary faces that touch
    it, and how many faces that is."""
    counts = np.zeros(merged.n_points, dtype=np.int64)
    sums: dict[str, np.ndarray] = {}
    if boundary is None:
        return sums, counts
    points = np.ascontiguousarray(merged.points)
    index = {row.tobytes(): i for i, row in enumerate(points)}
    patches = [patch for patch in _leaves(boundary) if patch is not None and patch.n_cells]
    for patch in patches:
        polys = patch.GetPolys()
        offsets = vtk_to_numpy(polys.GetOffsetsArray()).astype(np.int64)
        connectivity = vtk_to_numpy(polys.GetConnectivityArray()).astype(np.int64)
        patch_points = np.ascontiguousarray(np.asarray(patch.points, dtype=points.dtype))
        try:
            to_merged = np.fromiter((index[row.tobytes()] for row in patch_points), np.int64, len(patch_points))
        except KeyError:
            raise ReaderError("a boundary patch has a point that is not on the merged mesh") from None
        face_of = np.repeat(np.arange(len(offsets) - 1), np.diff(offsets))
        targets = to_merged[connectivity]
        np.add.at(counts, targets, 1)
        for name in fields:
            if name not in patch.cell_data:
                continue
            face_values = np.asarray(patch.cell_data[name], dtype=np.float64)
            acc = sums.setdefault(name, np.zeros((merged.n_points,) + face_values.shape[1:]))
            np.add.at(acc, targets, face_values[face_of])
    return sums, counts


def _leaves(block) -> list:
    if isinstance(block, pv.MultiBlock):
        return [leaf for child in block for leaf in _leaves(child)]
    return [block]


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
        prepare = _enable_arrays_and_patches if self._decomposed else _enable_arrays
        super().__init__(path, reader, cache_size, prepare=prepare, select=self._internal_mesh)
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

    def _internal_mesh(self, output: pv.DataObject) -> pv.DataSet | pv.MultiBlock | None:
        # Without an internal mesh the blocks are joined by `Dataset`, for every step at once.
        mesh = output[_INTERNAL] if _INTERNAL in output.keys() else output
        if self._decomposed and isinstance(mesh, pv.UnstructuredGrid):
            boundary = output["boundary"] if "boundary" in output.keys() else None
            mesh = _merge_processors(mesh, boundary)
        return mesh

    def _all_fields(self) -> Fields:
        reader = self._algorithm
        cell = set(_names(reader.GetNumberOfCellArrays(), reader.GetCellArrayName))
        point = set(_names(reader.GetNumberOfPointArrays(), reader.GetPointArrayName))
        if reader.GetCreateCellToPoint():
            point |= cell
        return Fields(point=tuple(sorted(point)), cell=tuple(sorted(cell)))


register(Format(name="openfoam", suffixes=(".foam", ".openfoam"), open=OpenFOAMDataset))
