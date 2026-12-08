# Independent review of wave 1

Reviewed 2026-12-08 on branch `refactor/agent-ready-core`, commits
`678094d..1861f21` (base `c619fc2`). The reviewers did not write wave 1. Each
was given the code and the author's claims and told to break them. Their raw
reports, with reproduction scripts, are in `wave1-review-notes/`.

**Verdict.** Wave 1 is a sound base for wave 2, but it was not as finished as
its handoff says. The architecture holds: the readers package, the single
`resolve_view`, the gate, `publish()` and the split frontend all survived
attack on their central claims. Around them the review confirmed 50 defects,
three of which matter to anyone deploying or publishing with this code (a
forgeable signature, secrets readable through a render, a keyless server
behind the production proxy). 38 are fixed on this branch, each with a test
that executes the defect. 12 are left, listed in section 3 with the reason.

## 1. How the review was run

| Area | Reviewer | State of the report |
|---|---|---|
| Server gate (`dashboard/http.py`, `settings.py`, file policy) | Fable subagent | complete |
| Publish, signing, uploads, chat, Docker files | Fable subagent | stopped at a usage limit; checkpoint covers publish, signing and uploads. Chat and Docker files were not read by it |
| Readers, decomposed OpenFOAM | Fable subagent | stopped at a usage limit; checkpoint covers everything but `field_range` edge cases |
| Deleted tests | Fable subagent | stopped at a usage limit; classification table complete, verification of the "lost" list partial |
| Render pipeline (`resolve_view`, cache, parser) | Fable subagent, finished by a Sonnet subagent from its transcript and scripts | complete |
| Frontend split, Lua filter, relay | Fable subagent, finished by a Sonnet subagent from its transcript and scripts | complete |

The lead re-ran the suite on the untouched wave 1 tree (1169 passed, 2
skipped, as the handoff says), rendered a copy of `examples/niederer` to all
four formats through `publish()`, and checked each fix both ways where the old
code could be run: the new test fails on the old code and passes on the new.

Not reviewed by anyone: the AI chat request shapes against real providers, the
Quick Export handlers at runtime, Windows path aliases (8.3 names, ADS), and
the dashboard in API-key mode in a real browser.

## 2. Findings that were fixed

Severity is the reviewer's, adjusted where the lead disagreed (noted).

### Critical and high

| # | Finding | Where | Fix (commit) |
|---|---|---|---|
| 1 | **Signed HTML could be forged.** Only the document text was signed and the signature comment was parsed leniently. Markup placed inside the comment ran in a browser (a comment ends at the first `-->`), key id and date could be rewritten, and `/api/verify` still answered valid. | `dashboard/document_signing.py` | Version 2 signatures cover every field; verification accepts only the canonical block with nothing after it; v1 documents still verify with key id and date reported as unverified (`f4d9085`) |
| 2 | **Server secrets readable by any client that may compile.** Quarto ran with the server's whole environment, so `{{< env ANTHROPIC_API_KEY >}}` in a posted `.qmd` printed the provider key, the server API key and the signing key path into `/output/`. | `fourdpapers/publish/quarto.py` | Those variables are withheld from the render; signing moved into `publish()` (`94cf236`) |
| 3 | **Keyless server started behind the production proxy.** The app trusted `FOURD_PUBLISH` to mean "loopback only", and the Caddy overlay always passed a loopback spec, so a blank `FOURD_API_KEY` left every route open to the internet. | `dashboard/settings.py`, `docker-compose.prod.yml` | Keyless is refused when a proxy or public name is configured; the spec is parsed strictly; the overlay clears it (`bc423ed`) |
| 4 | **Building one format broke another that was on screen.** Quarto replaces the shared `<stem>_files` directory on every render: a paper view stripped the interactive preview of its scripts and styles, and the reverse. | `fourdpapers/publish/pipeline.py` | Each previewed page keeps its own library directory (`94cf236`) |
| 5 | **`4d-video` froze a moving mesh** at the geometry of the step shown on load (regression against `main`). | `lib/render.py` | Each frame is drawn on its own step's surface (`90ea978`) |
| 6 | **Wrong colours on a decimated surface** when a later step has another point count: values were read at unrelated points, off by the full range. | `lib/view.py` | The point-id map is used only for a surface of the size it was built from (`90ea978`) |
| 7 | **The figure cache missed changes behind an index**: a rewritten `.series` or PVD member, a new OpenFOAM time directory, XDMF heavy data, a source replaced by an older file, a deleted camera. | `4dpaper.py`, `lib/utils.py` | The fingerprint covers every file behind a source and the saved cameras (`90ea978`) |
| 8 | **A failed build passed for a finished one.** A panel that failed half way had replaced its first cell; reverting the shortcode made the old fingerprint match. | `4dpaper.py` | The fingerprint record is removed before a build starts (`90ea978`) |
| 9 | **PVD and `.series` members other than `.vtu/.vtp/.vtk` no longer loaded** (`.pvtu`, `.vts`, `.vti`, `.vtr`, `.vtm`): regression against `main`. | `fourdpapers/readers/static.py` | see section 4 |
| 10 | **`4d-graph` frames were 29px tall** in the preview and the HTML export: the Lua filter took the first `height:<n>px` in the figure file, which for a graph is a rule of plotly's stylesheet. | `shortcodes.lua` | The filter no longer reads a height from the file (`90ea978`) |
| 11 | **Unbounded memory per figure**: the render pipeline opened every dataset with an unbounded cache (40 steps of 89k points: 195 MB to 548 MB). The readers' bounded cache was never used by its only caller. | `lib/view.py`, `scripts/data_loader.py` | Sessions use the reader directly with its default cache (`90ea978`) |

### Medium

| # | Finding | Fix |
|---|---|---|
| 12 | `/output/` and `/state/figures/` applied no file policy and followed symlinks: a document's `resources:` copied `.env`, keys and `_shortcuts.yml` into `/output/`, where they were served. | Static routes check the policy and refuse links leaving the directory (`bc423ed`) |
| 13 | The gate ran only after the whole request body was buffered: four unauthenticated 90 MB posts took the server from 45 MB to 492 MB. | Bodies are streamed; the gate runs on the request head (`bc423ed`) |
| 14 | `make_app` checked that handlers inherit from `Gate`, not that they run it. A handler overriding `prepare` was open and still listed as needing the key. | The gate runs in `Gate.prepare`; `make_app` refuses an override (`bc423ed`) |
| 15 | The standalone HTML export linked twelve files under `main_files/libs/` (known gap in the handoff). | Rendered with `--embed-resources`; the validator rejects local links (`94cf236`) |
| 16 | A paper setting `embed-resources: true` broke its own preview. | App-served figure references carry `data-external` (`94cf236`) |
| 17 | Frames of one `4d-timeseries`, and panel cells on one source, got different colour ranges under a single colour bar. | One range per source and field, from the reader, over every candidate step (`90ea978`) |
| 18 | A cached figure whose source file is absent failed the render (regression: a paper checked out without its data no longer built). | The earlier figure is kept, with a warning (`90ea978`) |
| 19 | A saved field the data no longer has turned a valid figure grey with exit 0; a saved `null` became the field `"None"`. | Falls back to the shortcode's field with a warning (`90ea978`) |
| 20 | A resent upload that broke off deleted the completed copy; `/upload/finish` during an upload installed a truncated file. | Temporary name and rename; finish answers 409 while files are arriving (`45ea905`) |
| 21 | Graph simplification dropped the markers of small scatters, collapsed step lines and ignored log axes. | Skipped for small traces, non-linear shapes and log axes (`90ea978`) |
| 22 | A captionless figure printed a lone "Figure N" in the PDF. | No `\caption` for an empty caption (`90ea978`) |
| 23 | Outputs were signed twice, and every render re-signed every HTML in `_output/` (known gap). | Follows from finding 2: the hook has no key under `publish()` |

### Low (fixed)

Origin accepted any scheme and a path; malformed `Host` headers passed
`split_host`; uploads wrote through a symlink in `data/`; `X-Forwarded-For`
hops that are not addresses bought new rate-limit buckets, as did the
IPv4-mapped form and rotation inside one IPv6 /64; the key cookie was compared
percent-encoded, so keys with `+ / =` failed for previews; a broken
`_shortcuts.yml` leaked one of its lines in the 500; `TRACE /upload/file`
raised in `on_finish`; writing to a directory path, a folder named `*.foam`,
a file-and-folder upload path and a non-string template name were 500s;
`/api/compile/status` named the format differently from `/api/compile`;
`` `<!--` `` in inline code hid every later figure; `index.html` was served
without `Cache-Control: no-cache`; the route snapshot did not cover the Quick
Export routes; `FOURD_STRICT_STATIC_EXPORT` was set but read by nothing.

## 3. Findings left open

| Finding | Why it is left |
|---|---|
| Hostile data files can kill the interpreter inside VTK's own readers (XDMF with wrong dimensions, EnSight with a huge step count, binary PLY whose list counts lie, legacy VTK declaring 4e9 points). Wave 1 claimed these fail with `ReaderError`. | Not fixable in Python short of validating each format before VTK sees it. Data is read in the Quarto child process and the upload preview subprocess, so the server survives; the render fails with a signal instead of a message. Belongs with a decision on parsing untrusted uploads in a sandboxed child. |
| Multi-block Exodus, CGNS zones and PVD parts keep duplicate nodes on block interfaces, so interface faces appear in the surface. | Pre-dates wave 1. Merging coincident points changes point counts for every multi-block dataset and needs its own change. |
| XDMF `Format="Binary"` items and EnSight `.case` members are not confined to the dataset directory. | Low risk (reads a mesh file the server user can already read); needs a parser per format. |
| The interactive figure animates values on fixed geometry: a mesh that moves between steps is static in HTML (the video and PNG are right). | Design limit of embedding one scene; documented, not a regression. |
| The timeline can lack the final step when a requested field is missing there (handoff claimed "always"). | Intended: a step without the field cannot be shown. The claim was wrong, not the code. |
| Parser: shortcodes in YAML front matter, `<script>` blocks and indented code count as figures; several id clashes are not diagnosed (`a-b` against `a_b`, a sub-figure id equal to its panel id). | Low; each needs a rule agreed first. The CLI `validate` reports duplicate ids. |
| Relay accepts a `fig_id` other than the sending frame's own and does not compare `event.origin`; its panel registry and the file tree are plain objects (ids such as `constructor` break them). | Low. Only frames the page embedded itself can send; fixing means deriving the id from the frame, which changes panel camera sync. |
| Config write protection covers `_quarto*.yml` and `_extension.yml` only (`_metadata.yml`, `_brand.yml`, `.js` filters are writable). | By design the API key is a shell-equivalent credential; the refusal is a guard against accidents, not a boundary. Documented as such. |
| `POST /api/shortcuts` registers any existing absolute path; no throttle on 401s; no quota per upload id; `install_case` copies on the IO loop. | Design choices or hardening, none a regression. |
| `.env.production.example` trusts all of RFC 1918 as proxies. | Left as shipped; the comment should recommend the proxy's own address. Docs item. |
| Captions are now HTML-escaped, so markup in a caption shows as text. | Deliberate in wave 1 (it closed an injection); needs the owner's call on whether captions may carry inline markup. |
| `code_fingerprint` does not cover the readers or the pyvista/vtk versions. | Updated with the move of figure generation in wave 2. |

## 4. Readers

Fixed in one commit, by a Sonnet subagent under the lead's review, with 78 new
tests (`wave1-review-notes/readers-fixes.md` has the per-item log):

- Finding 9 above: every VTK XML kind is again usable as a series or PVD
  member, and as a single file.
- **Decomposed OpenFOAM point data was wrong at processor seams**, by up to
  37.5% of the field range (geometry and cell data were right). Each
  processor interpolated cells to points on its own, treating the processor
  boundary as a wall. Seam points are now recomputed from the merged cells and
  equal the serial read to 1e-9 on the test cases. One residue: a seam point
  that also lies on a fixed-value boundary patch gets the plain cell average
  where a serial read uses the patch value (29 of 125 points on the 4x4x4
  staircase case with fixed-value walls). Closing it means reading the patch
  blocks and reproducing the reader's rules for each patch type.
- A case holding both layouts is read reconstructed when the top level has at
  least as many times; collated `processorsN/` data is refused with a pointer
  to `reconstructPar`; a processor missing a time directory or a field makes
  that step an error instead of a step with missing arrays.
- Out-of-range connectivity is rejected at load in every format; it used to
  crash the interpreter during surface extraction.
- A mesh handed to a caller is its own copy; editing one step no longer moved
  the others.
- `.series` nesting and overflow errors, dotfiles in directory series, decimal
  ordering, PVD absolute paths and namespaces.

## 5. Deleted tests

About 420 test functions were removed or rewritten. The audit classified them
(table in `wave1-review-notes/tests.md`): most were covered by new black-box
tests or were vacuous (assertions on source text, mock-only). About 25 real
behaviours lost their only guard. None of the ones checked had regressed
except the two render regressions above (findings 5 and 18), which no old test
had caught either. Tests were added for the guards that mattered: key-material
suffixes, the `FOURD_PDF_ALLOW_REMOTE` opt-in, clearing stale Quarto state,
and the cache rules.

Two behaviour changes had no test either way and are now pinned: any figure
failure exits 1 for every format (the old interactive build tolerated one),
and a figure whose source is missing is kept if it was generated before.

## 6. What the review could not break

- **Gate.** Origin, Host, key and Content-Type checks on every route and
  method, including rebinding with a matching origin; path traversal, case
  variants and symlinks through the file API; upload path traversal.
- **Render.** HTML and PNG agree on step and colour range in 24 cases
  (vectors, cell data, fields absent at some steps, NaN, out-of-range time,
  stride, decimation). `FOURD_IGNORE_UI_STATE` behaves as described. A bad
  figure fails the render after the good ones are built. No spurious rebuilds.
- **Readers.** Decomposed OpenFOAM geometry, cell values, surface and volume
  equal the serial read; nothing is written to disk; memory and file handles
  stay flat over repeated passes; the hand-built CGNS and Exodus fixtures are
  accepted by `cgnscheck` and `ncdump`.
- **Frontend.** No function, id, handler or request shape was lost in the
  split; a full browser run (open, edit, save, compile, switch view, export
  PDF and HTML) raised no page error; hostile file names and chat output
  render as text; synced panels follow each other's camera; `4d-video` plays.
- **Publish.** A failed build never leaves a stale output; concurrent builds
  serialise with separate logs; `publish()` runs with no server.

## 7. Behaviour changes made by the fixes

These go beyond restoring what wave 1 intended and need the owner's eye:

1. Colour ranges are the whole dataset's (as `Dataset.field_range` reports),
   not the displayed surface's, and span every `stride`-th step. Colours of
   existing figures can shift.
2. New signatures are version 2. A verifier from 0.1.4 or earlier does not
   recognise them.
3. A keyless server with `FOURD_ALLOWED_ORIGIN`, `FOURD_ALLOWED_HOSTS` or
   `FOURD_TRUSTED_PROXIES` set refuses to start without `FOURD_ALLOW_INSECURE=1`.
4. Provider keys and the signing key are not in the environment of rendered
   documents; a paper whose own code needs one must be given it another way.
5. Preview libraries live in `_output/<page>.html_files/`.
6. A captionless figure in a PDF is an unnumbered float with no label.
