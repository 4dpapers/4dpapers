import meshio
import numpy as np

POINTS = np.array(
    [
        [0, 0, 0],
        [1, 0, 0],
        [1, 1, 0],
        [0, 1, 0],
        [0, 0, 1],
        [1, 0, 1],
        [1, 1, 1],
        [0, 1, 1],
    ],
    dtype=float,
)
CELLS = [("hexahedron", np.array([[0, 1, 2, 3, 4, 5, 6, 7]]))]
# "msh" is written as Gmsh explicitly: by extension alone meshio picks ANSYS
# msh, which drops every field.
DATA_FORMATS = {"vtu": None, "vtp": None, "vtk": None, "msh": "gmsh", "xdmf": None, "med": None}
# No STL: the mesh is a single hexahedron, and STL only stores triangles.
GEOMETRY_FORMATS = ["obj", "ply"]


def build_mesh() -> meshio.Mesh:
    """Build a small hexahedral test mesh."""
    rng = np.random.default_rng(0)
    return meshio.Mesh(
        POINTS,
        CELLS,
        point_data={
            "random_scalar": rng.random(8),
            "velocity_vector": rng.random((8, 3)),
        },
        cell_data={"pressure": [rng.random(1)]},
    )


def main() -> None:
    """Generate fixture files for mesh-format tests."""
    mesh = build_mesh()

    print("--- Generating files with field data ---")
    for fmt, file_format in DATA_FORMATS.items():
        try:
            filename = f"test_data.{fmt}"
            mesh.write(filename, file_format=file_format)
            print(f"Created {filename}")
        except Exception as exc:
            print(f"Failed to create {fmt}: {exc}")

    print("\n--- Generating geometry-only files ---")
    for fmt in GEOMETRY_FORMATS:
        try:
            filename = f"test_geo.{fmt}"
            mesh.write(filename)
            print(f"Created {filename}")
        except Exception as exc:
            print(f"{fmt} note: {exc}")

    try:
        import h5py

        with h5py.File("test_data.hdf5", "w") as f:
            f.create_dataset("points", data=POINTS)
            f.create_dataset("temperature", data=np.linspace(300.0, 400.0, len(POINTS)))
            f.create_dataset("pressure", data=np.linspace(1.0, 2.0, len(POINTS)))
        print("Created test_data.hdf5")
    except ImportError:
        print("Skipping HDF5 (h5py not installed)")


if __name__ == "__main__":
    main()
