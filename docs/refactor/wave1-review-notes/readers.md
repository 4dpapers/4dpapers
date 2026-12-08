# Readers review — CHECKPOINT (in progress)

Scratch: /private/tmp/claude-501/s/983309169958/scratchpad/review-readers/ (S below). All items CONFIRMED by execution unless marked.

## High
H1. Hostile inputs still kill the interpreter (claim 6 false). `S/hostile.py`, results `S/hostile.out`, `S/hostile2.out`, fixtures under `S/hostile/`.
  - binary PLY whose face list count lies (`bin_list_lies_ply/`, `bin_list_huge_ply/`): SIGBUS inside mesh(). `_ply.py:43` counts a list as its length prefix only.
  - XDMF: unknown TopologyType (`topo_xdmf/`) SIGSEGV; HDF dims larger than dataset (`xdmf_h5/wrongshape.xdmf`) SIGSEGV; xi:include (`xdmf_escape/xinclude.xdmf`) SIGSEGV; Dimensions 4e11 (`hugedims_xdmf/`) SIGKILL; NumberOfElements 4e11 hang >60 s.
  - EnSight `number of steps: 2000000000` (`ensight/steps.case`) SIGSEGV.
  - legacy .vtk BINARY `POINTS 4000000000` hang >60 s; ASCII `POINTS 400000000000` returns a "mesh" with n_points=4e11.
  - out-of-range connectivity in .vtk/.vtu/.xdmf loads, then SIGBUS in extract_surface (only PLY is checked, static.py:26).
  - `.series`: deeply nested JSON -> RecursionError; 400-digit integer time -> OverflowError (not ReaderError). series.py:55, :44.
  - 1.4 kB .hdf5 declaring 1e8 points -> 7.8 GB peak RSS.
H2. PVD / .series members other than .vtu/.vtp/.vtk/.stl/.obj/.ply fail (`.pvtu`, `.vts`, `.vti`, `.vtr`, `.vtm`): "not a single-file mesh format" at mesh(); old loader (pv.PVDReader / pv.read) read them. Regression. `S/pvd_series.py`, fixtures `S/pvd/member_*.pvd`. static.py:43-54, series.py:36.
H3. Bounded cache not used by the only production caller: scripts/data_loader.py:23 passes cache_size=None; 60-step series = +1.8 GB (`S/memtest.py facade`) vs +138 MB with the default.

## Medium
M1. Decomposed OpenFOAM point data differs from serial at processor seams: up to 37.5 % of field range (2x2x2, 1 vs 7 cells), 16-22 % on a 4x4x4 staircase split, 29-31 of 125 points. Cell data and geometry equal; cell ORDER differs from serial (processor concatenation). `S/of_equiv.py`, cases `S/cases/cube222_1v7`, `cube444_stair`.
M2. Decomposed case with a time dir or field missing on one processor: step returned with NO arrays / field silently dropped while fields() still lists it (`S/cases/a_uneven_times`, `g_field_on_one_proc`). Time list comes from processor0 only (`a2_uneven_times_p0`).
M3. processor*/ always wins over reconstructed data: reconstructed 0,0.1,0.2 + processors holding only 0.2 -> 1 step; processors holding only constant/ -> 1 step, no fields; empty leftover processor0/ -> ReaderError (`S/cases/c_both_layouts`, `c3_processors_mesh_only`, `c2_leftover_empty_processor`).
M4. Collated processorsN/ next to the usual top-level constant/polyMesh + 0/ is read silently as a 1-step reconstructed case; the "collated not supported" hint only fires without constant/ (`S/cases/f_collated`). openfoam.py:44.
M5. Mutation leaks: reconstructed OpenFOAM shares points across steps (in-place edit of step 0 points moves every step, survives eviction); cache_size=0 re-read returns mutated points for exo/cgns/xdmf/foam. `S/alias.py`.
M6. Multi-block Exodus: interface nodes duplicated (16 pts for 12 nodes), interface face in extracted surface (12 faces, 10 expected). Same combine() path for CGNS zones / PVD parts. Pre-existing. `S/exo2.py`, `S/fixtures/two_block.exo`.
M7. XDMF confinement only checks Format="HDF": Format="Binary" DataItem with absolute or ../ path loads (`S/hostile/xdmf_escape/binary_*.xdmf`). EnSight .case and HDF5 external links not confined (latter two: not yet checked by execution).

## Low
L1. Directory reader picks up dotfiles (AppleDouble `._a_0.vtu`) -> bogus unreadable step 0; old glob skipped them. `S/pvd/dir_hidden`.
L2. natural_key orders decimals wrongly (t1.5 before t1.25). `S/pvd/dir_neg`.
L3. Truncated legacy .vtk loads silently as 99 points / 0 cells (`S/hostile/trunc_vtk`).
L4. Legal one-line ASCII PLY rejected (`one_line_ply`).
L5. PVD: absolute path inside its own directory rejected (old loaded); default xmlns -> "lists no datasets"; `group` attribute never read.
L6. One zero-point frame makes fields() and field_range() (all steps) raise for the whole series.

## Not broken (tried)
- Decomposed geometry: point/cell counts, volume, surface face count, area equal serial for hex (2 and 3 processors, interleaved) and for a polyhedral cell on the seam; no interface faces in the surface.
- Cell values equal serial when matched by cell centre.
- .foam / .openfoam / upper-case stub; case through a directory symlink; processor0+processor2 gap; 11 processors order; usual decomposePar layout with top-level constant/ + 0/.
- No fd growth; RSS flat over 3 passes (series, serial and decomposed OpenFOAM).
- fields() union for OpenFOAM right after open is correct in both layouts.
- cgnscheck accepts both CGNS fixtures (warnings only); ncdump reads the Exodus fixture as netCDF-4.
- Python 3.11: all reviewed files compile under 3.11.15; no post-3.11 stdlib use found.

## Not yet checked
- field_range edge cases (claim 7).
- "writes nothing to disk" beyond the author's own test.
- Running the tests under Python 3.11 (no 3.11 env with vtk/pyvista).
- Multi-region OpenFOAM, lagrangian, binary-format polyMesh, real collated data.
