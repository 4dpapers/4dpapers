# Changelog

## 0.3.0 — 2026-12-21

**Upgrading from 0.2.0:** multi-block datasets (Exodus blocks, CGNS zones,
EnSight parts, PVD parts, `.vtm`) now have fewer points, because blocks are
joined where they share nodes; see "Changed".

### Added

- `fourdpapers doctor` checks Python, Quarto (against the pinned 1.8.27),
  `lualatex`, Node, pyvista, vtk and off-screen rendering, and with
  `--project DIR` the project wiring `validate` checks. Each check has a
  status and, when not ok, a one-sentence fix; only errors make it exit 1.
- `--format text` on every command prints a short summary for people
  (`file:line: message` for `validate`, a field table for `inspect`, one line
  per check for `doctor`). JSON stays the default, also on a terminal.
- Every subcommand's `--help` ends with usage examples.
- A user guide under `docs/guide/`: getting started, shortcodes, data
  formats, saved views and troubleshooting. The shortcode attribute tables are
  generated from the parser.

### Changed

- Multi-block datasets are joined at the nodes their blocks share, so the
  faces between blocks no longer show (#22). The decision is made once per
  dataset: blocks are joined only if every step's point fields agree on every
  interface, otherwise no step is joined and both values are kept. The first
  read of a multi-block dataset reads every step once.

### Fixed

- Malformed data files no longer crash the interpreter inside VTK's readers:
  XDMF whose dimensions or topology do not match its data, EnSight cases with
  inconsistent time sections, binary PLY with lying list counts, legacy VTK
  and HDF5 files declaring more than they hold are refused with a
  `ReaderError` naming the problem (#21).
- A mesh that moves between steps now moves in the live figure, not only in
  the PDF and the video (#24).
- Narrow live figures (time-series frames, panel cells) get a colour bar with
  a few smaller labels instead of eight colliding ones, and the axes widget
  moves to the top so it no longer covers the bar's first label (#38).
- A decomposed OpenFOAM case reads exactly like its reconstruction, also at
  processor seams on fixed-value boundaries (#32). Tested on real OpenFOAM
  v2412 output now in the suite (#35).
- XDMF attributes the file leaves empty are left out instead of shown as
  uninitialised values.
- Quick Export: the exported HTML opens on the camera, field and step chosen
  in the preview, a reply that is not JSON is reported with its HTTP status,
  and a failed save leaves no temporary file in the output directory.

## 0.2.0 — 2026-12-08

A restructuring of the whole code base ("agent-ready core", PR #20), followed
by an independent review whose findings are fixed here. Details:
`docs/refactor/wave1-review.md` and `docs/refactor/wave2-report.md`. What is
still open is tracked as issues #21 to #39.

**Upgrading from 0.1.x:** see "Changed" below. In short: figure colours can
change; signatures are version 2; a server reachable from other machines needs
`FOURD_API_KEY`; run `fourdpapers init <paper>` on an existing paper so its
`_extensions` links to this installation.

### Added

- **`fourdpapers` command**, with JSON output, so the tool can be driven from
  a terminal or by an AI agent: `inspect` (what a dataset contains),
  `snapshot` (one PNG of a dataset, no paper needed), `init` (make a directory
  a workspace), `validate` (a paper's problems with file and line), `render`
  (HTML or PDF), `state` (saved cameras and selections), `serve`.
- Running without Docker: `pip install -e .`, `fourdpapers init`,
  `fourdpapers serve`.
- `fourdpapers.readers`: one `open_dataset()` for every format, reading steps
  on demand with a bounded cache. New: `.vti`, `.vtr`, `.vts`, `.vtm` and the
  parallel XML kinds as single files and as series members.
- `FOURD_IGNORE_UI_STATE=1` renders the field and time written in the paper
  instead of the selection last saved from the browser.
- Uploads that would overwrite data answer 409 and accept `"replace": true`.

### Changed

- **Colours.** A field has one colour range per data source: the range of the
  data over the figure's steps, as `fourdpapers inspect` reports it. Frames of
  a time series and cells of a panel now share a scale. Existing figures can
  change colour, in HTML and in PDF.
- **A figure that cannot be generated fails the build** for every format,
  after the other figures were attempted.
- **Server.** Binds `127.0.0.1` by default; Docker Compose publishes on
  loopback. Without `FOURD_API_KEY` the server starts only when nothing but
  the local machine can reach it, and never when a proxy or public name is
  configured (`FOURD_ALLOW_INSECURE=1` overrides). Cross-origin and
  DNS-rebinding requests are refused on every route.
- **API.** Errors are `{"error": ...}`. `/api/compile` takes
  `format: interactive|paperview`; `/api/export` takes `format: pdf|html`; a
  document that fails to build is 422; `/api/verify` takes the HTML as the
  request body. Removed: `/api/sync`, `/color/<id>`, `/api/shortcuts/check`,
  `/api/shortcuts/resolve`.
- **HTML export is one self-contained file.** It used to link a directory of
  scripts and styles that did not travel with it.
- **Signatures are version 2** and cover the key id and date as well as the
  document. Documents signed by 0.1.4 and earlier still verify; a 0.1.4
  verifier does not recognise new signatures.
- The server's API key, the AI provider keys and the signing key are no
  longer in the environment of rendered documents.
- The figure cache notices changes in files behind an index (series members,
  an OpenFOAM case, XDMF data) and in saved cameras.
- Decomposed OpenFOAM cases are read in place, with no temporary copy.
- `4d-graph` embeds plotly.js and opens offline.
- Python code moved from `_extensions/4dpaper/` into the `fourdpapers`
  package. The hook paths named in `_quarto.yml` files are unchanged. A
  project must link to the installation's extension rather than hold a copy
  (`fourdpapers init` does this).
- The image ships a pinned Quarto (1.8.27).

### Fixed

- Signed HTML could be altered, and its signer and date rewritten, without
  `/api/verify` noticing.
- A keyless server could start behind the production proxy overlay.
- Hidden files copied into `_output/` by a document's `resources:` were served.
- Building the paper view stripped the styles off the interactive preview.
- `4d-video` did not render at all; then, fixed, it froze a moving mesh.
- A decimated figure showed wrong colours when the mesh changed size between
  steps.
- Decomposed OpenFOAM point values were wrong along processor boundaries.
- A `4d-panel` without `camera="sync"` crashed the filter; `4d-graph` frames
  were 29px tall; a captionless figure printed a lone "Figure N" in the PDF.
  A figure with no caption of its own is now centred in the PDF without
  floating, so it can sit inside a Quarto figure div that carries the caption
  (`::: {#fig-x}`); give the caption on the shortcode or on the div, not both.
- Closing an editor tab could save the wrong file; error text was inserted as
  HTML; several upload and export requests answered 500.
- The image could not compile a paper that declares `jupyter: python3`.
- Narrow live figures (time-series frames, panel cells) cropped the scene on
  both sides; they now keep its whole width in view.
- A colour bar printed rounding noise as its bound (`-1.96e-15`); bounds that
  are noise at zero are shown as 0.
- A downloaded paper said "Saving camera" / "Camera synced" when a figure was
  rotated, although nothing is saved there.
- The dashboard logged a 404 for `favicon.ico` on every load.

### Removed

- The `4d-pvsm` shortcode, the Panel launcher, live file sync over WebSocket,
  the colour-preview endpoints, and the `fourdpaper` and `scripts.data_loader`
  import names.

## 0.1.4 — 2026-09-15

Patch release. Fixes a defect in 0.1.3 that could put placeholder text into a
published paper.

### Fixed

- Abort a PDF render when a figure cannot be generated. `run_quarto_render`
  armed `FOURD_STRICT_STATIC_EXPORT` for the paperview profile but not for
  native PDF, so a failed figure only produced a warning and the render
  continued. The LaTeX branch of `shortcodes.lua` then emitted
  `[Figure <id> — run 'Export PDF' ...]` as body text, and nothing on the PDF
  path checks `_PLACEHOLDER_MARKERS` — so the export succeeded with that
  sentence printed where the figure belonged.

## 0.1.3 — 2026-09-15

Feature release: native LaTeX PDF export, two grid shortcodes, live file sync,
and named HTML export templates. Also repairs a build break that had made 0.1.2
unreproducible, and restores the offline-export guarantee that the move to
LaTeX had quietly dropped.

- Export PDFs through Quarto's native LaTeX renderer instead of WeasyPrint, and
  add the texlive toolchain to the image. Removes the WeasyPrint dependency
  entirely.
- Add the `4d-subimages` and `4d-graph-panel` grid shortcodes.
- Add live file sync: file changes push to dashboard clients over a WebSocket.
- Add four named HTML export templates (academic, modern, compact, preprint)
  with an optional list-of-figures index. Their fonts are vendored locally, so
  they do not reintroduce the CDN dependency removed in 0.1.2.
- Fingerprint asset URLs after render, and let code blocks break across PDF
  pages.

### Fixed

- Pin `weasyprint` (since removed): the requirement was unpinned, so the 70.0
  release removed an API the export path used and CI began failing with no code
  change. 0.1.2 could no longer be rebuilt from source.
- Keep PDF export offline. Moving to Quarto's native renderer dropped both
  guards the WeasyPrint path had — pandoc fetches remote images during
  `--to pdf`, and when it cannot reach them the author saw a pandoc Lua
  traceback instead of a message naming the asset. Remote references are now
  refused before Quarto runs, following `{{< include >}}` directives, and
  covering Markdown, HTML, CSS `url()`, bare `@import`, and raw passthrough
  blocks. `FOURD_PDF_ALLOW_REMOTE=1` opts in.
- Stop grid layouts from hiding subfigures. An explicit `layout="COLSxROWS"`
  was used verbatim regardless of how many sources were supplied, and the
  fixed-height container clipped the overflow, so `4d-graph-panel` with six
  sources in a `2x2` layout silently dropped two figures from the paper.
- Reject cross-site WebSocket handshakes on the file-sync endpoint. Because
  local-dev mode sets no API key, any site the user visited could otherwise
  open a socket and read every file they edited.
- Escape figure captions in the generated list-of-figures. Entities were
  decoded and reinserted unescaped, so a caption written `&lt;script&gt;`
  became live markup in the exported document.
- Start the file-system watcher explicitly rather than at import, so importing
  the module no longer spawns a recursive watcher on the project root.

### Internal

- First test coverage for `sync_plugin` (0% → 71%) and `export_templates`
  (0% → 77%). Suite: 472 passing, overall coverage 48% → 51%.
- Give the release workflow the same environment as the PR workflow. It
  installed no Quarto, so it ran a weaker suite (15 skipped against 11) than
  the gate on pull requests — four export tests silently skipped in the
  workflow that guards the published image.
- Discover Quarto project templates via git in tests rather than hardcoding
  paths, two of which pointed into a gitignored directory and so could only
  pass on one machine.
- Remove the dead WeasyPrint URL fetcher, which had no production callers but
  four tests keeping a pinned dependency alive.

## 0.1.2 — 2026-07-16

Offline-hardening patch: the dashboard UI and PDF export now work with no
network access, which the first public build did not.

- Vendor every dashboard browser dependency — Tailwind, CodeMirror, the Phosphor
  icon font, and the Outfit / JetBrains Mono web fonts — instead of loading them
  from CDNs, so the editor renders correctly in air-gapped and egress-restricted
  containers. Drop the unused MathJax and polyfill.io includes.
- Make PDF export network-free: WeasyPrint no longer fetches remote assets by URL
  (set `FOURD_PDF_ALLOW_REMOTE=1` to opt back in), so a paper referencing an
  unreachable host can no longer hang the export silently. Shorten the render
  backstop timeout from 900s to 180s.
- Add real HTML-compile, standalone-HTML-export, and PDF-export regression tests
  that exercise the actual Quarto + WeasyPrint pipeline, plus an offline-assets
  guard, and run Quarto in CI so they execute on every pull request.

## 0.1.1 — 2026-07-15

Launch-hardening patch for the first public announcement.

- Replace the legacy writable-workspace Quick Export launcher with an opt-in
  isolated mode: read-only source, disposable workspace, and HTML-only output.
- Add `meshio` to the official image for the documented mesh readers.
- Render AI replies and workspace-controlled filenames as text to prevent
  same-origin HTML injection.
- Add a documentation link and AI data-handling notice to the dashboard.
- Add release test gating to the Docker publishing workflow.
- Replace the example-only Pages root with a responsive product landing page,
  embedded live figure, evidence-tiered format claims, and `/demo/` paper.
- Keep static papers interactive without calling dashboard-only camera and field
  persistence endpoints.
- Add security, support, contribution, citation, issue, and pull-request files.

## 0.1.0 — 2026-07-08

Initial tagged Docker release and Quarto-based interactive paper workflow.
