"""XDMF (with its HDF5 companions), static or temporal."""
from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pyvista as pv
from vtkmodules.vtkIOXdmf2 import vtkXdmfReader

from ._blocks import combine
from ._dataset import ReaderError
from ._paths import confined
from ._registry import Format, register
from .pipeline import PipelineDataset


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _check_grid(grid: ElementTree.Element, path: Path) -> None:
    children = grid.findall("Grid")
    if grid.get("GridType", "Uniform").lower() in ("collection", "tree"):
        if not children:
            raise ReaderError(f"{path}: grid collection {grid.get('Name')!r} is empty")
        for child in children:
            _check_grid(child, path)
        return
    tags = {_local(child.tag) for child in grid}
    # An XInclude pulls geometry and topology in from another grid.
    if "include" not in tags and not {"Geometry", "Topology"} <= tags:
        raise ReaderError(f"{path}: grid {grid.get('Name')!r} lacks Geometry or Topology")


def _temporal_grids(path: Path) -> tuple[list[int], int]:
    """Validate the file; return the temporal top-level grid indices and the grid count.

    vtkXdmfReader dereferences what it expects to find, so a document without
    a complete grid, or pointing at an absent HDF5 file, crashes the process
    or yields an empty mesh. Everything it relies on is checked here first.
    """
    try:
        root = ElementTree.parse(path).getroot()
    except (ElementTree.ParseError, OSError) as exc:
        raise ReaderError(f"{path}: not a valid XDMF file: {exc}") from exc
    domain = root.find("Domain") if root.tag == "Xdmf" else None
    grids = domain.findall("Grid") if domain is not None else []
    if not grids:
        raise ReaderError(f"{path}: XDMF file has no Xdmf/Domain/Grid")
    for grid in grids:
        _check_grid(grid, path)
    for item in root.iter("DataItem"):
        if item.get("Format", "").upper() == "HDF" and item.text and ":" in item.text:
            companion = item.text.strip().split(":", 1)[0]
            if not confined(path.parent, companion, index=path).is_file():
                raise ReaderError(f"{path}: HDF5 companion {companion!r} not found")
    temporal = [i for i, g in enumerate(grids) if g.get("CollectionType", "").lower() == "temporal"]
    return temporal, len(grids)


def open_xdmf(path: Path, cache_size: int | None) -> PipelineDataset:
    temporal, n_grids = _temporal_grids(path)

    def select(output: pv.DataObject) -> pv.DataSet | pv.MultiBlock | None:
        # Writers such as meshio park the shared mesh in a sibling grid of the
        # temporal collection; appending it would duplicate every point.
        if isinstance(output, pv.MultiBlock) and temporal and output.n_blocks == n_grids:
            return combine(pv.MultiBlock([output[i] for i in temporal]))
        return output

    reader = vtkXdmfReader()
    reader.SetFileName(str(path))
    return PipelineDataset(path, reader, cache_size, select=select)


register(Format(name="xdmf", suffixes=(".xdmf", ".xmf"), open=open_xdmf))
