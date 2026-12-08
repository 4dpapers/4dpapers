"""XDMF (with its HDF5 companions), static or temporal."""
from __future__ import annotations

import math
import re
from pathlib import Path
from xml.etree import ElementTree

import h5py
import pyvista as pv
from vtkmodules.vtkIOXdmf2 import vtkXdmfReader

from ._blocks import combine
from ._dataset import ReaderError
from ._paths import confined
from ._registry import Format, register
from .pipeline import PipelineDataset


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# The topology types vtkXdmfReader (XDMF 2) knows, case-insensitively, with the
# nodes one element takes where the type fixes it. Any other name, or none, is
# a segmentation fault in the reader.
_TOPOLOGY_NODES: dict[str, int | None] = {
    "polyvertex": None, "polyline": None, "polygon": None, "mixed": None,
    "triangle": 3, "quadrilateral": 4, "tetrahedron": 4, "pyramid": 5, "wedge": 6, "hexahedron": 8,
    "edge_3": 3, "triangle_6": 6, "quadrilateral_8": 8, "quad_8": 8, "quadrilateral_9": 9, "quad_9": 9,
    "tetrahedron_10": 10, "pyramid_13": 13, "wedge_15": 15, "wedge_18": 18,
    "hexahedron_20": 20, "hexahedron_24": 24, "hexahedron_27": 27,
}  # fmt: skip
_STRUCTURED = frozenset({"2dsmesh", "2drectmesh", "2dcorectmesh", "3dsmesh", "3drectmesh", "3dcorectmesh"})
_SLICE = 1 << 20
# vtkXdmfWriter writes an array of a type it cannot serialise as an empty item of
# `NumberType="Compound"`. The reader allocates it and never fills it, so its
# values are uninitialised memory (zeros on one machine, garbage on another):
# such an attribute is accepted and then dropped. Any other item that lists
# fewer values than its Dimensions is refused.
_EMPTY_COMPOUND_LIMIT = 1 << 26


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


def _whole_numbers(text: str | None, what: str, path: Path) -> int | None:
    """The product of the whole numbers in an attribute, or None if it is absent or blank."""
    if text is None or not text.split():
        return None
    try:
        sizes = [int(word) for word in text.split()]
    except ValueError:
        sizes = [-1]
    if any(size < 0 for size in sizes):
        raise ReaderError(f"{path}: {what} {text!r} must be whole numbers")
    return math.prod(sizes)


def _points_at_nothing(root: ElementTree.Element, pointer: str) -> bool:
    """True when `pointer` is a form this module can evaluate and no element of the document matches it.

    A pointer in a syntax ElementTree cannot evaluate (meshio's
    `*[self::Topology or self::Geometry]`, say) is left to the reader: there is
    no XPath engine here to tell whether it finds anything.
    """
    pointer = pointer.strip()
    if match := re.fullmatch(r"element\(\s*/1((?:/\d+)*)\s*\)", pointer):  # a child sequence: /1/2/1
        node = root
        for step in filter(None, match.group(1).split("/")):
            children = list(node)
            if not 1 <= int(step) <= len(children):
                return True
            node = children[int(step) - 1]
        return False
    if match := re.fullmatch(r"xpointer\(\s*(/.+?)\s*\)", pointer, re.S):
        expression = match.group(1)
        # ElementTree evaluates paths below an element, so an absolute path starts under the root.
        if expression.startswith("//"):
            expression = "." + expression
        else:
            head, _, expression = expression[1:].partition("/")
            if head != _local(root.tag):
                return True
            if not expression:
                return False
        try:
            return root.find(expression) is None
        except (SyntaxError, KeyError, ValueError):
            return False
    return False


def _check_includes(root: ElementTree.Element, path: Path) -> None:
    """Refuse an XInclude of another file, and one that points at nothing.

    The reader follows `href` wherever it points, which would bypass every
    check here, and dereferences whatever an `xpointer` finds, so one that
    finds nothing crashes it. Pointing at an element of the same document is
    how meshio and FEniCS share a mesh between time steps.
    """
    for element in root.iter():
        if _local(element.tag) != "include":
            continue
        if "href" in element.attrib:
            raise ReaderError(
                f"{path}: XInclude of another file ({element.get('href')!r}) is not supported; "
                "put the data in the XDMF file or in HDF5"
            )
        pointer = element.get("xpointer")
        if pointer is None:
            raise ReaderError(f"{path}: XInclude with neither href nor xpointer includes nothing")
        if _points_at_nothing(root, pointer):
            raise ReaderError(f"{path}: XInclude {pointer!r} points at nothing in this file")


def _check_topologies(root: ElementTree.Element, path: Path) -> None:
    """Refuse a topology type the reader does not know, or a count of elements its connectivity cannot hold."""
    for topology in root.iter("Topology"):
        if topology.get("Reference") is not None:
            continue  # takes everything from another element
        given = topology.get("TopologyType") or topology.get("Type")
        kind = (given or "").lower()
        if kind not in _TOPOLOGY_NODES and kind not in _STRUCTURED:
            raise ReaderError(
                f"{path}: TopologyType {given!r} is not one the XDMF reader knows"
                if given
                else f"{path}: a Topology has no TopologyType"
            )
        connectivity = topology.find("DataItem")
        if kind in _STRUCTURED or connectivity is None:
            continue
        elements = _whole_numbers(topology.get("NumberOfElements"), "NumberOfElements", path)
        capacity = _whole_numbers(connectivity.get("Dimensions"), "Dimensions", path)
        if elements is None or capacity is None:
            continue
        nodes = _TOPOLOGY_NODES[kind] or _whole_numbers(topology.get("NodesPerElement"), "NodesPerElement", path) or 1
        if elements * nodes > capacity:
            raise ReaderError(
                f"{path}: NumberOfElements {elements} of a {given} topology needs {elements * nodes} "
                f"connectivity values, its DataItem has {capacity}"
            )


def _values_in(text: str, enough: int) -> int:
    """How many whitespace-separated values `text` holds, counted in slices, stopping once `enough` are found."""
    count, open_value = 0, False
    for start in range(0, len(text), _SLICE):
        piece = text[start : start + _SLICE]
        words = len(piece.split())
        if words:
            count += words - (open_value and not piece[0].isspace())  # a value cut by the slice is one value
        open_value = not piece[-1].isspace()
        if count >= enough:
            break
    return count


def _check_data_items(root: ElementTree.Element, path: Path) -> None:
    """Hold every DataItem to the data behind it.

    The reader allocates what `Dimensions` says and then fills it from the
    text or the dataset: more than is there reads past the end of it (or is
    never done, for sizes in the billions), and for an HDF5 dataset a size
    that differs either way is a segmentation fault.
    """
    wanted: dict[Path, list[tuple[str, int | None]]] = {}
    for item in root.iter("DataItem"):
        if item.get("Reference") is not None:
            continue
        count = _whole_numbers(item.get("Dimensions"), "Dimensions", path)
        form = item.get("Format", "XML").upper()
        if form == "HDF" and item.text and ":" in item.text:
            companion, _, dataset = item.text.strip().partition(":")
            target = confined(path.parent, companion, index=path)
            if not target.is_file():
                raise ReaderError(f"{path}: HDF5 companion {companion!r} not found")
            wanted.setdefault(target, []).append((dataset.strip(), count))
        elif form == "XML" and count and item.get("ItemType", "Uniform").lower() == "uniform" and item.find("DataItem") is None:
            found = _values_in(item.text or "", count)
            if found < count and not (
                found == 0 and item.get("NumberType", "").lower() == "compound" and count <= _EMPTY_COMPOUND_LIMIT
            ):
                raise ReaderError(
                    f"{path}: DataItem Dimensions {item.get('Dimensions')!r} call for {count} values, its text holds {found}"
                )
    for target, datasets in wanted.items():
        _check_datasets(target, datasets, path)


def _check_datasets(target: Path, datasets: list[tuple[str, int | None]], path: Path) -> None:
    try:
        handle = h5py.File(target, "r")
    except OSError as exc:
        raise ReaderError(f"{path}: HDF5 companion {target.name!r} cannot be opened: {exc}") from exc
    with handle:
        for name, count in datasets:
            try:
                node = handle[name]
            except (KeyError, ValueError):
                raise ReaderError(f"{path}: {target.name} has no dataset {name!r}") from None
            if not isinstance(node, h5py.Dataset):
                raise ReaderError(f"{path}: {target.name}:{name} is not a dataset")
            held = node.size or 0
            if count is not None and count != held:
                raise ReaderError(
                    f"{path}: DataItem Dimensions call for {count} values, but {target.name}:{name} holds {held}"
                )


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
    _check_includes(root, path)
    _check_topologies(root, path)
    _check_data_items(root, path)
    temporal = [i for i, g in enumerate(grids) if g.get("CollectionType", "").lower() == "temporal"]
    return temporal, len(grids)


def _empty_attributes(path: Path) -> set[str]:
    """Attributes whose data the file leaves empty (see `_EMPTY_COMPOUND_LIMIT`)."""
    empty = set()
    for attribute in ElementTree.parse(path).getroot().iter("Attribute"):
        item = attribute.find("DataItem")
        if item is not None and item.get("Format", "XML").upper() == "XML" and not (item.text or "").strip():
            empty.add(attribute.get("Name", ""))
    return empty


def _without(output, names: set[str]):
    if isinstance(output, pv.MultiBlock):
        for block in output:
            _without(block, names)
    elif output is not None:
        for data in (output.point_data, output.cell_data):
            for name in names & set(data.keys()):
                del data[name]
    return output


def open_xdmf(path: Path, cache_size: int | None) -> PipelineDataset:
    temporal, n_grids = _temporal_grids(path)
    empty = _empty_attributes(path)

    def select(output: pv.DataObject) -> pv.DataSet | pv.MultiBlock | None:
        output = _without(output, empty)
        # Writers such as meshio park the shared mesh in a sibling grid of the
        # temporal collection; appending it would duplicate every point.
        if isinstance(output, pv.MultiBlock) and temporal and output.n_blocks == n_grids:
            return combine(pv.MultiBlock([output[i] for i in temporal]))
        return output

    reader = vtkXdmfReader()
    reader.SetFileName(str(path))
    return PipelineDataset(path, reader, cache_size, select=select)


register(Format(name="xdmf", suffixes=(".xdmf", ".xmf"), open=open_xdmf))
