# Wave 1 independent review: INCOMPLETE (stopped by a usage limit, 2026-12-08)

This is a checkpoint, not the finished review. Nothing below has been ranked
across workstreams yet, and only one fix has been made.

## Verified by re-running

- Full suite on the wave 1 tree: 1169 passed, 2 skipped (matches the handoff).
- A copy of `examples/niederer` renders through `fourdpapers.publish.publish()`
  to all four formats (preview, standalone html, pdf, paperview).
- The Docker image builds (`4dpapers-local:wave1`) once apt is given retries;
  the first attempt failed on dropped connections to the Debian mirror. The
  deployment smoke test has NOT been run against it.
- Confirmed gap: the standalone HTML export links 12 files under
  `main_files/libs/` and is not self-contained.

## Reviewer reports (in `wave1-review-notes/`)

| Area | File | State |
|---|---|---|
| Server gate | `gate.md` | complete: 1 high, 3 medium, 9 low |
| Publish, upload, Docker files | `publish.md` | partial checkpoint |
| Readers / decomposed OpenFOAM | `readers.md` | partial checkpoint; the decomposed-case comparison was not reached |
| Deleted tests | `tests.md` | partial checkpoint |
| Render / `resolve_view` | none | stopped before it wrote anything |
| Frontend split and Lua filter | none | stopped before it wrote anything |

Partial checkpoints have not been read or verified by the lead.

## Fixed so far

- `index.html` is now served with `Cache-Control: no-cache` (handoff section 7),
  with a test.
- Dockerfile: apt retries.

## Not fixed: confirmed gate findings, highest first

1. Keyless start behind the production Caddy overlay (`FOURD_PUBLISH` is
   trusted; `dashboard/settings.py`).
2. `/output/` and `/state/figures/` serve hidden files and follow symlinks
   (`WorkspaceFileHandler` applies no file policy).
3. The gate runs only after the whole request body is buffered (memory DoS
   without a key).
4. `make_app` checks that handlers inherit from `Gate`, not that they gate.
5. Lows L1 to L9 in `gate.md`.

## Not started

Render and frontend reviews (must be re-run), steps 2 and 3 of the wave 2
brief (remaining section 7 gaps, the figures move, the CLI, the docs).
