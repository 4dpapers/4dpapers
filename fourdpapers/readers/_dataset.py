"""The `Dataset` contract shared by every format."""
from __future__ import annotations

import operator
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal, NamedTuple

import numpy as np
import pyvista as pv
from vtkmodules.util.numpy_support import vtk_to_numpy

from ._blocks import Appended, append, fields_agree, fuse, interface_map, leaves

DEFAULT_CACHE_SIZE = 4

Association = Literal["point", "cell"]


class ReaderError(ValueError):
    """A dataset exists but cannot be read as what its name says it is."""


class UnsupportedFormat(ReaderError):
    """No registered format claims the path."""


class Fields(NamedTuple):
    """Sorted array names, by where the data lives."""

    point: tuple[str, ...]
    cell: tuple[str, ...]


class Dataset(ABC):
    """One simulation result: a mesh per time step, read on demand.

    A format implements `_read`; everything else is uniform across formats:

    * `mesh(step)` raises `IndexError` for any step outside
      `range(n_steps)`, negative ones included, and `ReaderError` for a step
      that cannot be read, holds no points, or has a cell naming a point it
      lacks.
    * A mesh shares no arrays with the reader or with other steps, so
      editing it in place changes only that cached object, never another
      step or a re-read after it was dropped.
    * At most `cache_size` meshes are kept (least recently used is dropped;
      `None` keeps all). While a step is cached, `mesh(step)` returns the
      same object.
    * After `close()` every read raises `ReaderError`.
    * A step made of several blocks is appended into one mesh, and the
      blocks are joined at the nodes they share (see `_blocks.combine` for
      when two copies of a node are one) once for the whole dataset: only if
      every step agrees on every interface, so that every step has the same
      points in the same order. The first multi-block read reads every step
      once to decide (see `_decide_joins`).
    """

    def __init__(
        self,
        path: Path,
        time_steps: Sequence[float],
        *,
        cache_size: int | None = DEFAULT_CACHE_SIZE,
    ) -> None:
        if cache_size is not None and cache_size < 0:
            raise ValueError(f"cache_size must be >= 0 or None, got {cache_size}")
        self.path = Path(path)
        self._time_steps = tuple(float(t) for t in time_steps)
        self._cache_size = cache_size
        self._cache: OrderedDict[int, pv.DataSet] = OrderedDict()
        self._names: dict[int, Fields] = {}
        self._ranges: dict[tuple[int, str, Association], tuple[float, float] | None] = {}
        self._closed = False
        # Block layout -> join map, decided on the first multi-block read; {} joins nothing.
        self._joins: dict[tuple[int, ...], np.ndarray] | None = None

    @abstractmethod
    def _read(self, step: int) -> pv.DataSet | pv.MultiBlock:
        """Read one in-range step from disk. May raise anything."""

    def _release(self) -> None:
        """Free whatever the format holds open. Called once, by `close()`."""

    def _all_fields(self) -> Fields | None:
        """Names over all steps, if the format knows them without reading."""
        return None

    @property
    def time_steps(self) -> tuple[float, ...]:
        return self._time_steps

    @property
    def n_steps(self) -> int:
        return len(self._time_steps)

    @property
    def closed(self) -> bool:
        return self._closed

    def mesh(self, step: int) -> pv.DataSet:
        step = self._checked(step)
        if step in self._cache:
            self._cache.move_to_end(step)
            return self._cache[step]
        mesh = self._load(step)
        if self._cache_size != 0:
            self._cache[step] = mesh
            if self._cache_size is not None and len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return mesh

    def fields(self, step: int | None = None) -> Fields:
        """Field names at `step`, or the union over every step when `None`.

        Unless the format can list names from metadata, the union has to read
        every step once (names are then remembered), which is slow on a long
        series of large meshes.
        """
        if step is not None:
            return self._fields_at(self._checked(step))
        self._check_open()
        known = self._all_fields()
        if known is not None:
            return known
        per_step = [self._fields_at(i) for i in range(self.n_steps)]
        return Fields(
            point=tuple(sorted({n for f in per_step for n in f.point})),
            cell=tuple(sorted({n for f in per_step for n in f.cell})),
        )

    def field_range(
        self,
        field: str,
        steps: Iterable[int] | None = None,
        *,
        association: Association | None = None,
    ) -> tuple[float, float]:
        """(min, max) of `field` over `steps` (default: all steps).

        Vectors and tensors are reduced to their Euclidean magnitude and
        non-finite values are ignored. With `association=None` point data is
        used where the step has it, cell data otherwise. Steps that lack the
        field are skipped; `KeyError` if none of them has it, `ReaderError`
        if it has no finite value.
        """
        if association not in (None, "point", "cell"):
            raise ValueError(f"association must be 'point', 'cell' or None, got {association!r}")
        self._check_open()
        selected = range(self.n_steps) if steps is None else [self._checked(s) for s in steps]
        found = False
        low, high = np.inf, -np.inf
        for step in selected:
            mesh = None if step in self._names else self._peek(step)
            names = self._names[step]
            candidates = (association,) if association else ("point", "cell")
            where = next((w for w in candidates if field in getattr(names, w)), None)
            if where is None:
                continue
            found = True
            key = (step, field, where)
            if key not in self._ranges:
                mesh = self._peek(step) if mesh is None else mesh
                self._ranges[key] = _array_range(mesh, field, where)
            bounds = self._ranges[key]
            if bounds is not None:
                low, high = min(low, bounds[0]), max(high, bounds[1])
        if not found:
            raise KeyError(f"field {field!r} not found in {self.path} at the requested steps")
        if low > high:
            raise ReaderError(f"field {field!r} in {self.path} has no finite values")
        return float(low), float(high)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cache.clear()
        self._release()

    def __enter__(self) -> Dataset:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _check_open(self) -> None:
        if self._closed:
            raise ReaderError(f"{self.path}: dataset is closed")

    def _checked(self, step: int) -> int:
        self._check_open()
        step = operator.index(step)
        if not 0 <= step < self.n_steps:
            raise IndexError(f"step {step} out of range for {self.path} ({self.n_steps} steps)")
        return step

    def _load(self, step: int) -> pv.DataSet:
        try:
            raw = self._read(step)
        except ReaderError:
            raise
        # SystemExit: meshio calls sys.exit() on files it cannot parse.
        except (Exception, SystemExit) as exc:
            raise ReaderError(f"{self.path}: cannot read step {step}: {exc}") from exc
        check_connectivity(raw, self.path)
        mesh = self._joined(step, raw) if isinstance(raw, pv.MultiBlock) else raw
        if mesh is None or mesh.n_points <= 0:
            raise ReaderError(f"{self.path}: step {step} contains no points")
        self._names[step] = Fields(
            point=tuple(sorted(mesh.point_data.keys())),
            cell=tuple(sorted(mesh.cell_data.keys())),
        )
        return mesh

    def _joined(self, step: int, raw: pv.MultiBlock) -> pv.DataSet | None:
        appended = append(raw)
        if appended is None or appended.owner is None:
            return None if appended is None else appended.mesh
        if self._joins is None:
            self._joins = self._decide_joins(step, appended)
        target = self._joins.get(appended.layout)
        return appended.mesh if target is None else fuse(appended.mesh, target)

    def _decide_joins(self, first: int, appended: Appended) -> dict[tuple[int, ...], np.ndarray]:
        """The join map of each block layout, or {} when no step is joined.

        Each step's map comes from its own geometry (a moving mesh has new
        positions at every step). The blocks are joined only if every step
        of one layout has the same map, and every step's point fields agree
        on it; otherwise no step is joined, and every step keeps its blocks as
        stored. Steps that cannot be read, or hold one block, do not vote.
        """
        maps: dict[tuple[int, ...], np.ndarray | None] = {}
        for step in range(self.n_steps):
            if step == first:
                current = appended
            else:
                try:
                    raw = self._read(step)
                except (Exception, SystemExit):
                    continue
                current = append(raw) if isinstance(raw, pv.MultiBlock) else None
                if current is None or current.owner is None:
                    continue
            target = interface_map(current)
            layout = current.layout
            if layout in maps:
                known = maps[layout]
                if (known is None) != (target is None) or (target is not None and not np.array_equal(known, target)):
                    return {}
            maps[layout] = target
            if target is not None and not fields_agree(current.mesh, target):
                return {}
        return {layout: target for layout, target in maps.items() if target is not None}

    def _peek(self, step: int) -> pv.DataSet:
        """The step's mesh without inserting it into, or reordering, the cache."""
        return self._cache[step] if step in self._cache else self._load(step)

    def _fields_at(self, step: int) -> Fields:
        if step not in self._names:
            self._peek(step)
        return self._names[step]


def check_connectivity(block: pv.DataSet | pv.MultiBlock | None, source: Path) -> None:
    """Raise `ReaderError` if a cell names a point its mesh does not have.

    Most VTK readers store connectivity unchecked, and `extract_surface`
    then reads past the end of the points array. Merging meshes first would
    hide the problem, so parts are checked before they are combined.
    """
    for mesh in leaves(block):
        if isinstance(mesh, pv.UnstructuredGrid):
            # Polyhedra keep their faces apart from the cell connectivity.
            arrays = [mesh.GetCells(), mesh.GetPolyhedronFaces()]
        elif isinstance(mesh, pv.PolyData):
            arrays = [mesh.GetVerts(), mesh.GetLines(), mesh.GetPolys(), mesh.GetStrips()]
        else:
            continue
        for cells in arrays:
            ids = vtk_to_numpy(cells.GetConnectivityArray()) if cells is not None else ()
            if len(ids) and (ids.min() < 0 or ids.max() >= mesh.n_points):
                raise ReaderError(f"{source}: a cell refers to a point that does not exist ({mesh.n_points} points)")


def _array_range(mesh: pv.DataSet, field: str, where: Association) -> tuple[float, float] | None:
    data = mesh.point_data if where == "point" else mesh.cell_data
    values = np.asarray(data[field])
    if not np.issubdtype(values.dtype, np.number):
        raise ReaderError(f"field {field!r} is not numeric ({values.dtype})")
    if values.ndim > 1:
        values = np.linalg.norm(values.reshape(len(values), -1).astype(float), axis=1)
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return None
    return float(finite.min()), float(finite.max())
