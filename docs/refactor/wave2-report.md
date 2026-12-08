# Wave 2: what was done, what was verified, what is open

2026-12-08, branch `refactor/agent-ready-core`, the commits after `1861f21`.
Nothing is pushed. `wave1-handoff.md` section 8 ("nothing has been
implemented") describes the state before this work; this file supersedes it.

## Order of work

1. Independent review of wave 1: `wave1-review.md` (findings, fixes, what is
   left and why) and `wave1-review-notes/` (raw reports and reproductions).
2. The wave 1 gaps that blocked wave 2 (handoff section 7).
3. Wave 2: library move, CLI, documentation.

## Handoff section 7, item by item

| Gap | State |
|---|---|
| Docker image never built | Built. Two first-run defects fixed: apt failures on a flaky mirror (retries) and no Jupyter kernel (`ipykernel`). `tests/e2e/smoke_deployment.sh` passes against the final image. |
| Python 3.11 never executed | Full suite run on 3.11 inside the image: 1355 passed; the 21 browser tests pass there too (headless Chromium, no GPU). It found that the image resolved plotly 7, which broke every `4d-graph`: plotly is now pinned. |
| CI workflows | Node, LaTeX and a browser installed; Quarto pinned to the image's version (tested); deployment smoke test in the image job; Pages build publishes on loopback and renders with the CLI; ruff enforced; mypy reported (58 findings, not enforced). Not run on GitHub: nothing is pushed. |
| Signed twice | Gone: the server signs once, the render hook has no key. |
| `FOURD_STRICT_STATIC_EXPORT` | No longer set. |
| `compile_plugin.py` own scanner | It had none left; the remote-source scan in `publish/validate.py` is a different job (URLs, not figures) and stays. |
| Two colour-range implementations | One: `resolve_view` takes ranges from `Dataset.field_range`. |
| Figure cache misses `.series` member edits | Fixed (review finding 7). |
| Export to HTML not self-contained | Fixed (`--embed-resources`, validator). |
| `index.html` served stale | `Cache-Control: no-cache`. |
| Container runs as root unless `FOURD_DROP_PRIVILEGES=1` | Unchanged; the production example sets it. |
| PLY properties dropped, `@fig-x` cross-references, `_FOURD_GRID_TEST`, pyvista shutdown tracebacks, `validate.py` placeholder markers | Not done. |

## Wave 2

**Library move** (`f28c4cb`, structure only, figures byte-identical):
`fourdpapers/figures/` holds figure generation; `fourdpapers/signing.py`,
`fourdpapers/publish/templates.py`; the extension keeps the Lua filter, assets
and four thin hook scripts at the paths `_quarto.yml` files name. The
`fourdpaper` import name and `scripts/data_loader.py` are gone; the figure
controls are `fourdpapers/figures/assets/figure-controls.js`. The library does
not import `dashboard` (tested).

**CLI** (`9be2b31`): `fourdpapers inspect | snapshot | init | validate | render
| state | serve`, JSON on stdout. `init` replaced the bash scaffolding of the
entrypoint. 36 tests run every command for real.

**Documentation** (`edf4f80`): `AGENTS.md` is the one agent reference;
`CLAUDE.md` points to it. README, deployment guide, CONTRIBUTING, CHANGELOG
(Unreleased), versions in `CITATION.cff` and `_extension.yml`, example docs.
Every command in them was run on this tree; the Docker commands against the
final image.

## The agent workflow, as run

On a copy of `examples/niederer`, host install:
`fourdpapers inspect .../niederer.vtk.series --all-steps` (8 steps, 5 fields
with ranges), `fourdpapers init`, `fourdpapers validate` (4 figures, no
errors), `fourdpapers render --to html` (26 MB, one file, 8 s),
`fourdpapers render --to pdf` (11 MB, 8 s), `fourdpapers snapshot --field Vm`
(900x600 PNG, looked at), `fourdpapers state set-camera`. In the container
through `docker compose exec`: the same `validate`, `render --to html`, `render
--to pdf`, with the graph figure built.

## Verification

- Local (Python 3.14, macOS), at `22e0832`: 1383 passed, 2 skipped (the two
  opt-in Quick Export browser tests); 49 JavaScript tests. Wave 1 ended at
  1169 passed.
- Python 3.11 in the image built from `22e0832` (file hashes checked against
  the commit): 1382 passed, 3 skipped (the two opt-in tests and one that needs a
  case-insensitive filesystem), browser tests included; 49 JavaScript tests.
- Docker, image built from `22e0832`: smoke test passes; `docker compose up`
  on the example validates, compiles, renders HTML and PDF; the production
  overlay refuses to start without a key (checked on the previous build).
- In Chrome: the HTML export and the dashboard were opened and used (fields,
  time, rotation, paper view, PDF export); see the commit `22e0832` for what
  that turned up and fixed.

## Open, for the owner

1. **Behaviour changes to approve**: `wave1-review.md` section 7 (colour
   ranges per source, v2 signatures, keyless refusal behind a proxy, secrets
   withheld from renders, preview library paths, unnumbered captionless
   figures in PDF).
2. **Review findings left open**: `wave1-review.md` section 3.
3. **Mypy**: 58 findings; most are PyVista's loose types, a few are real
   `None` handling.
4. **CI has not run on GitHub.** The workflow changes are tested locally only
   for their pieces (the smoke script, the Quarto pin, the publish spec).
5. **Real-world data**: no large OpenFOAM, Exodus, CGNS or EnSight case is in
   the suite.
6. **Repository hygiene**: untracked personal files in the root and the
   tracked `media/launch/` were left alone, as asked. Scripts in the root
   (`build_4dpaper.py`, `extract_*.py`, `master_refactor.py`, ...) are
   untracked and were not looked at.

## After the merge

PR #20 was merged on 2026-12-08 (`e2f9d86`) and released as 0.2.0. The open
items above, and the review's section 3, are tracked as GitHub issues #21 to
#39.
