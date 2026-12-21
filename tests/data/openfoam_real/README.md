# Real OpenFOAM output

A small case written for this test suite (`case/`, not derived from an
OpenFOAM tutorial): `scalarTransportFoam` on a 4x4x4 box, a vector field `U`
and a scalar `T`, fixed-value walls. It was solved by OpenFOAM v2412 on four
processors (`decomposePar` with `simple (2 2 1)`):

- `decomposed/`: the case as the parallel run left it, processor directories only.
- `reconstructed/`: the same results after `reconstructPar`.
- `ensight/`: the reconstructed results written by `foamToEnsight`.

Regenerate with `make_case.sh` (needs Docker; uses `opencfd/openfoam-default:2412`).
