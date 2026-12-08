# Render workstream review (commit 496376d; render code unchanged through HEAD f4d9085)

Scope: `_extensions/4dpaper/4dpaper.py`, `_extensions/4dpaper/lib/*`, readers as consumed by `lib/view.py`.
Everything below marked CONFIRMED was re-executed by me (not only taken from the interrupted reviewer's transcript).
All experiment scripts: `/private/tmp/claude-501/s/983309169958/scratchpad/review-render/` (e1..e8, v1..v4). Re-run outputs:
`.../review-render/rerun/*.out`. Run any of them with
`cd /private/tmp/claude-501/s/983309169958/scratchpad/review-render && PYVISTA_OFF_SCREEN=true /Users/simaocastro/4Dpapers/venv/bin/python <script>.py`.
The recovered reviewer experiments (e1..e8) reproduced identically on re-run.

## Findings

### HIGH

**H1. `4d-video` of a mesh whose geometry moves is rendered with frozen geometry (regression vs c619fc2).** CONFIRMED.
`lib/render.py:392-396` (`_video_frame_plotter` -> `_add_view(pl, view, step=step)` -> `add_surface(pl, view.reference, ...)`):
only the scalars change per frame; the surface is always `view.reference`, i.e. the surface of `view.step`. The base commit
built each frame from `sim.get_mesh(idx).extract_surface()` (c619fc2 render.py ~1184-1201).
Repro: `e6.py` (end of `rerun/e6.out`): `video frames x-bounds per step: [(-0.5,0.5)]*4  true: [(-0.5,0.5),(0.5,1.5),(1.5,2.5),(2.5,3.5)]`.
Hook-level: `v1.py` section d (`rerun/v1.out`): video of `mov.vtk.series` (plane translating +1/step) WITHOUT a field: mean abs
pixel diff of frame i vs frame 0 = `[0.0, 0.0, 0.0]` (4 identical frames); with a field `[0.01, 0.016, 0.026]` (colour only).
The interactive HTML timeline likewise recolours one reference geometry (READ; whether that matches the old design was not checked);
the video is the confirmed regression.
Fix: in the frame loop take the surface of that step (`view.session.fields_at(step).surface`) and colour it with its own values
(`PointFields.get(field)`), applying `decimate="none"` as the hook already does for video.

**H2. Decimated reference + a series whose surface point count changes -> silently wrong colours.** CONFIRMED.
`lib/view.py:97-100` (`values_on_reference`): a decimated reference carries indices into the source surface of the displayed step;
for any other step the only guard is `ids.max() < values.size`. If a later step has MORE points (remeshing, AMR, extracted
iso-surfaces/cut planes), the indices are still in range and index unrelated points. No warning.
Repro: `v2.py` (`rerun/v2.out`): series of 3 plane meshes (441, 441, 1024 points), field `f == x`. Correct displayed value at a
reference point is its own x. `decimate=none` (nearest-point fallback): max error `[0.0, 0.0, 0.0161]`; `decimate=0.5`:
max error `[0.0, 0.0, 1.0]` (full range of the field). Auto-decimation (>150k faces) triggers the same path.
Fix: record the source surface's `n_points` (and a cheap points checksum) in the reference; take the index path only when the step's surface
matches, else use the nearest-point branch (which already exists below it).

**H3. Cache misses changes to anything behind the source path (claim 5 "regenerated exactly when source data changed" is false).** CONFIRMED.
`4dpaper.py:162-167` + `lib/utils.py:73-91`: the fingerprint contains only `str(src)`; freshness is `mtime(src) >= oldest output`
on the single top-level path. Not detected: new/changed time directories of an OpenFOAM case (the `.foam` marker never changes),
member files of a `.vtk.series` / `.pvd` / directory source, the `.h5` next to an `.xdmf`, and a source replaced by an older file
(`cp -p`, `rsync -t`, restore from backup; mtime is compared with `>=`, not for inequality).
Repros: `v3.py` (`rerun/v3.out`, `tests/data/openfoam_tiny`): add time dir `1.2` -> `regenerated=[] skipped=['a']`; rewrite `T` in an
existing time dir -> skipped; only `touch tiny.foam` regenerates. `e5.py` F2.2 (dir/.pvd frame rewritten x1000: meta range still
`[-1.5,1.5]`), F2.3 (.h5 touched), F2.4 (`one.vtp` replaced by constant 42 with 2020 mtime: range still `[-0.5,0.5]`); `e3.py` step 19.
Inherited behaviour (old `is_cache_valid` only stat'd `src`), but the new docstrings/claim say otherwise, and OpenFOAM is the main use case.
Fix: put a signature of the source tree into the fingerprint (and compare for equality): `(relpath, size, mtime_ns)` of the file, or of the
series members / case time dirs + mesh / xdmf companions; drop the `>=` mtime test.

**H4. A failed build leaves half-written outputs, and reverting the edit makes them "fresh".** CONFIRMED.
`4dpaper.py:162-171` (`Build.run`) writes `<id>.meta.json` only after `generate()` succeeds, but `generate_panel`
(`lib/render.py:351-374`) overwrites cell files one by one. Old meta stays; if the shortcode is reverted its fingerprint matches again.
Repro: `e5.py` F1 (`rerun/e5.out`): panel p {pa field ok, pb ok} built; edit to {pa field U, pb broken src} -> exit 1 but `pa.html` already
shows U; revert to the original text -> `regenerated=[] skipped=['p']`, `pa.html` still shows `U` (shortcode says `ok`).
Same for `4d-timeseries`, `multi-image` (HTML then PNG) in principle (READ).
Fix: `meta_path.unlink(missing_ok=True)` before calling `generate()`.

### MEDIUM

**M1. Deleting or restoring the saved camera does not invalidate the figure.** CONFIRMED. `lib/utils.py:85-90` treats the camera as an mtime
dependency only (missing = ignored, `continue`), it is not in the fingerprint; `field_<id>.json` is (deleting it regenerates).
Repro: `v1.py` section c: camera saved -> regenerated; camera deleted -> `skipped=['a']`, PNG md5 unchanged (still the camera view, a fresh
build gives the isometric one); a different camera restored with an old mtime -> skipped, PNG unchanged. (`e3.py` step 3 shows the same.)
Fix: put `load_camera(id)` (the normalised dict or None) into the fingerprint inputs instead of an mtime dependency.

**M2. Cached figure whose source is missing now fails the render (lead b).** CONFIRMED, regression. `4dpaper.py:156-160` (`Build.source`)
raises `FileNotFoundError` before `Build.run` can look at the cache; c619fc2 `is_cache_valid` was `src_path.exists() and ...` and reused
the cache. `outputs_fresh`'s own docstring says "missing ones are ignored".
Repro: `v1.py` section b: build; delete `one.vtp`; hook -> `exit=1 ... source not found`, while `a.html/a.png/a.meta.json` are still present.
Effect: papers whose data lives on an unmounted HPC share can no longer be recompiled from cached figures.
Fix: move the existence check into `generate()`; resolve the path only for the fingerprint.

**M3. Frames of one `4d-timeseries` (and cells of a comparison panel) get different colour ranges; only frame 0 shows the colour bar.** CONFIRMED.
`lib/view.py:354-362` ranges span the frame-budget-thinned timeline plus the shown step; `lib/render.py:351-356` calls `resolve_view` per cell;
`render.py:363` `show_colorbar=first or not timeseries`. A transient between sampled steps lands only in the range of the frame that shows it.
Repro: `e1.py` (`rerun/e1.out`), 30-step series, `times="0,4,13,29"`: ts-0 `[0,1]`, ts-1 `[0,56.9]`, ts-2 `[-50,1]`, ts-3 `[0,1]`; panel cells pa `[0,1]`
vs pb `[0,56.9]` for the same src/field; video `[-50,56.9]`; the single colour bar belongs to frame 0 only. With >=120k values/frame the budget
is 5 frames (`_FRAME_BUDGETS`), so this happens on ordinary CFD meshes.
Docstring claim "colours mean the same thing at every frame" holds only inside one figure.
Fix: `timeline_steps` already loads every candidate step to test field presence (`view.py:266-270`), so compute `ranges` over all candidates
(not the capped frames); for timeseries/panels sharing src+field use one range.

**M4. `resolve_view` reads and retains every step's full mesh (not only the <=20 embedded frames).** CONFIRMED.
`lib/view.py:266-270` calls `fields_at()` for every candidate step; `scripts/data_loader.py:23` opens the dataset with `cache_size=None`
(unbounded; its comment still describes the old identity-keyed callers), so the bounded `_LRU`s in `Session` do not bound memory; up to 4 sessions.
Repro: `e6.py`: 200-step series -> `mesh reads during resolve_view=200 ... reader cache holds 200 meshes` for a 21-frame timeline.
`v2.py` (second part, `rerun/v2_full.out`, reproduced twice): 40 steps x 89k points (3.1 MB/step on disk), 5 frames embedded:
RSS 195 MB -> 548 MB (+353 MB) in one `resolve_view`. Extrapolates to tens of GB for 200 volume steps.
Fix: bounded reader cache (e.g. 2) now that `view.py` keys its own caches by step, and scan field presence/ranges one step at a time.

**M5. Stale or invalid saved UI state silently degrades a valid shortcode.** CONFIRMED. `lib/state.py:116-121` accepts the saved field/time unvalidated.
`e4.py` C: shortcode `field="ok"`, saved `{"field":"gone","time":"999"}` -> warning, geometry-only figure, exit 0 (meta `field:'gone', ranges:{}`).
C2: saved `{"field": null}` becomes the string `"None"` (`fourdpapers/figure_state.py:119` `str(data[key])`), so the figure is geometry-only.
Also (e4 A) a saved field outside `fields` removes the shortcode's own field from the switcher.
Fix: ignore (with warning) a saved field that exists at no step of the source; skip `null`.

**M6. 4d-graph (all CONFIRMED by `e8.py`, `rerun/e8.out`; works on numpy 2.5.1 / plotly 6.8.0):**
 - The documented input (`plotly.io.to_json(fig)`) emits numpy arrays as `{"dtype","bdata"}` under plotly>=6; `_simplify_traces`
   (`lib/graph.py:91`) needs lists, so such figures are never simplified and nothing says so (`real_export`: x stays `bdata(f8)`).
 - `lib/graph.py:81`: a scatter without `mode` is treated as lines-only, but plotly shows lines+markers below 20 points; markers vanish
   (`ten_pts_default_mode`: 10 -> 2 points).
 - `line.shape` hv/vh/spline is simplified as if linear (`hv_step` 10 -> 2).
 - RDP runs in linear space on log axes: `log_axis` 4000 -> 59 points, 1 point for x>5 where the decay oscillates 20 times (typical for
   residual plots). RDP itself pre-dates the commit (c619fc2 `lib/mesh.py:19`); the per-point-key guard (`_PER_POINT_KEYS`) is new and good.
 Fix: skip when `layout.*axis.type == "log"`, when `line.shape` is not linear, or when mode is absent and n < 20; decode `bdata` or warn.

**M7. Claim 2 ("timeline always contains the final step") is false when a requested field is missing at the last step.** CONFIRMED.
`lib/view.py:264-271` filters candidates (including the last) by field presence; `e2.py` `notlast2`: field absent at step 5 of 6 ->
`steps=(0,1,2,3,4)`. Intentional ("solvers write setup-only fields at step 0") but the stated invariant is not what the code does; if
the shown step lacks the field it is still added, so the on-load frame is EMPTY (`e2.py` `late_at0`, `setup_at3`, `notlast`).
These cases agree between HTML and PNG (both geometry only) but only a WARNING marks them.

### LOW

- L1. Constant/degenerate fields: field `const`=0 -> HTML range `[0,0]`, PNG `clim=(0,1)` (PyVista substitutes); `const=7` -> both `[7,7]`;
  all-NaN field: PNG draws NaN-coloured scalars (plus numpy RuntimeWarning), HTML has no data for it. `e2.py` const0/allnan. vtk.js behaviour
  for a zero-width range not checked.
- L2. `lib/parser.py:141-147`: HTML comments are masked before inline code, so `` `<!--` `` ... real figure ... `` `-->` `` blanks the real shortcode
  between them, silently (`e7.py`: "`<!--` in inline code", figures=[]). Shortcodes in YAML front matter, `<script>` blocks and 4-space
  indented code blocks are treated as figures (a missing src then fails the render). Unterminated shortcode merges with the next one.
- L3. Id hygiene (`e4.py` D8-D10): `unique_figures` (4dpaper.py:121-129) does not catch a sub id equal to its panel id or duplicate sub ids in one
  panel (`panel q` manifest `["d","d"]`); derived names clash silently (video `v` + image `v-preview`; timeseries `t` + image `t-0`
  overwrite each other); `Fig`/`fig` regenerate each other on every run on a case-insensitive filesystem.
- L4. `4dpaper.py:103`: a non-UTF-8 `.qmd` crashes the hook with a traceback before any figure is attempted (`e4.py` D16), outside claim 4's
  "all figures attempted, then exit 1".
- L5. `lib/state.py:47-49`: `styles: {s: dark}` (string) -> `AttributeError: 'str' object has no attribute 'get'` reported as a figure failure
  (`e4.py` D14); other YAML mistakes only warn.
- L6. `lib/mesh.py:225-228`: the decimation-cache prune deletes every non-`.vtp` file in `.cache/decimation` (`e6.py`: `keep.txt` removed). Old `.vtk`
  entries in the repo's `.cache/decimation` are removed at the first prune, so not a leak. Cache key ignores VTK/algorithm version.
- L7. `code_fingerprint()` (`lib/utils.py:54-61`) hashes `lib/*.py` + `4dpaper.py` only; readers (`fourdpapers/readers`, `scripts/data_loader.py`),
  `shortcut_resolver.py`, `dashboard.document_signing` and the pyvista/vtk version are not part of it. READ only.
- L8. `a.pdf` (vector twin, `render.py:171`) is not in the freshness `outputs`; deleting it is never repaired (`e3.py` step 16).
- L9. Claim 3 wording: `4d-timeseries` frames ARE moved by saved state for the field (`field_<ts>-<i>.json`, `e3.py` step 21; deliberate per
  the comment at `4dpaper.py:248-249`); only time is ignored. Multi-image ignores saved field, honours saved time.

## Debatable design choices

- "Fail loudly" stops at warnings for: a misspelt field (grey figure, exit 0, `e4.py` D3); conflicting duplicate ids (second place silently shows
  the first figure, D4); missing id/src or invalid id ("figure skipped", D2). What the Lua filter then does with the missing asset was not run.
- Colour range = thinned timeline, not the data (see M3); the HTML slider only has those frames, so the HTML is self-consistent.
- Saved UI state wins over the shortcode forever, even after the shortcode was edited (warning is printed on every run, also when the figure is
  skipped as up to date).
- `4d-video` ignores `style` and `decimate` (fixed dark theme, `decimate="none"`), so it can differ from the image of the same source.

## Claims I tried to break and could not

- Claim 1, HTML vs PNG agreement on step and range: `e2.py` monkeypatches `Plotter.screenshot` and compares the PNG's scalars/clim with the embedded
  on-load frame and range for 24 cases (vector magnitude, cell data, field absent at step 0 / last / mid, NaN/inf, int32, volumetric cell vs point
  data, `time` out of range/negative, `fields` without `field`, stride, static `.vtp`): identical except L1. `e6.py`: decimated (auto, 0.9, none)
  HTML frame == PNG array, values == geometry (`max|h-3z|=0`), range = full-resolution range. Panels/timeseries share `generate_html_figure`/
  `generate_png_figure` per cell with one `view`, so no separate disagreement path (READ; ranges per cell differ across cells, M3).
- Claim 3: `FOURD_IGNORE_UI_STATE=1` makes the shortcode win and cameras still apply (`v4.py`: PNG changed by the saved camera, shows field `ok`,
  step 0); override warnings name figure, file:line and the state file (`e3.py` steps 8-12, 21-23).
- Claim 4: bad src among good figures -> good one produced, exit 1, summary lists the failure (`e4.py` D1); bad layout -> exit 1 (D5).
- Claim 5, spurious rebuilds: unrelated style entry, caption, shortcode line moves -> no regeneration; deleting an output regenerates; a changed
  style used by the figure, a saved/removed `field_<id>.json`, the env flag, a new camera regenerate (`e3.py` steps 1-22).
- Claim 6: fenced (``` and ~~~, nested, CRLF, 4-space-indented, blockquote, tab, `:::`), inline code, comments, escaped `{{{<`: ignored;
  warnings carry `file:line` (`e7.py`).
- Claim 7: `4d-video` renders (30-frame mp4, still, preview, wrapper) for static geometry; `4d-graph` runs on numpy 2.5.1/plotly 6.8.0 for all
  inputs except invalid ones, which fail with a clear message.
- Claim 8: cap enforced (forced cap -> cache emptied), `none`/small meshes write no cache file, one entry shared by a series over one mesh (`e6.py`).

## Not checked

- End-to-end Quarto render / Lua embedding / PDF export of any of this; real vtk.js display (NaN/inf/zero-width ranges, empty frames).
- `code_fingerprint` invalidation by actually editing code (repo is read-only for me); concurrency of two hooks; Windows paths.
- Decomposed OpenFOAM, Exodus, CGNS, XDMF sources through `resolve_view`; multi-image overlays with different step counts beyond reading
  `resolve_multi_view`; panel `camera="sync"` behaviour in the browser; `sign_output_html`.
- Time budget of `timeline_steps` on very large cases; the `tests/` suite (not run).
