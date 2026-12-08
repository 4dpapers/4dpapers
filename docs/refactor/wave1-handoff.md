# Wave 1 handoff: state, review guide, and what wave 2 still owes

> **Superseded on 2026-12-08.** Wave 1 was reviewed (`wave1-review.md`) and
> wave 2 was carried out (`wave2-report.md`). This file is kept as the record
> of wave 1; its sections 7 and 8 no longer describe the branch.

Written 2026-12-08 for two readers: the independent reviewer of wave 1, and the
session that starts wave 2 afterwards. It records what the agents reported and
what was independently re-checked. Where a claim was not re-checked, it says so.

## 1. Where the work is

- Branch `refactor/agent-ready-core`, cut from `c619fc2` (same commit as `main`).
- Wave 1 is committed on that branch as one commit per workstream. The
  workstreams were developed together in one tree, so only the last commit is
  guaranteed to pass the suite.
- The branch carries the owner's September in-flight test work
  (`tests/conftest.py`, `tests/fixtures/`, repointing dead tests at the
  committed Niederer example); the render workstream built on it.
- Nothing was pushed. No Docker image was built.

## 2. What wave 1 was

An audit by five read-only agents, then four implementation agents on disjoint
files, each told to prove every fix with a test that executes real code (no
assertions on source text, no mock-only tests).

| Workstream | Status | Independently re-run |
|---|---|---|
| Shared seam (`fourdpapers/project.py`, `figure_state.py`) | done | 31 tests pass |
| Readers (`fourdpapers/readers/`) | done | 203 tests pass |
| Render pipeline (`_extensions/4dpaper/` Python) | done | 157 of its 364 tests re-run, pass |
| Server (`dashboard/*.py`, `fourdpapers/publish/`, `workspace.py`) | done | covered by the full-suite run below |
| Frontend and Lua (`dashboard/static/`, `shortcodes.lua`) | done | covered by the full-suite run below |

Full suite on the finished tree, run by the lead on 2026-12-08:
**1169 passed, 2 skipped** (the two skips are the opt-in Quick Export browser
tests, which need a running container). This includes 21 browser tests in
headless system Chrome against the real server and the real figure pipeline.

Baseline before any change: 528 passed, 3 failed, 5 skipped.

## 3. Architecture after wave 1

```
fourdpapers/                 the library (installed, importable)
  project.py                 Project: every path, resolved at call time
  figure_state.py            FigureState: the one reader/writer of camera, lock, field state
  workspace.py               file visibility and write policy
  readers/                   open_dataset(path) -> Dataset; one module per format family
  publish/                   publish(project, target, fmt, csl, log, ...): Quarto orchestration,
                             output validation, signing. Works with no server running.
_extensions/4dpaper/         Quarto extension
  4dpaper.py                 pre-render hook (381 lines, was 715)
  lib/                       figure generation (view, render, mesh, parser, graph, frontend, state)
  shortcodes.lua             Lua filter
  assets/relay.js            the one relay source, inlined by the Lua filter
dashboard/                   Tornado server
  settings.py http.py server.py   one Settings, one Gate base handler, make_app()
  *_plugin.py                thin handlers
  static/                    index.html (markup) + js/ modules
scripts/data_loader.py       55-line facade over fourdpapers.readers (to be deleted in wave 2)
```

Import names today: `fourdpapers` (new library), `fourdpaper` (mapped to
`_extensions/4dpaper` by `pyproject.toml`), `dashboard`, `scripts`.

## 4. What each finished workstream changed

### 4.1 Readers

- `open_dataset(path, cache_size=4)` returns a `Dataset` with `time_steps`,
  `n_steps`, `mesh(step)`, `fields(step=None)`, `field_range(field, steps=None)`,
  `close()`. Errors: `ReaderError`, `UnsupportedFormat`. One registry; a new
  format is one new module.
- All 15 audited loader bugs fixed, each with a test. Lazy reading with a
  bounded LRU cache. Hostile inputs are tested in a child process.
- Decomposed OpenFOAM is read in place by `vtkPOpenFOAMReader`; no temp
  directories exist any more.
- PVD is parsed directly (not through `pv.PVDReader`). Time-aware formats drive
  the VTK pipeline directly.
- New fixtures: `tests/data/openfoam_tiny/` (hand-written), hand-built CGNS and
  Exodus files (`tests/data/handbuilt_generation.py`). The CGNS and Exodus files
  are laid out from the format specs, not written by the reference libraries.
- Behaviour changes: zero-point files raise; out-of-range and negative steps
  are uniform; series entries escaping their directory are rejected; a
  directory mixing mesh types is an error; `.fields` is the union over steps.

### 4.2 Render pipeline

- `lib/view.py::resolve_view` returns one `FigureView` (step, timeline steps,
  per-field range, surface). HTML, PNG, video, panel cells and multi-image all
  consume it, so they cannot disagree on timestep or colour range. The range
  spans the figure's timeline; PDF colours therefore differ from 0.1.4.
- The timeline always contains the final step and the on-load step.
- `4d-video` works (three failures fixed, writes through PyAV). `4d-graph`
  works on numpy 2 and embeds plotly.js (about 4.8 MB per graph, opens offline).
- One shortcode tokenizer (`lib/parser.py::iter_shortcodes`) replaces seven
  regex parsers; warnings carry file and line.
- Saved UI state: still wins over the shortcode, but prints a warning;
  `FOURD_IGNORE_UI_STATE=1` makes the shortcode win (cameras still apply);
  timeseries frames are never moved by saved state. Figures no longer write
  `field_<id>.json` merely by being viewed.
- Any figure failure exits 1 after all figures were attempted.
- Cache: fingerprint of effective inputs plus a code hash, stored in
  `<id>.meta.json` (which also records what the figure `shows`). The composite
  `<panel>.html` is no longer written; `<panel>.manifest.json` remains.
- Decimation cache: `.cache/decimation/*.vtp`, capped at 256 MB, only real
  decimations.
- Panel sub-figures without `idN` are skipped with a warning.
- Not test-first: the agent wrote most fixes before the tests, then ran the new
  black-box suite against an untouched copy of HEAD (30 of 37 failed there).
- Real `quarto render` of a copy of `examples/niederer`: HTML 8.7 s cold,
  2.7 s warm; PDF 14.2 s cold. Agent-reported, not re-run by the lead.

### 4.3 Server

- Every handler derives from `dashboard.http.Gate`; `make_app` refuses
  otherwise. State-changing requests with a foreign `Origin` (or
  `Sec-Fetch-Site: cross-site`) get 403; `Host` is allow-listed; JSON routes
  require `application/json`. Requests with no `Origin` are allowed (scripts,
  agents).
- Compose publishes on `127.0.0.1` by default; a keyless container starts only
  on a loopback publish or with `FOURD_ALLOW_INSECURE=1`. `serve.py` binds
  loopback by default: `python serve.py --workspace <dir> [--port N]`.
- File policy is case-insensitive, resolves real paths, and matches only parts
  relative to the workspace. API writes to `_quarto*.yml`, `_extension.yml`,
  `state/**`, `_output/**` are refused.
- Deleted: `/api/sync`, `/color/<id>`, `/api/shortcuts/check`, `/resolve`,
  the `/dashboard/static/` prefix, and the Panel launcher.
- API contract changes: errors are `{"error": ...}`; `/api/compile` takes
  `format: interactive|paperview`; `/api/export` takes `format: pdf|html`;
  document build failure is 422; `/api/compile/status` returns
  `{job, state, format, log}`; uploads that would overwrite return 409 with
  `conflicts` and accept `"replace": true`; `/api/verify` takes raw
  `text/html`.
- New env: `FOURD_ALLOWED_HOSTS`, `FOURD_TRUSTED_PROXIES`,
  `FOURD_MAX_UPLOAD_MB`, `FOURD_BUILD_RATE_PER_MINUTE`,
  `FOURD_CHAT_RATE_PER_MINUTE`, `FOURD_PUBLISH`, `FOURD_APP_ROOT`.
- Anthropic chat is implemented against the Messages API but was verified only
  against a local fake provider.
- The route table is pinned by `tests/test_server_gate.py::test_route_table_snapshot`.
- The agent reports 12 mutation checks, all caught by its tests.

### 4.4 Lead's own changes

- `requirements.txt`: added `imageio`, `av`; removed `quarto`, `panel`,
  `watchdog` (nothing imports them). `pyproject.toml` reads dependencies from
  `requirements.txt` and lists the `fourdpapers` packages.
- Deleted from the repo root: `tasks.yaml`, `test_inject.py`, `main.qmd`,
  `sections/`, `references.bib`, `agents.yaml` (moved to
  `dashboard/agents.yaml`). `.coverage` is now ignored.

## 5. Review guide for wave 1

Suggested order, highest risk first.

1. **Server gate** (`dashboard/http.py`, `settings.py`, `tests/test_server_gate.py`).
   Is the origin, host and content-type logic right, and is "no Origin is
   allowed" acceptable for your deployments behind a proxy?
2. **`resolve_view`** (`_extensions/4dpaper/lib/view.py`,
   `tests/test_hook_pipeline.py`). The PDF colour change is intended; confirm
   the timeline-wide range is the behaviour you want for papers.
3. **Readers in-place decomposed OpenFOAM** (`fourdpapers/readers/openfoam.py`).
   Point data on processor-boundary points is now averaged across processors;
   boundary patches are not read.
4. **Behaviour changes** listed in 4.1 to 4.3: each is deliberate but none was
   approved individually.
5. **Deleted tests.** About 200 render tests and nine server test files were
   deleted as vacuous or superseded. Spot-check that nothing real was lost.
6. **Frontend** (section 6): the largest mechanical change (2,360-line
   `index.html` split into modules) and the least verified.

Commands:

```bash
PYVISTA_OFF_SCREEN=true venv/bin/python -m pytest tests development/quick-export --ignore=tests/e2e -q -p no:cacheprovider
```

```bash
venv/bin/python serve.py --workspace /path/to/a/paper --port 5006
```

Tests need Quarto, Node and (for PDF tests) `lualatex` on `PATH`.

## 6. Frontend and Lua workstream

- `index.html` went from 2,360 to 355 lines: markup plus script tags. The
  inline script is now 18 classic-script modules under `dashboard/static/js/`
  (no build step). Each tab owns its own CodeMirror document.
- `shortcodes.lua` went from 1,540 to 836 lines. `assets/relay.js` is the one
  relay source; the Lua filter inlines it.
- Bugs fixed, each with an executing test: default `4d-panel` crash; relay
  accepting any origin and unvalidated ids; closing a tab saving the wrong
  file; Insert Figure/File errors; dashboard never hearing camera changes;
  error text injected as HTML; progress bar stuck after a failed export;
  camera ack always "ok"; tab highlight, icons, cache key, "quarto" error
  misrouting, corrupt stored settings.
- Relay rules: `event.source` must be one of the page's own figure iframes;
  `fig_id` must match `^[A-Za-z0-9_-]+$`; bodies are rebuilt from whitelisted
  fields; the backend is called only when the page path contains `output/`;
  a new `4dpaper-state-saved` message tells the dashboard to invalidate its
  paper-view cache.
- Deleted: nine unused scripts, five unused stylesheets, three unused
  extension assets, `fourd_pvsm`, and six test files that only asserted on
  source text. `phosphor.css` went from 403 KB to 6 KB (33 icons).
- Asset URLs carry `?v=<hash>`. After editing any JS or CSS run
  `python tests/test_frontend_assets.py stamp`; a test fails if it is stale.
- Beyond the brief: unsaved-tab prompt and dirty dot; compile sends only
  unsaved buffers; `_quarto*.yml` opens read-only; upload conflicts prompt and
  retry with `replace`; `build-log.js` rewritten against logs from real builds.
- What the Lua filter expects from Python: `<id>.html`, `<id>.png`, optional
  `<id>.pdf`; for video `<id>-video.html`, `<id>-frame.png`,
  `<id>-preview.html`; `<panel>.manifest.json` (`subfigures`, `layout`);
  `<panel>.meta.json` (`shows.subfigures[*].steps`). It still scrapes the first
  `height:<n>px` from the figure HTML. Every placeholder contains "not yet
  rendered" because `fourdpapers/publish/validate.py` matches that phrase.
- Not verified: `4d-video` output in a browser; the Quarto-missing fallback;
  that a second sync-panel frame visibly follows the camera; the browser tests
  on Linux CI without a GPU. The Insert Figure browser test mocks the upload
  endpoints because the repo has no redistributable `.foam` case.

## 7. Known gaps in wave 1 (not done, or not verified)

- **Docker image never built.** `Dockerfile` (pinned Quarto ARG,
  `COPY fourdpapers`), the entrypoint and compose changes were exercised only
  by tests that run the entrypoint script against fake directories.
- **Python 3.11 never executed.** CI and Docker use 3.11; the local venv is
  3.14 with numpy 2.5.
- **CI workflows untouched.** They still need: Node available; Quarto pinned
  to the Dockerfile's version; `example-preview-pages.yml` changed to publish
  on `127.0.0.1:5007:5006`; browser tests wired in; ruff and mypy (configured
  in `pyproject.toml`, never run).
- **Outputs are signed twice** on workspaces whose `_quarto.yml` still lists
  `sign_rendered_html.py` (the hook signs, then `publish()` re-signs). Valid
  result, redundant work.
- **`FOURD_STRICT_STATIC_EXPORT`** is still set by `fourdpapers/publish/pipeline.py`
  but the hook no longer reads it.
- **`dashboard/compile_plugin.py`** keeps its own shortcode scanner instead of
  `lib/parser.iter_shortcodes`.
- **Two colour-range implementations** exist: `Dataset.field_range` (readers)
  and the one in `lib/view.py`. They must be merged.
- **Figure cache** does not notice an edit to a frame file behind a `.series`.
- **Container runs as root** unless `FOURD_DROP_PRIVILEGES=1`.
- **PLY** vertex properties other than coordinates and colours are dropped by VTK.
- **"Export to HTML" is not self-contained** unless the paper sets
  `embed-resources: true`: the download links `main_files/libs/*` and opens
  unstyled with a page error. Setting `embed-resources: true` breaks the
  preview instead. `validate_standalone_html` catches neither.
- **`index.html` can be served stale**: the server sends no
  `Cache-Control: no-cache` for it, so new asset stamps may not be picked up.
- **`@fig-x` cross-references** to 4D figures do not resolve in Quarto
  (LaTeX `\ref{id}` works).
- **`validate.py`** has three placeholder markers the Lua never emits.
- **`_FOURD_GRID_TEST`** global in `shortcodes.lua` exists only for two tests
  in `tests/test_extension.py`.
- **pyvista shutdown tracebacks** can fill the 50-line build-log tail.
- **Untracked personal files** in the repo root (screen recordings, a `.pptx`,
  a 78 MB HTML export) and 37 MB of tracked `media/launch/` were left alone;
  both are the owner's decision.

## 8. Wave 2: nothing has been implemented

The owner asked for an independent review of wave 1 before wave 2 builds on
it (section 5). No wave 2 code exists. In particular there is **no CLI**, **no
rewritten docs**, and the render code has **not** been moved. What exists that
wave 2 builds on: `fourdpapers.readers`, `fourdpapers.publish.publish()`,
`Project`, `FigureState`, `lib/view.py::resolve_view`, `<id>.meta.json`.

Backlog, in dependency order. Each item names the wave 1 report it came from.

### 8.1 Move figure generation into the library

- Move `_extensions/4dpaper/lib/` to `fourdpapers/figures/`; the extension
  keeps `_extension.yml`, the Lua filter, assets and thin hook scripts.
  Users' `_quarto.yml` files reference `_extensions/4dpaper/4dpaper.py`,
  `inject_figures.py`, `cache_bust_assets.py`: those paths must keep working.
- Remove the `fourdpaper` import name and the `scripts.data_loader` facade;
  callers use `open_dataset`. Then `pyproject.toml` can use package discovery.
- Move `dashboard/document_signing.py` into `fourdpapers` (the library still
  imports the server package through `lib/utils.py` and `sign_rendered_html.py`).
- `code_fingerprint()` hashes `lib/*.py` and `4dpaper.py` by path: update it
  with the move.
- Put the 17 KB figure-controls script (`_TOPBAR_JS`, one Python string) into a
  real `.js` file. Guards available: `tests/fixtures/run_figure_js.js` executes
  the controls against a stub scene; `tests/fixtures/figures.py::read_figure_html`
  parses the embedded header variables.
- Remaining large pieces: `controls_strip_snippet`, `generate_panel`,
  `parser._Builder`.
- Hidden couplings recorded by the render agent: the JS finds the mesh by actor
  order and `window.renderWindow` (the trame-vtk pin); frames must match the
  exported actor's point count; decimated surfaces carry
  `__4dp_surface_point_ids`; DOM ids map `-` to `_` so `a-b` and `a_b` collide;
  900x600 is hard-coded in two places; the PNG path also writes a `.pdf` twin
  that LaTeX prefers; video style is hard-coded.

### 8.2 The agent interface (CLI)

The audit's central finding: there is no entry point an agent can call. Intended
commands, all with JSON output:

- `inspect <data>`: formats, steps, time values, point and cell fields, ranges.
- `validate <paper.qmd>`: shortcode errors with file and line, missing sources,
  unknown fields, duplicate ids. `lib/parser.py` already produces the warnings.
- `render <paper> --to html|pdf`: calls `fourdpapers.publish.publish()`.
- `snapshot <data> --field --time --camera -o x.png`: one figure, no paper,
  so an agent can look at a result. Today's nearest thing is
  `scripts/render_case_preview.py`.
- `state show|set-camera|clear <fig-id>`: over `FigureState`.
- `init <dir>`: workspace scaffolding. It exists only as bash in
  `docker-entrypoint.sh`; the entrypoint should call the CLI. Host mode
  currently has no scaffolding and compile returns 422 on a bare directory.
- `serve`: the current `serve.py`.

Needs `[project.scripts]` in `pyproject.toml`.

### 8.3 Truthful documentation

Every doc below is stale; the audit's doc truth table (in the lead's session,
summarised here) found `CLAUDE.md` wrong in most sections even before wave 1.

- `CLAUDE.md` and `AGENTS.md`: rewrite as one agent reference from the code as
  it is after wave 2. Sections now false include the layout, shortcode list
  (nine shortcodes minus the deleted `4d-pvsm`), state files, cache rules,
  REST API, key functions, environment variables, PDF path (LaTeX, not
  WeasyPrint).
- `README.md`: image tag pinned to 0.1.2 in three places; no host path; must
  state that the API key is a shell-equivalent credential.
- `docs/docker-deployment.md`: keyless `docker run -p 5006:5006` examples are
  now refused; fictional CI section; Panel mentions.
- `CONTRIBUTING.md`, `CHANGELOG.md` (needs an Unreleased section covering this
  work), `CITATION.cff` (0.1.2), `_extension.yml` (1.0.0),
  `development/quick-export/README.md`, `examples/niederer/PREVIEW.md`
  (absolute local path).
- The owner's Claude memory index said `CLAUDE.md` is canonical; corrected on
  2026-12-08 to point here.

### 8.4 Verification wave 2 must end with

- Docker image build and the deployment smoke test.
- The suite on Python 3.11.
- Browser tests in CI.
- A real render of `examples/niederer` to HTML and PDF from the CLI.
