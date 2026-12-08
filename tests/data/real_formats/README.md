# Real-format fixtures

Files written by the tools that produce these formats in practice, not by VTK.

- `box.cgns`: Gmsh 4.13.1, `gmsh box.geo -3 -format cgns -o box.cgns` (`box.geo`
  written for this suite). 144 tetrahedra; Gmsh also writes the box's edges
  (32 lines) and corners (8 vertices).

The EnSight fixture is `../openfoam_real/ensight/`, written by OpenFOAM's
`foamToEnsight` from the case in `../openfoam_real/`.

No Exodus fixture yet: one written by a real Exodus writer (SEACAS, MOOSE,
Cubit) is wanted (issue #35). meshio's Exodus output is not usable as one: it
stores nodal variables against a dimension of its own, and VTK's Exodus
reader reads them as zeros.
