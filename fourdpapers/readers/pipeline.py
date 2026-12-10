"""Datasets served by a time-aware VTK reader algorithm.

Time is driven through the VTK pipeline (`TIME_STEPS` / `UpdateTimeStep`),
which every VTK reader implements, instead of pyvista's per-reader time
wrappers, which are missing for CGNS and break on time-less XDMF and EnSight.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyvista as pv
from vtkmodules.vtkCommonExecutionModel import vtkStreamingDemandDrivenPipeline

from ._dataset import Dataset, ReaderError
from ._guards import check_ensight_case
from ._registry import Format, register

Algorithm = Any  # a vtkAlgorithm; vtkmodules ships no usable type stubs


def _run(action: Callable[[], object]) -> None:
    """Run a VTK call, turning anything VTK reports as an error into an exception."""
    with pv.VtkErrorCatcher(raise_errors=True):
        action()


class PipelineDataset(Dataset):
    """`prepare` runs before each read; `select` picks the mesh out of the output."""

    def __init__(
        self,
        path: Path,
        algorithm: Algorithm,
        cache_size: int | None,
        *,
        prepare: Callable[[Algorithm], None] | None = None,
        select: Callable[[pv.DataObject], pv.DataSet | pv.MultiBlock | None] | None = None,
    ) -> None:
        try:
            _run(algorithm.UpdateInformation)
        except Exception as exc:
            raise ReaderError(f"{path}: {exc}") from exc
        times = algorithm.GetOutputInformation(0).Get(vtkStreamingDemandDrivenPipeline.TIME_STEPS())
        self._timed = bool(times)
        super().__init__(path, times or (0.0,), cache_size=cache_size)
        self._algorithm = algorithm
        self._prepare = prepare
        self._select = select

    def _read(self, step: int) -> pv.DataSet | pv.MultiBlock | None:
        algorithm = self._algorithm
        if self._prepare is not None:
            self._prepare(algorithm)
        if self._timed:
            _run(lambda: algorithm.UpdateTimeStep(self.time_steps[step]))
        else:
            _run(algorithm.Update)
        output = pv.wrap(algorithm.GetOutputDataObject(0))
        mesh = self._select(output) if self._select is not None else output
        # The reader owns its output and may share arrays (the points of a static mesh)
        # between steps and re-reads; the caller gets a mesh of its own to edit.
        return None if mesh is None else mesh.copy(deep=True)

    def _release(self) -> None:
        self._algorithm = None


def _from_pyvista(
    configure: Callable[[str], pv.BaseReader], check: Callable[[Path], None] | None = None
) -> Callable[[Path, int | None], Dataset]:
    """`check` looks at the file before VTK does; it raises `ReaderError` for a file VTK cannot survive."""

    def open_(path: Path, cache_size: int | None) -> Dataset:
        if check is not None:
            try:
                check(path)
            except OSError as exc:
                raise ReaderError(f"{path}: {exc}") from exc
        try:
            reader = configure(str(path))
        except Exception as exc:
            raise ReaderError(f"{path}: {exc}") from exc
        return PipelineDataset(path, reader.reader, cache_size)

    return open_


def _cgns(path: str) -> pv.BaseReader:
    reader = pv.CGNSReader(path)
    reader.enable_all_bases()
    reader.enable_all_families()
    return reader


register(Format(name="ensight", suffixes=(".case",), open=_from_pyvista(pv.EnSightReader, check_ensight_case)))
register(Format(name="exodus", suffixes=(".exo", ".e", ".ex2"), open=_from_pyvista(pv.ExodusIIReader)))
register(Format(name="cgns", suffixes=(".cgns",), open=_from_pyvista(_cgns)))
