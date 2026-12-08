"""Write the CGNS and Exodus II fixtures by hand, with h5py.

Neither format has a writer in this environment (no vtkCGNSWriter in the VTK
wheel, vtkExodusIIWriter crashes, meshio needs netCDF4), so the files are laid
out directly from the format specifications: CGNS/SIDS-to-HDF5 and Exodus II
on netCDF-4. Each holds one unit hexahedron.

    hex_static.cgns     one FlowSolution: Pressure = 100
    hex_transient.cgns  times 0, 0.5, 1: Pressure = 100, 101, 102
    hex_transient.exo   times 0, 0.5, 1: nodal temperature = 300, 310, 320;
                        element stress = 0, 5, 10

They exercise VTK's readers on real containers, but were not produced by the
reference CGNS or SEACAS libraries.
"""
from __future__ import annotations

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


def write_cgns(path: str, times: list[float] | None) -> None:
    with h5py.File(path, "w", libver=("earliest", "v108")) as f:
        f.attrs.create("label", np.bytes_("Root Node of HDF5 File"), dtype="S33")
        f.attrs.create("name", np.bytes_("HDF5 MotherNode"), dtype="S33")
        f.attrs.create("type", np.bytes_("MT"), dtype="S3")
        f.create_dataset(" format", data=_ascii("IEEE_LITTLE_32\0"))
        f.create_dataset(" hdf5version", data=_ascii("HDF5 Version 1.8.20".ljust(32) + "\0"))
        _cgns_node(f, "CGNSLibraryVersion", "CGNSLibraryVersion_t", "R4", np.array([3.3], dtype=np.float32))
        base = _cgns_node(f, "Base", "CGNSBase_t", "I4", np.array([3, 3], dtype=np.int32))
        # Zone size is (vertices, cells, boundary vertices), stored column-major.
        zone = _cgns_node(base, "Zone", "Zone_t", "I4", np.array([[8], [1], [0]], dtype=np.int32))
        _cgns_node(zone, "ZoneType", "ZoneType_t", "C1", _ascii("Unstructured"))
        coords = _cgns_node(zone, "GridCoordinates", "GridCoordinates_t")
        for axis, name in enumerate(("CoordinateX", "CoordinateY", "CoordinateZ")):
            _cgns_node(coords, name, "DataArray_t", "R8", POINTS[:, axis].copy())
        elements = _cgns_node(zone, "Elements", "Elements_t", "I4", np.array([CGNS_HEXA_8, 0], dtype=np.int32))
        _cgns_node(elements, "ElementRange", "IndexRange_t", "I4", np.array([1, 1], dtype=np.int32))
        _cgns_node(elements, "ElementConnectivity", "DataArray_t", "I4", np.arange(1, 9, dtype=np.int32))
        solutions = ["FlowSolution"] if times is None else [f"FlowSolution{i}" for i in range(len(times))]
        for i, name in enumerate(solutions):
            solution = _cgns_node(zone, name, "FlowSolution_t")
            _cgns_node(solution, "GridLocation", "GridLocation_t", "C1", _ascii("Vertex"))
            _cgns_node(solution, "Pressure", "DataArray_t", "R8", np.full(8, 100.0 + i))
        if times is not None:
            steps = _cgns_node(base, "TimeIterValues", "BaseIterativeData_t", "I4", np.array([len(times)], dtype=np.int32))
            _cgns_node(steps, "TimeValues", "DataArray_t", "R8", np.asarray(times))
            per_zone = _cgns_node(zone, "ZoneIterativeData", "ZoneIterativeData_t")
            pointers = np.array([list(name.ljust(32).encode("ascii")) for name in solutions], dtype=np.int8)
            _cgns_node(per_zone, "FlowSolutionPointers", "DataArray_t", "C1", pointers)


def _names(names: list[str], width: int = 33) -> np.ndarray:
    out = np.zeros((len(names), width), dtype="S1")
    for i, name in enumerate(names):
        out[i, : len(name)] = list(name)
    return out


def write_exodus(path: str, times: list[float]) -> None:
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
            ("num_dim", 3), ("num_nodes", 8), ("num_elem", 1), ("num_el_blk", 1),
            ("num_el_in_blk1", 1), ("num_nod_per_el1", 8), ("num_nod_var", 1), ("num_elem_var", 1),
        ]:  # fmt: skip
            dim(name, size)

        f.attrs["api_version"] = np.float32(8.03)
        f.attrs["version"] = np.float32(8.03)
        f.attrs["floating_point_word_size"] = np.int32(8)
        f.attrs["file_size"] = np.int32(1)
        f.attrs["maximum_name_length"] = np.int32(32)
        f.attrs["int64_status"] = np.int32(0)
        f.attrs["title"] = np.bytes_("hand-built hexahedron")

        var("time_whole", np.asarray(times), ["time_step"])
        var("eb_status", np.array([1], dtype=np.int32), ["num_el_blk"])
        var("eb_prop1", np.array([1], dtype=np.int32), ["num_el_blk"], {"name": np.bytes_("ID")})
        var("eb_names", _names(["block_1"]), ["num_el_blk", "len_name"])
        var("coor_names", _names(["x", "y", "z"]), ["num_dim", "len_name"])
        for axis, name in enumerate(("coordx", "coordy", "coordz")):
            var(name, POINTS[:, axis].copy(), ["num_nodes"])
        var(
            "connect1",
            np.arange(1, 9, dtype=np.int32).reshape(1, 8),
            ["num_el_in_blk1", "num_nod_per_el1"],
            {"elem_type": np.bytes_("HEX8")},
        )
        var("name_nod_var", _names(["temperature"]), ["num_nod_var", "len_name"])
        var("vals_nod_var1", [np.full(8, 300.0 + 10 * i) for i in range(n)], ["time_step", "num_nodes"])
        var("name_elem_var", _names(["stress"]), ["num_elem_var", "len_name"])
        var("vals_elem_var1eb1", [[5.0 * i] for i in range(n)], ["time_step", "num_el_in_blk1"])
        var("elem_var_tab", np.array([[1]], dtype=np.int32), ["num_el_blk", "num_elem_var"])


def main() -> None:
    write_cgns("hex_static.cgns", None)
    write_cgns("hex_transient.cgns", TIMES)
    write_exodus("hex_transient.exo", TIMES)


if __name__ == "__main__":
    main()
