# Data formats

Give a shortcode the path to your data in `src`. 4Dpapers decides how to read
it from the file name.

| What you have | File names | Time steps |
|---|---|---|
| VTK files | `.vtk .vtu .vtp .vti .vtr .vts .vtm .pvtu .pvtp .pvti .pvtr .pvts` | one |
| A series of VTK files | `.series` (a small JSON index), `.pvd`, or a folder of mesh files | many |
| OpenFOAM | `.foam` or `.openfoam`, an empty marker file inside the case folder | many |
| XDMF | `.xdmf`, `.xmf` (with the HDF5 file beside it) | many |
| Exodus | `.exo .e .ex2` | many |
| CGNS, EnSight | `.cgns`, `.case` | many |
| Surfaces | `.stl .obj .ply .ply.gz` | one |
| Other meshes | `.msh` (Gmsh), `.med`, `.inp` (through meshio) | one |
| Point clouds | `.hdf5` with a dataset called `points` and one dataset per point value | one |
| Charts | Plotly `.json`, for `4d-graph` | |

To check that a file opens, and to see its fields, run:

```bash
fourdpapers inspect path/to/file
```

## How well each is tested

Files in this repository exercise the VTK files, series, PVD, folders, XDMF,
STL/OBJ/PLY, Gmsh, MED and HDF5. OpenFOAM was tried on real OpenFOAM v2412
output (decomposed on four processors, and reconstructed). EnSight files
written by `foamToEnsight` and CGNS files written by Gmsh were tried too.
Small hand-built OpenFOAM, CGNS and Exodus cases were also tried. No Exodus
file from a real Exodus writer has been tried yet. If you have one and it
fails, please report it.

## Things that may surprise you

**OpenFOAM, decomposed cases.** A case run on several processors is read where
it is, without `reconstructPar`. If the top level also holds reconstructed
results with at least as many times, those are read instead. The two give the
same figure, including the values on boundaries and seams between processors.
Cases written in the *collated* layout (`processorsN/` folders) are refused:
run `reconstructPar` first.

**Damaged or untrustworthy files.** 4Dpapers refuses files whose headers do
not match what is inside them, such as an XDMF file that declares one size
and holds another. You get an error instead of a crash. If the file comes
from someone you do not know, open it in a separate process anyway: a
structured XDMF grid can declare a huge size and use all your memory.

**Vector fields.** A field with three components (a velocity, say) is
measured by its length. The colour range and the colours show the magnitude.

**One colour scale per source.** The range of a field is taken over the steps
of the whole source, so two figures of the same data use the same colours.
With `stride` the range uses every nth step.

**Moving meshes.** If the points move from step to step, the live figure
moves too. If the number of points changes between steps, the live figure
keeps the shape of the step it opens on. Videos and PDF figures draw each
step's own shape.

**Heavy surfaces.** Surfaces above 150,000 triangles are simplified
unless you write `decimate="none"`.

**Long timelines.** A live figure carries at most 5 to 20 time steps,
depending on how big the mesh is. It always includes the first and last step
that have the figure's fields, and the step it opens on.
