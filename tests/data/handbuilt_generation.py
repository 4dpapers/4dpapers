"""Write the CGNS and Exodus II fixtures by hand, with h5py.

Neither format has a writer in this environment (no vtkCGNSWriter in the VTK
wheel, vtkExodusIIWriter crashes, meshio needs netCDF4), so the files are laid
out directly from the format specifications: CGNS/SIDS-to-HDF5 and Exodus II
on netCDF-4. Each holds one unit hexahedron.

    hex_static.cgns     one FlowSolution: Pressure = 100
    hex_transient.cgns  times 0, 0.5, 1: Pressure = 100, 101, 102
    hex_transient.exo   times 0, 0.5, 1: nodal temperature = 300, 310, 320;
                        element stress = 0, 5, 10

The same writers also lay out multi-block files at test time (two hexahedra
sharing a face, as two Exodus element blocks or two CGNS zones): see
`write_exodus(..., blocks=...)` and `write_cgns(..., zones=...)`.

They exercise VTK's readers on real containers, but were not produced by the
reference CGNS or SEACAS libraries.
"""
from __future__ import annotations

from typing import NamedTuple

import h5py
import numpy as np

POINTS = np.array(
    [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]],
    dtype=float,
)
TIMES = [0.0, 0.5, 1.0]
CGNS_HEXA_8 = 17


def _ascii(value: str) -> np.ndarray:
    return np.frombuffer(value.encode("ascii"), dtype=np.int8)


def _cgns_node(parent: h5py.Group, name: str, label: str, kind: str = "MT", data=None) -> h5py.Group:
    group = parent.create_group(name)
    group.attrs.create("label", np.bytes_(label), dtype="S33")
    group.attrs.create("name", np.bytes_(name), dtype="S33")
    group.attrs.create("type", np.bytes_(kind), dtype="S3")
    group.attrs.create("flags", np.array([1], dtype=np.int32))
    if data is not None:
        group.create_dataset(" data", data=data)
    return group


class Zone(NamedTuple):
    """One unstructured CGNS zone of hexahedra. `connectivity` is 1-based, one
    row per cell; `pressure` holds one vertex array per solution."""

    name: str
    points: np.ndarray
    connectivity: np.ndarray
    pressure: list[np.ndarray]


def write_cgns(path: str, times: list[float] | None, zones: list[Zone] | None = None) -> None:
    if zones is None:
        count = 1 if times is None else len(times)
        zones = [Zone("Zone", POINTS, np.arange(1, 9).reshape(1, 8), [np.full(8, 100.0 + i) for i in range(count)])]
    with h5py.File(path, "w", libver=("earliest", "v108")) as f:
        f.attrs.create("label", np.bytes_("Root Node of HDF5 File"), dtype="S33")
        f.attrs.create("name", np.bytes_("HDF5 MotherNode"), dtype="S33")
        f.attrs.create("type", np.bytes_("MT"), dtype="S3")
        f.create_dataset(" format", data=_ascii("IEEE_LITTLE_32\0"))
        f.create_dataset(" hdf5version", data=_ascii("HDF5 Version 1.8.20".ljust(32) + "\0"))
        _cgns_node(f, "CGNSLibraryVersion", "CGNSLibraryVersion_t", "R4", np.array([3.3], dtype=np.float32))
        base = _cgns_node(f, "Base", "CGNSBase_t", "I4", np.array([3, 3], dtype=np.int32))
        for spec in zones:
            points, cells = np.asarray(spec.points, dtype=float), np.asarray(spec.connectivity)
            # Zone size is (vertices, cells, boundary vertices), stored column-major.
            size = np.array([[len(points)], [len(cells)], [0]], dtype=np.int32)
            zone = _cgns_node(base, spec.name, "Zone_t", "I4", size)
            _cgns_node(zone, "ZoneType", "ZoneType_t", "C1", _ascii("Unstructured"))
            coords = _cgns_node(zone, "GridCoordinates", "GridCoordinates_t")
            for axis, name in enumerate(("CoordinateX", "CoordinateY", "CoordinateZ")):
                _cgns_node(coords, name, "DataArray_t", "R8", points[:, axis].copy())
            elements = _cgns_node(zone, "Elements", "Elements_t", "I4", np.array([CGNS_HEXA_8, 0], dtype=np.int32))
            _cgns_node(elements, "ElementRange", "IndexRange_t", "I4", np.array([1, len(cells)], dtype=np.int32))
            _cgns_node(elements, "ElementConnectivity", "DataArray_t", "I4", cells.astype(np.int32).ravel())
            solutions = ["FlowSolution"] if times is None else [f"FlowSolution{i}" for i in range(len(times))]
            for i, name in enumerate(solutions):
                solution = _cgns_node(zone, name, "FlowSolution_t")
                _cgns_node(solution, "GridLocation", "GridLocation_t", "C1", _ascii("Vertex"))
                _cgns_node(solution, "Pressure", "DataArray_t", "R8", np.asarray(spec.pressure[i], dtype=float))
            if times is not None:
                per_zone = _cgns_node(zone, "ZoneIterativeData", "ZoneIterativeData_t")
                pointers = np.array([list(name.ljust(32).encode("ascii")) for name in solutions], dtype=np.int8)
                _cgns_node(per_zone, "FlowSolutionPointers", "DataArray_t", "C1", pointers)
        if times is not None:
            steps = _cgns_node(base, "TimeIterValues", "BaseIterativeData_t", "I4", np.array([len(times)], dtype=np.int32))
            _cgns_node(steps, "TimeValues", "DataArray_t", "R8", np.asarray(times))


def _names(names: list[str], width: int = 33) -> np.ndarray:
    out = np.zeros((len(names), width), dtype="S1")
    for i, name in enumerate(names):
        out[i, : len(name)] = list(name)
    return out


def write_exodus(
    path: str,
    times: list[float],
    *,
    points: np.ndarray = POINTS,
    blocks: list[np.ndarray] | None = None,
) -> None:
    """Nodal `temperature` = 300 + 10 * step on every node; element `stress` =
    5 * step + 100 * block. `blocks` holds one 1-based connectivity array of
    hexahedra per element block (default: one block, one hexahedron)."""
    blocks = [np.arange(1, 9).reshape(1, 8)] if blocks is None else [np.asarray(b) for b in blocks]
    with h5py.File(path, "w") as f:
        dims: dict[str, h5py.Dataset] = {}

        def dim(name: str, size: int, unlimited: bool = False) -> None:
            scale = f.create_dataset(
                name,
                shape=(size,),
                dtype=">f4",
                maxshape=(None,) if unlimited else (size,),
                chunks=(size,) if unlimited else None,
            )
            # The marker netCDF-4 uses for a dimension that has no coordinate variable.
            scale.make_scale(f"This is a netCDF dimension but not a netCDF variable.{size:10d}")
            scale.attrs["_Netcdf4Dimid"] = np.int32(len(dims))
            dims[name] = scale

        def var(name: str, data, dim_names: list[str], attrs: dict | None = None) -> None:
            data = np.asarray(data)
            record = dim_names[0] == "time_step"
            dataset = f.create_dataset(
                name,
                data=data,
                maxshape=(None, *data.shape[1:]) if record else None,
                chunks=True if record else None,
            )
            for axis, dim_name in enumerate(dim_names):
                dataset.dims[axis].attach_scale(dims[dim_name])
            for key, value in (attrs or {}).items():
                dataset.attrs[key] = value

        n = len(times)
        for name, size in [("len_string", 33), ("len_line", 81), ("four", 4), ("len_name", 33)]:
            dim(name, size)
        dim("time_step", n, unlimited=True)
        for name, size in [
            ("num_dim", 3), ("num_nodes", len(points)), ("num_elem", sum(len(b) for b in blocks)),
            ("num_el_blk", len(blocks)), ("num_nod_var", 1), ("num_elem_var", 1),
        ]:  # fmt: skip
            dim(name, size)
        for k, block in enumerate(blocks, start=1):
            dim(f"num_el_in_blk{k}", len(block))
            dim(f"num_nod_per_el{k}", 8)

        f.attrs["api_version"] = np.float32(8.03)
        f.attrs["version"] = np.float32(8.03)
        f.attrs["floating_point_word_size"] = np.int32(8)
        f.attrs["file_size"] = np.int32(1)
        f.attrs["maximum_name_length"] = np.int32(32)
        f.attrs["int64_status"] = np.int32(0)
        f.attrs["title"] = np.bytes_("hand-built hexahedron")

        var("time_whole", np.asarray(times), ["time_step"])
        ids = np.arange(1, len(blocks) + 1, dtype=np.int32)
        var("eb_status", np.ones(len(blocks), dtype=np.int32), ["num_el_blk"])
        var("eb_prop1", ids, ["num_el_blk"], {"name": np.bytes_("ID")})
        var("eb_names", _names([f"block_{k}" for k in ids]), ["num_el_blk", "len_name"])
        var("coor_names", _names(["x", "y", "z"]), ["num_dim", "len_name"])
        for axis, name in enumerate(("coordx", "coordy", "coordz")):
            var(name, np.asarray(points, dtype=float)[:, axis].copy(), ["num_nodes"])
        for k, block in enumerate(blocks, start=1):
            var(
                f"connect{k}",
                block.astype(np.int32),
                [f"num_el_in_blk{k}", f"num_nod_per_el{k}"],
                {"elem_type": np.bytes_("HEX8")},
            )
        var("name_nod_var", _names(["temperature"]), ["num_nod_var", "len_name"])
        var("vals_nod_var1", [np.full(len(points), 300.0 + 10 * i) for i in range(n)], ["time_step", "num_nodes"])
        var("name_elem_var", _names(["stress"]), ["num_elem_var", "len_name"])
        for k, block in enumerate(blocks, start=1):
            stress = [np.full(len(block), 5.0 * i + 100.0 * (k - 1)) for i in range(n)]
            var(f"vals_elem_var1eb{k}", stress, ["time_step", f"num_el_in_blk{k}"])
        var("elem_var_tab", np.ones((len(blocks), 1), dtype=np.int32), ["num_el_blk", "num_elem_var"])


def main() -> None:
    write_cgns("hex_static.cgns", None)
    write_cgns("hex_transient.cgns", TIMES)
    write_exodus("hex_transient.exo", TIMES)


if __name__ == "__main__":
    main()
