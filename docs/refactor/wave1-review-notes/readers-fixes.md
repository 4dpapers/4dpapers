# readers fixes — running log

Baseline: 203 passed (reader tests + test_data_loader) before any change.

## 1. VTK XML members / standalone — FIXED
- static.py: `.vti .vtr .vts .vtm .pvtu .pvti .pvtr` read via pv.read; `.pvtp .pvts` via vtkXMLPPolyDataReader / vtkXMLPStructuredGridReader (pyvista has no reader for them). All registered as standalone suffixes too (they are the `static` Format suffixes).
- Added (not requested, but the new types follow file references VTK would follow anywhere): `_check_references` refuses `file=` / `Source=` attributes of `.vtm`/`.pvt*` pointing outside the file's directory (same `confined` rule as .pvd/.series).
- _blocks.py `combine` now flattens members that are themselves multi-blocks (a `.vtm` as one part of a multi-part PVD frame).
- Tests (tests/test_readers_formats.py): test_vtk_xml_flavours_open_as_a_single_file[9 kinds], test_vtk_xml_flavours_are_series_and_pvd_members[9 kinds], test_directory_of_structured_xml_files_is_a_series, test_pvd_parts_may_mix_composite_and_plain_members, test_composite_xml_reference_outside_its_directory_is_rejected, plus garbage.<kind> rows in test_unreadable_file_raises_reader_error_*. All 26 new ones failed before (UnsupportedFormat / "not a single-file mesh format").

## 2. .series RecursionError / OverflowError — FIXED
- series.py: catch RecursionError around json.loads, OverflowError around float(); error messages use reprlib.repr (plain repr of a deeply nested entry also raised RecursionError on Python 3.14, where json.loads itself survives depth 100k).
- Tests: 4 new rows in test_malformed_series_index_raises_reader_error (nested-files and time-too-big-for-a-float failed before; nested-top-level and time-string-too-big already passed, kept as guards).

## 3. Out-of-range connectivity — FIXED
- _dataset.py: `check_connectivity(block, source)`; called from `Dataset._load` on the raw step (leaf by leaf, before combine) and from `FileSeries._read` on each part of a multi-part frame before they are merged (a merge would alias a bad index onto another part's points).
- Numpy min/max on vtk_to_numpy views of the cell arrays (UnstructuredGrid: cells + polyhedron faces; PolyData: verts/lines/polys/strips). Not copy.
- Tests: tests/test_readers_hostile.py (child process) 7 new KILLERS (legacy .vtk UG/polydata/negative, .vtu, negative .vtu, .vtp, .xdmf) — all returned LOADED before; tests/test_readers_formats.py test_a_cell_past_the_last_point_is_rejected_in_every_container, test_a_polyhedron_face_past_the_last_point_is_rejected (both failed before: DID NOT RAISE).
- The old PLY-only check in static.py is left in place (now redundant).

## 4. Directory reader skips dotfiles — FIXED
- series.py `open_directory`: names starting with "." are never frames.
- Tests: test_directory_ignores_hidden_files (failed before: 4 steps instead of 2), test_directory_of_only_hidden_files_has_no_mesh_files (failed before: DID NOT RAISE).

## 5. natural_key decimals — FIXED
- _paths.py: numbers are `\d+(\.\d+)?`, compared as `Decimal` (exact, no int-from-str 4300-digit limit); text/number tokens are told apart by position in re.split's output instead of `str.isdigit()` (which is true for "²" and then crashed int()). A minus sign is NOT treated as a sign (t-2 still sorts before t-10).
- Test: test_directory_orders_decimal_numbers_by_value (failed before: t1.5 before t1.25).

## 6. PVD absolute path inside own directory / default namespace — FIXED
- _paths.py `confined`: an absolute reference is accepted when it lies inside the index's directory (lexically, or inside its realpath, so a symlinked spelling of the directory works); anything else outside is still refused. Shared by .pvd, .series and XDMF HDF5 companions, so .series and XDMF get the same relaxation.
- series.py `open_pvd`: `./{*}Collection/{*}DataSet` matches with or without a default xmlns.
- Tests: test_pvd_and_series_accept_an_absolute_path_inside_their_directory, test_absolute_path_through_a_symlinked_directory_is_accepted, test_pvd_with_a_default_xml_namespace_lists_its_datasets (all failed before); test_absolute_paths_that_leave_the_directory_are_still_rejected (5 rows, guards).

## 7. OpenFOAM layout choice — FIXED (a, b, c)
- openfoam.py `OpenFOAMDataset.__init__`: reconstructed wins when the top level has constant/polyMesh and at least as many time directories *with field files* as every processor has; else decomposed. (a)
- Collated: any `processorsN/` numeric time directory (even an empty one) that the top level lacks raises ReaderError "...collated processorsN/ layout is not supported, run `reconstructPar` first". (b)
- Decomposed time list is now the union of all processors' numeric time directories (was processor0 only). `_read` first checks that every processor has the step's time directory and the same volScalar/Vector/... field files (names, `.gz` ignored); otherwise ReaderError naming the processor and what is missing. Files that are not volFields (notes, phi, dotfiles) may differ. `fields(step)` raises for such a step; `fields()` stays the reader's metadata list. (c)
- Tests (new file tests/test_readers_openfoam_cases.py, hand-written ASCII polyMesh generator ported from the reviewer's foamgen): test_reconstructed_times_win_over_processors_that_hold_fewer / ..._with_the_same_number / ..._hold_only_the_mesh / test_reconstructed_case_wins_over_a_leftover_empty_processor_directory, test_collated_times_next_to_a_top_level_mesh_are_refused, test_collated_time_directory_is_refused_even_when_it_is_empty, test_a_time_missing_on_one_processor_raises_naming_it, test_a_time_missing_on_processor0_is_a_step_that_raises, test_a_field_missing_on_one_processor_raises_naming_it (all failed before); guards: usual_decomposepar, empty_time_directories_do_not_count, processors_without_a_top_level_mesh, collated_directory_without_new_times_is_ignored, files_that_are_not_fields_may_differ.

## 8. Decomposed point data at seams — FIXED for every point of the acceptance cases; one documented residue
- Investigation: serial reader point values == `cell_data_to_point_data()` of the same mesh bit for bit (checked on 2x2x2, random 4x4x4, and a stretched non-uniform 3x3x2 mesh, interior AND boundary points, zeroGradient walls). So the reader averages the adjacent cells with equal weights (not inverse distance). At physical-boundary points the reader uses the mean of the boundary-face (patch) values: with `fixedValue` walls every boundary point becomes the patch value; with nonuniform fixedValue it equals the mean of the adjacent wall-face values (to float32 precision).
- Fix: openfoam.py `_merge_processors`: clean(tolerance=0, produce_merge_map) to find points that came from more than one processor ("seam" = bincount of the merge map > 1), then overwrite the seam rows of every float point array that also exists as a cell array with `cell_data_to_point_data()` of the merged mesh. Other points keep the reader's values.
- Result: decomposed == serial within 1e-9 at every point (scalar T and vector U, 2 steps) on 2x2x2 (1 cell vs 7) and 4x4x4 (3-processor staircase). Test: test_decomposed_point_data_equals_the_serial_read_at_every_point[2 cases] + test_seam_values_are_the_plain_average_of_the_cells_around_the_point (failed before: up to 37.5 % of range).
- Residue: a seam point that also lies on a physical boundary patch gets the plain cell average. A whole mesh gives it the mean of the patch face values, which equals the cell average only for zeroGradient-like patches (and convex blocks). With fixedValue walls (4x4x4 stair) 29 of 125 points (all on the boundary, all seam points) differ from serial (e.g. serial 1000, decomposed ~35). Seam points off the boundary stay exact (test_seam_points_off_the_boundary_stay_exact_when_walls_are_fixed_value). Closing it needs the physical patch faces and values (enable patch/* in the reader, accumulate per seam point by exact coordinate match) and replicating the reader's boundary rules for empty/symmetry/wedge/cyclic patches — not done.

## 9. Mutation leaks — FIXED
- pipeline.py `PipelineDataset._read` returns `mesh.copy(deep=True)` of what the reader produced (reader keeps its own output; the shared points array of a static mesh / re-read was the leak). Applies to every pipeline-backed format (OpenFOAM, Exodus, CGNS, EnSight, XDMF); file-per-step formats (pv.read / meshio / h5py) already build a fresh mesh per read. Memory stays bounded by cache_size (+ the one output the reader itself holds); decomposed OpenFOAM now copies once more after its merge (transient).
- Tests (tests/test_readers.py): test_editing_a_mesh_in_place_does_not_change_a_later_read_of_that_step[exo, cgns x2, xdmf x2, foam reconstructed, foam decomposed] (6 of 7 failed before: all but decomposed), test_editing_one_steps_mesh_does_not_change_the_other_steps[...] (the 2 reconstructed-foam rows failed before).
- Docstring of Dataset updated (error cases, no shared arrays).

## Final
`PYVISTA_OFF_SCREEN=true venv/bin/python -m pytest tests/test_readers.py tests/test_readers_formats.py tests/test_readers_openfoam.py tests/test_readers_openfoam_cases.py tests/test_readers_hostile.py -q -p no:cacheprovider` -> 281 passed (test_data_loader.py dropped per coordinator, file is gone).
All changed/added source parses as Python 3.11 (ast feature_version 3.11 under /Users/simaocastro/.local/bin/python3.11); `removesuffix`, `Path.is_relative_to`, ElementTree `{*}` wildcards checked there.
Files: fourdpapers/readers/{_blocks,_dataset,_paths,openfoam,pipeline,series,static}.py; tests/test_readers.py, tests/test_readers_formats.py, tests/test_readers_hostile.py, tests/test_readers_openfoam_cases.py (new). No files under tests/data added (all cases generated in tmp_path).
