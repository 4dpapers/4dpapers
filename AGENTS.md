# 4Dpapers: agent reference

For AI agents and for people who work the way agents do: from a terminal.
Written from the code on 2026-12-08; every command here was run on this tree.
If this file and the code disagree, the code is right and this file has a bug.

4Dpapers turns Quarto Markdown papers into HTML with live 3D/4D simulation
figures, and into PDF with static renderings of the same figures. Data can be
anything the readers open (section 3): CFD cases, FEA results, meshes.

## 1. The loop an agent runs

Everything goes through one command, `fourdpapers`. Each subcommand prints
exactly one JSON object on stdout; progress goes to stderr. `"ok": false`
comes with `"error"` and exit status 1; a malformed command line exits 2.

```bash
fourdpapers inspect examples/niederer/data/niederer/niederer.vtk.series --all-steps
```

Steps, time values, the mesh at one step, and every field with its
association, component count and value range.

```bash
fourdpapers snapshot examples/niederer/data/niederer/niederer.vtk.series --field Vm --time last -o /tmp/vm.png
```

One 900x600 PNG to look at. The result names the step, the colour range and
the camera used. Pass that camera back, changed, with `--camera '<json>'` (or
`--camera @file.json`, or a preset: `iso`, `xy`, `xz`, `yz`, `-xy`, `-xz`,
`-yz`). `--html out.html` also writes the interactive figure. Nothing else is
written and no project is needed.

```bash
fourdpapers init my-paper
```

Makes a directory a workspace: `_quarto.yml`, `state/`, `_output/`, links to
this installation's Quarto extension and render profiles, and a starter paper
if the directory was empty (`--no-starter` to skip it). Safe to repeat; it
never overwrites a file.

```bash
fourdpapers validate my-paper/main.qmd
```

Parses the paper and everything it includes, opens the data, and reports
problems with file and line: `missing-source`, `unknown-field`,
`unknown-shortcut`, `duplicate-id`, `unreadable-source`, `project` (not wired
to the extension). Warnings: unknown shortcodes and attributes
(`shortcode`), `time-out-of-range`. `--no-data` skips opening data.

```bash
fourdpapers render my-paper/main.qmd --to html
fourdpapers render my-paper/main.qmd --to pdf
```

`html` is one self-contained file (`_output/<stem>-standalone.html`) with every
figure live inside it. `pdf` goes through LaTeX and uses each figure's static
twin. `-o FILE` copies the result. `--ignore-ui-state` renders what the paper
says, not what was last selected in a browser (section 5). A failed build
returns the tail of the Quarto log in `"log"`.

```bash
fourdpapers state show niederer-slab --project my-paper
fourdpapers state set-camera niederer-slab --project my-paper --camera '{"position":[0.01,0.0015,0.06],"focal_point":[0.01,0.0015,0.0035],"view_up":[0,1,0]}'
fourdpapers state list --project my-paper
fourdpapers state clear niederer-slab --project my-paper
```

Saved cameras and field/time selections, and (`shows`) what the last build of
a figure actually displays: field, step, time, colour ranges.

```bash
fourdpapers serve --workspace my-paper --port 5006
```

The browser dashboard (section 7). Loopback only unless configured otherwise.

```bash
fourdpapers doctor --format text
fourdpapers doctor --project my-paper
```

Is everything present? One object with `checks`, each `name`, `status` (`ok`,
`warning`, `error`), `detail` and, unless ok, `fix`. Errors (exit 1, `"ok":
false`): Python older than 3.11, no Quarto, pyvista or vtk not importable,
off-screen rendering failing, and with `--project` a directory not wired to
this installation. Warnings: a Quarto other than the pinned 1.8.27, no
`lualatex` (PDF only). Node is reported for information (tests only).

Every command takes `--format json|text`, before or after the command. `json`
is the default, also on a terminal; `text` is a short summary for people
(`file:line: message` lines for `validate`, a table of fields for `inspect`,
one line per check for `doctor`) with the same exit status; an error's message
goes to stderr as `error: ...`. Every subcommand's `--help` ends with examples.

A complete session, as run for this document on a copy of
`examples/niederer`: `init`, `validate` (4 figures, no errors), `render --to
html` (26 MB, 8 s), `render --to pdf` (11 MB, 8 s), `snapshot`.

## 2. Install

```bash
python3 -m venv venv
venv/bin/pip install -e .
```

Editable on purpose: the library finds the Quarto extension next to its own
source (`_extensions/4dpaper`). Python 3.11 or newer. Also needed on `PATH`:
[Quarto](https://quarto.org) 1.8.27 (the version CI and the image pin), and
`lualatex` for PDF. The Docker image has all of it (section 8).

## 3. Data

`fourdpapers.readers.open_dataset(path)` returns a `Dataset`: `time_steps`,
`n_steps`, `mesh(step)`, `fields(step=None)`, `field_range(field, steps=None)`,
`close()`. Reading is lazy with a small cache. Errors are `ReaderError`
(`UnsupportedFormat` for an unknown suffix).

| Family | Suffixes | Time steps |
|---|---|---|
| VTK files | `.vtk .vtu .vtp .vti .vtr .vts .vtm .pvtu .pvtp .pvti .pvtr .pvts` | one |
| Series | `.series` (JSON index), `.pvd`, a directory of mesh files | many |
| OpenFOAM | `.foam`, `.openfoam` marker in the case directory | many |
| XDMF | `.xdmf`, `.xmf` (HDF5 beside it) | many |
| Exodus | `.exo .e .ex2` | many |
| CGNS, EnSight | `.cgns`, `.case` | many |
| Surfaces | `.stl .obj .ply .ply.gz` | one |
| meshio | `.msh .med .inp` | one |
| Point cloud | `.hdf5` (dataset `points`, plus per-point datasets) | one |

Tested against files in this repository: VTK files, series, PVD,
directories, XDMF, STL/OBJ/PLY, Gmsh, MED, HDF5; real OpenFOAM v2412 output
(decomposed on four processors and reconstructed, `tests/data/openfoam_real`),
EnSight written by `foamToEnsight`, CGNS written by Gmsh; and small hand-built
OpenFOAM, CGNS and Exodus cases. No Exodus file from a real Exodus writer yet.

Things that will surprise you:

- A decomposed OpenFOAM case is read in place. If the top level also holds
  reconstructed data with at least as many times, that is read instead.
  Collated `processorsN/` data is refused: run `reconstructPar`.
- A decomposed case reads exactly like its reconstruction, point values on
  boundaries and processor seams included.
- Files that misdescribe their own contents (XDMF dimensions or topology that
  do not match the data, EnSight time sections, binary PLY lists, legacy VTK
  or HDF5 counts larger than the file) are refused with `ReaderError` before
  VTK reads them; they used to crash the interpreter. Still read untrusted
  data in a child process: a structured XDMF grid can declare any size.
- A vector field is measured by magnitude everywhere: ranges, colours.
- Blocks of one step (Exodus element blocks, CGNS zones, EnSight parts, the
  parts of a PVD step, `.vtm` blocks) are joined at the nodes they share, so
  no face between two blocks shows in a figure. Nodes of different blocks
  closer than 1e-6 of the step's bounding-box diagonal are fused, unless a
  block has two points there. A point field must agree on the copies (within
  1e-6 of its largest magnitude; NaN, as in a block that lacks the field,
  agrees with anything). The decision is made once per dataset: the blocks
  are joined only if every step agrees on every interface, and every step of
  one block layout (points per block) gives the same map, so a moving mesh is
  joined and blocks that slide apart are not. Otherwise no step is joined and
  both values are kept as stored. Either way a static mesh has the same
  points in the same order at every step. The first read of a multi-block
  dataset reads every step once to decide. A single block is never changed.
  (`fourdpapers/readers/_dataset.py::Dataset._decide_joins`, `_blocks.py`)

## 4. Shortcodes

Written in `.qmd` files. Shortcodes inside fenced code, inline code, HTML
comments and the escaped form `{{{< ... >}}}` are ignored. `id` must match
`[A-Za-z0-9_-]+` and be unique in the paper.

```markdown
{{< 4d-image id="slab" src="data/niederer/niederer.vtk.series" field="Vm" fields="Vm,activationTime" time="last" caption="Activation" >}}
```

| Shortcode | What it makes | Attributes (besides `id`, `caption`, `height`) |
|---|---|---|
| `4d-image` | one live figure | `src`, `field`, `fields`, `time`, `style`, `decimate`, `stride` |
| `4d-panel` | grid of live figures | `layout` (`COLSxROWS`), `camera` (`independent` or `sync`); per cell `srcN idN fieldN fieldsN timeN styleN decimateN strideN` |
| `4d-timeseries` | one row of frames of one source, cameras synced | `src`, `field`, `steps` (default 4) or `times` (`"0,2,last"`), `style`, `decimate` |
| `4d-multi-image` | several sources in one scene | `time`, `stride`, `style`; per source `srcN fieldN fieldsN cmapN decimateN line_widthN colorbarN opacityN` |
| `4d-video` | MP4 of the timeline | `src`, `field`, `time`, `fps` (default 10), `stride` |
| `4d-graph` | Plotly figure from JSON | `src` |
| `4d-graph-panel` | grid of Plotly figures | `layout`, `ncols`, `gap`; per cell `srcN idN capN altN` |
| `4d-subimages` | grid of ordinary images | `layout`, `ncols`, `gap`; per cell `srcN capN altN` |

- `src`: a path relative to the project, an absolute path, or `@name/sub/path`
  with `name` defined in `_shortcuts.yml` (`shortcuts: {name: {path: /data}}`).
- `time`: `first`, `mid` (default), `last`, or a step index (clamped).
- `fields`: the fields the viewer can switch between. `stride`: use every nth
  step in the timeline.
- `decimate`: `auto` (default: reduce to 150,000 triangles when larger),
  `none`, or the fraction of faces to remove (`"0.8"`).
- `style`: a name from `_4dpaper_styles.yml` (`styles: {dark: {background,
  axis_color, cmap, fields: {U: viridis}}}`, plus `defaults:`).
- A panel cell without `idN` is skipped with a warning.
- The colour range of a field is the reader's range over every `stride`-th
  step of the source, so every figure of one source reads on one scale.
- A mesh that moves between steps (same points, new positions) moves in the
  live figure too: each frame carries the point positions as well as the
  values. A mesh whose number of points changes between steps keeps the shape
  of the step it opens on in HTML (`4d-video` and PDF draw every step's own).
- A figure embeds at most 5 to 20 timeline frames depending on mesh size: the
  first and last steps that have the figure's fields, and always the step it
  opens on.

## 5. What a render writes, and what it reads back

In the project directory:

| Path | Written by | Meaning |
|---|---|---|
| `state/figures/<id>.html` | render | the interactive figure |
| `state/figures/<id>.png`, `.pdf` | render | static twin (the `.pdf` is what LaTeX includes) |
| `state/figures/<id>.meta.json` | render | `fingerprint`, and `shows`: field, step, time, steps, ranges |
| `state/figures/<panel>.manifest.json` | render | sub-figure ids and grid of a panel or time series |
| `state/figures/<id>-video.mp4`, `-video.html`, `-frame.png`, `-preview.html` | render | a `4d-video` |
| `state/camera_<id>.json` | browser, `state set-camera` | camera a figure is rendered with |
| `state/field_<id>.json` | browser, `state set-field` | field and step a figure opens on |
| `state/camera_<id>_lock.json` | browser | camera lock |
| `_output/` | Quarto | `<stem>.html` (preview), `<stem>-paperview.html`, `<stem>-standalone.html`, `<stem>.pdf` |
| `.cache/decimation/` | render | decimated surfaces, capped at 256 MB |

**Saved selections override the paper.** If `state/field_<id>.json` exists,
its field and step win over the shortcode's `field` and `time`, with a
`WARNING` in the log. That is how a choice made in the live figure reaches the
PDF. `FOURD_IGNORE_UI_STATE=1` (or `render --ignore-ui-state`) makes the
shortcode win; saved cameras still apply. Frames of a `4d-timeseries` never
take a saved step. A saved field the data lacks falls back to the shortcode's.

**Cache.** A figure is rebuilt when its fingerprint changes: shortcode
attributes, resolved field and time, style, the name, size and modification
time of every file behind the source (series members, a whole OpenFOAM case),
its saved camera, the generator code, the pyvista and vtk versions. Delete
`state/figures/` to force everything. A figure whose source is missing is kept
if it was built before (a paper checked out without its data still renders).

**Failure.** Any figure that cannot be generated fails the render (exit 1)
after the others were attempted; the log names the figure, file and line.

## 6. Layout of the code

```
fourdpapers/               the library
  cli.py                   the fourdpapers command
  readers/                 open_dataset; one module per format family
  figures/                 parser.py (shortcodes), view.py (what a figure shows:
                           resolve_view), render.py (HTML, PNG, panels, video),
                           build.py (the pre-render hook's main), graph.py,
                           assets/figure-controls.js
  publish/                 publish(project, target, fmt, csl, log): Quarto run,
                           output checks; templates.py (styled HTML export)
  signing.py               sign and verify exported HTML (Ed25519)
  project.py               Project: every path of a workspace
  figure_state.py          FigureState: saved cameras and selections
  workspace.py             which files the server may list, read, write
  scaffold.py              init_workspace
_extensions/4dpaper/       the Quarto extension: shortcodes.lua (embeds the
                           figures), assets/relay.js (figure frames to server),
                           and thin hook scripts that run the library
dashboard/                 the Tornado server and its static frontend
tests/                     pytest; tests/js run under Node; tests/e2e drive a browser
```

Rules that hold across the code:

- `resolve_view` is the only place that decides a figure's step and colour
  range. HTML, PNG, video and panels all draw what it returns.
- The library does not import `dashboard`.
- A project's `_extensions/4dpaper` must be this installation's own (a link
  made by `init`); the hooks refuse to run from a copy.
- Paths come from `Project`, at call time, never from module globals.

## 7. The server

`fourdpapers serve` (or `python serve.py`) binds `127.0.0.1` by default.

- No key: every route is open to whoever can connect, so it starts keyless
  only on loopback (or with `FOURD_ALLOW_INSECURE=1`).
- `FOURD_API_KEY`: sent as `X-API-Key`. **Whoever holds it can write `.qmd`
  files and render them, and rendering runs code. It is a shell-equivalent
  credential.**
- Every request passes one gate: Host allow-list, same-origin for
  state-changing methods, key, `Content-Type: application/json`. Requests with
  no `Origin` header (curl, agents) are allowed.

| Route | |
|---|---|
| `GET /api/health` | readiness, public |
| `GET /api/files`, `GET/POST /api/file` | workspace tree, read and write one text file |
| `POST /api/compile` | `{"format": "interactive" \| "paperview", "target"?, "files"?}`: build a preview under `/output/` |
| `GET /api/compile/status` | `{job, state, format, log}` |
| `POST /api/export` | `{"format": "pdf" \| "html"}`: the file as the response body |
| `POST /api/export-with-template`, `GET /api/export-templates` | styled standalone HTML |
| `POST /camera/<id>`, `GET/POST /camera-lock/<id>`, `GET/POST /field/<id>` | figure state |
| `POST /upload/file`, `POST /upload/finish` | stage files, then install them under `data/` |
| `GET/POST /api/shortcuts`, `DELETE /api/shortcuts/<name>` | `_shortcuts.yml` |
| `POST /api/verify` | body is the HTML (`text/html`): signature check |
| `GET /api/providers`, `POST /api/ai/chat`, `GET /api/agents` | optional AI sidebar |
| `GET /output/...`, `GET /state/figures/...` | build output and figure files |

Errors are `{"error": "..."}`. A document that fails to build is 422 with the
log; a missing Quarto is 503.

The API never serves or writes: dotfiles, key material (`.pem .key .crt .cert
.p12 .pfx`), `_shortcuts.yml`, `AGENTS.md`, `CLAUDE.md`, `agents.yaml`,
`_extensions/`, `dashboard/`, `scripts/`, `tests/`, `venv/`, `*_files/`, and
runtime state outside `state/figures/`. It never writes `_quarto*.yml`,
`_extension.yml`, `state/` or `_output/`.

Environment (all optional): `PORT`, `PROJECT_ROOT`, `FOURD_BIND_ADDRESS`,
`FOURD_API_KEY`, `FOURD_ALLOW_INSECURE`, `FOURD_ALLOWED_ORIGIN`,
`FOURD_ALLOWED_HOSTS`, `FOURD_TRUSTED_PROXIES`, `FOURD_MAX_UPLOAD_MB`,
`FOURD_BUILD_RATE_PER_MINUTE`, `FOURD_CHAT_RATE_PER_MINUTE`,
`FOURD_PDF_ALLOW_REMOTE`, `FOURD_SIGNING_PRIVATE_KEY_PATH`,
`FOURD_SIGNING_PUBLIC_KEY_PATH`, `FOURD_SIGNING_KEY_ID`, `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OLLAMA_URL`, `FOURD_EXPOSE_AGENTS`,
`FOURD_IGNORE_UI_STATE`. The server's key, the provider keys and the signing
variables are not passed to the documents it renders.

## 8. Docker

```bash
docker build -t 4dpapers-local .
tests/e2e/smoke_deployment.sh
```

The smoke test builds the image, starts it with a key as an unprivileged
user, compiles the starter paper, exports a PDF and checks protected routes.
`docker compose up` publishes on `127.0.0.1:5006` with `./workspace` mounted
at `/workspace`; `FOURD_WORKSPACE=/path` mounts another directory. The
entrypoint runs `fourdpapers init /workspace`, then `fourdpapers serve`.
Deployment behind TLS: `docs/docker-deployment.md`.

## 9. Working on the code

```bash
PYVISTA_OFF_SCREEN=true venv/bin/python -m pytest -q -p no:cacheprovider
venv/bin/ruff check fourdpapers dashboard
```

- The suite needs Quarto, Node, Lua 5.4 and, for PDF tests, `lualatex`;
  browser tests use Chrome or Playwright's Chromium and skip without one.
- Tests execute real code: no assertions on source text, no mock-only tests.
  A bug fix comes with a test that fails without it.
- Tests never write into this repository's own `state/`, `_output/` or
  `.cache/`; they use temporary workspaces.
- After editing any file under `dashboard/static/`, run
  `venv/bin/python tests/test_frontend_assets.py stamp`.
- Code must run on Python 3.11 (the image and CI).
- History and open issues of the 2026 restructuring: `docs/refactor/`.

## 10. Writing papers as an agent

A paper is a `.qmd` at the project root; long papers `{{< include
sections/x.qmd >}}` their parts. To add a figure: `inspect` the data, take a
`snapshot` and look at it, write the shortcode with a field that `inspect`
listed, `validate`, `render`. To fix a view, `snapshot` with a camera until it
is right, then `state set-camera <id>` with that camera and render again.
Do not edit files under `state/figures/` or `_output/`; they are rebuilt.
