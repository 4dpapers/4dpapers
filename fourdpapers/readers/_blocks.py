"""Collapse multi-block reader output into one dataset."""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import NamedTuple

import numpy as np
import pyvista as pv
from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray, vtk_to_numpy
from vtkmodules.vtkCommonDataModel import vtkStaticPointLocator

# Points of different blocks closer than this fraction of the diagonal of the
# combined bounding box are the same node.
MERGE_TOLERANCE = 1e-6
# Two copies of a node agree on a floating-point field when they differ by no
# more than this fraction of the field's largest magnitude in the step.
VALUE_TOLERANCE = 1e-6


def leaves(block: pv.DataSet | pv.MultiBlock | None) -> Iterator[pv.DataSet]:
    """Every non-empty dataset in a (possibly nested) multi-block."""
    if isinstance(block, pv.MultiBlock):
        for child in block:
            yield from leaves(child)
    elif block is not None and block.n_points > 0:
        yield block


class Appended(NamedTuple):
    """Blocks appended into one mesh; `owner[i]` is the block point `i` came
    from, or None when there was a single block (returned as it is)."""

    mesh: pv.DataSet
    owner: np.ndarray | None

    @property
    def layout(self) -> tuple[int, ...]:
        """Points per block: steps with the same layout can share one join map."""
        if self.owner is None:
            return (self.mesh.n_points,)
        return tuple(np.bincount(self.owner).tolist())


def append(blocks: pv.MultiBlock | Iterable[pv.DataSet | pv.MultiBlock]) -> Appended | None:
    """Append blocks into one dataset, keeping every array of every block.

    VTK's append drops any array that is not present on all inputs. Blocks
    that lack an array get it NaN-filled instead, so a part's data is never
    lost silently. Points keep their block order; nothing is fused here.
    """
    items = [blocks] if isinstance(blocks, pv.MultiBlock) else blocks
    parts = [leaf for item in items for leaf in leaves(item)]  # members may be multi-blocks themselves
    if not parts:
        return None
    if len(parts) == 1:
        return Appended(parts[0], None)
    parts = [part.copy(deep=False) for part in parts]
    for attribute in ("point_data", "cell_data"):
        _align(parts, attribute)
    appended = pv.merge(parts, merge_points=False)
    owner = np.repeat(np.arange(len(parts)), [part.n_points for part in parts])
    if len(owner) != appended.n_points:  # VTK reordered or dropped points: leave them be
        return Appended(appended, None)
    return Appended(appended, owner)


def combine(blocks: pv.MultiBlock | Iterable[pv.DataSet | pv.MultiBlock]) -> pv.DataSet | None:
    """`append` the blocks and join them at shared nodes, deciding from these
    blocks alone. A `Dataset` decides once for all its steps instead (see
    `Dataset` in `_dataset.py`); this is the rule for one step:

    Blocks that share a face (Exodus element blocks, CGNS zones, the parts of
    one PVD step) each carry their own copy of the nodes on it. Copies are
    fused into one point when all of these hold:

    * they belong to different blocks and lie within `MERGE_TOLERANCE` times
      the diagonal of the combined bounding box of each other;
    * no block has a second point in their group (points within that
      distance of the group's first point): two distinct but very close nodes
      of one block are never fused, nor is anything near them;
    * every point field agrees on them: equal integers, or floats within
      `VALUE_TOLERANCE` of the field's largest magnitude. NaN, which is also
      what a block lacking the field holds, agrees with anything; the fused
      point takes the first finite value, in block order.

    If any point field disagrees on any interface node, nothing is fused and
    the blocks are returned appended, exactly as stored, so neither value is
    averaged away or dropped. Points keep their order, minus the later copies
    of fused nodes; cells and cell data are unchanged. A single block is
    returned as it is.
    """
    appended = append(blocks)
    if appended is None or appended.owner is None:
        return None if appended is None else appended.mesh
    target = interface_map(appended)
    if target is None or not fields_agree(appended.mesh, target):
        return appended.mesh
    return fuse(appended.mesh, target)


def _align(parts: list[pv.DataSet], attribute: str) -> None:
    names = {name for part in parts for name in getattr(part, attribute).keys()}
    for name in names:
        holders = [part for part in parts if name in getattr(part, attribute)]
        if len(holders) == len(parts):
            continue
        shape = np.asarray(getattr(holders[0], attribute)[name]).shape[1:]
        for part in parts:
            data = getattr(part, attribute)
            if name in data:
                # NaN needs a float array, and VTK only appends arrays of one type.
                data[name] = np.asarray(data[name]).astype(float)
            else:
                length = part.n_points if attribute == "point_data" else part.n_cells
                data[name] = np.full((length, *shape), np.nan)


def fields_agree(mesh: pv.DataSet, target: np.ndarray) -> bool:
    """Whether every point field of `mesh` agrees on the points `target` fuses."""
    keep = target == np.arange(len(target))
    return all(_fused_values(np.asarray(mesh.point_data[name]), target, keep) is not None
               for name in mesh.point_data.keys())


def fuse(mesh: pv.DataSet, target: np.ndarray) -> pv.DataSet:
    """`mesh` with point `i` fused into point `target[i]`; the fields must agree."""
    keep = target == np.arange(len(target))
    fused = {name: _fused_values(np.asarray(mesh.point_data[name]), target, keep)
             for name in mesh.point_data.keys()}
    if any(values is None for values in fused.values()):
        raise ValueError("point fields disagree on the points to fuse")
    new_id = np.cumsum(keep) - 1
    remap = new_id[target]
    points = np.asarray(mesh.points)[keep]
    if isinstance(mesh, pv.PolyData):
        out = pv.PolyData()
        out.points = points
        for getter, setter in ((mesh.GetVerts, out.SetVerts), (mesh.GetLines, out.SetLines),
                               (mesh.GetPolys, out.SetPolys), (mesh.GetStrips, out.SetStrips)):
            cells = getter()
            if cells is not None and cells.GetNumberOfCells():
                setter(_remapped(cells, remap))
    else:
        out = pv.UnstructuredGrid()
        out.points = points
        types = mesh.GetCellTypes()
        faces, locations = mesh.GetPolyhedronFaces(), mesh.GetPolyhedronFaceLocations()
        if faces is not None and locations is not None:
            out.SetPolyhedralCells(types, _remapped(mesh.GetCells(), remap), locations, _remapped(faces, remap))
        else:
            out.SetCells(types, _remapped(mesh.GetCells(), remap))
    for name, values in fused.items():
        out.point_data[name] = values
    for name in mesh.cell_data.keys():
        out.cell_data[name] = np.asarray(mesh.cell_data[name])
    out.field_data.update(mesh.field_data)
    for name in ("point_data", "cell_data"):
        active = getattr(mesh, name).active_scalars_name
        if active is not None:
            getattr(out, name).active_scalars_name = active
    return out


def interface_map(appended: Appended) -> np.ndarray | None:
    """For every point, the point it fuses into (itself when it stays), or
    None when nothing fuses. Only geometry and block membership decide here."""
    mesh, owner = appended
    if owner is None:
        return None
    bounds = np.asarray(mesh.bounds, dtype=float)
    diagonal = float(np.linalg.norm(bounds[1::2] - bounds[0::2]))
    locator = vtkStaticPointLocator()
    locator.SetDataSet(mesh)
    # Point order: each group is anchored at its lowest point id, the same on every run.
    locator.SetTraversalOrder(vtkStaticPointLocator.POINT_ORDER)
    locator.BuildLocator()
    merge_map = [0] * mesh.n_points
    locator.MergePoints(MERGE_TOLERANCE * diagonal, merge_map)
    target = np.asarray(merge_map, dtype=np.int64)
    ids = np.arange(len(target))
    if not (target != ids).any():
        return None
    # A group is fused only if it holds at most one point of each block.
    members = np.bincount(target, minlength=len(target))
    grouped = np.flatnonzero(members[target] > 1)
    n_blocks = int(owner.max()) + 1
    pairs = np.unique(target[grouped] * n_blocks + owner[grouped])  # distinct (group, block)
    blocks_in_group = np.bincount(pairs // n_blocks, minlength=len(target))
    ambiguous = members != blocks_in_group
    target = np.where(ambiguous[target], ids, target)
    return target if (target != ids).any() else None


def _fused_values(values: np.ndarray, target: np.ndarray, keep: np.ndarray) -> np.ndarray | None:
    """`values` on the fused points, or None if two copies of a node disagree."""
    moved = ~keep
    kept_ids, copy_ids = target[moved], np.flatnonzero(moved)
    anchor, copy = values[kept_ids], values[copy_ids]
    if values.dtype.kind in "fc":
        finite = np.isfinite(values)
        scale = float(np.abs(values[finite]).max()) if finite.any() else 0.0
        with np.errstate(invalid="ignore"):
            differ = np.abs(anchor - copy) > VALUE_TOLERANCE * scale
        if np.any(differ & np.isfinite(anchor) & np.isfinite(copy)):
            return None
        out = values.copy()
        # A value the anchor lacks comes from its first copy, in block order, that has one.
        flat_out, flat = out.reshape(len(out), -1), values.reshape(len(values), -1)
        for column in range(flat.shape[1]):
            has = np.isfinite(flat[copy_ids, column])
            dest, first = np.unique(kept_ids[has], return_index=True)
            source = copy_ids[has][first]
            fill = ~np.isfinite(flat_out[dest, column])
            flat_out[dest[fill], column] = flat[source[fill], column]
        return out[keep]
    if values.dtype.kind in "iub":
        if np.any(anchor != copy):
            return None
        return values[keep]
    return None  # non-numeric point data: cannot tell whether copies agree


def _remapped(cells, remap: np.ndarray):
    """A copy of a vtkCellArray with every point id passed through `remap`."""
    copy = type(cells)()
    offsets = vtk_to_numpy(cells.GetOffsetsArray()).astype(np.int64)
    connectivity = remap[vtk_to_numpy(cells.GetConnectivityArray()).astype(np.int64)]
    copy.SetData(numpy_to_vtkIdTypeArray(offsets, deep=True), numpy_to_vtkIdTypeArray(connectivity, deep=True))
    return copy

