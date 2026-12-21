#!/bin/bash
# Regenerate the fixture: a small scalarTransportFoam run, written for this test
# suite, solved on 4 processors and also reconstructed. Needs Docker.
#   tests/data/openfoam_real/make_case.sh
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
image="${OPENFOAM_IMAGE:-opencfd/openfoam-default:2412}"
rm -rf "$here/decomposed" "$here/reconstructed" "$here/ensight"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R "$here/case" "$work/case"
docker run --rm --user "$(id -u):$(id -g)" -v "$work/case:/case" -w /case --entrypoint bash "$image" -lc '
  source /usr/lib/openfoam/openfoam2412/etc/bashrc
  set -e
  blockMesh > log.blockMesh
  decomposePar > log.decomposePar
  mpirun --oversubscribe -np 4 scalarTransportFoam -parallel > log.solver
  reconstructPar > log.reconstructPar
  foamToEnsight > log.foamToEnsight
'
# decomposed/: the case as a parallel run leaves it (no reconstructed times)
mkdir -p "$here/decomposed"
cp -R "$work/case/system" "$work/case/constant" "$work/case/0" "$work/case"/processor* "$here/decomposed/"
touch "$here/decomposed/case.foam"
# reconstructed/: the same results reconstructed, no processor directories
mkdir -p "$here/reconstructed"
cp -R "$work/case/system" "$work/case/constant" "$here/reconstructed/"
for t in "$work/case"/[0-9]*; do cp -R "$t" "$here/reconstructed/"; done
touch "$here/reconstructed/case.foam"
# ensight/: the reconstructed results written by OpenFOAM's foamToEnsight
cp -R "$work/case/EnSight" "$here/ensight"
echo "OpenFOAM: $(grep -m1 -o 'Version: *[^ ]*' "$work/case/log.solver" || echo "$image")"
