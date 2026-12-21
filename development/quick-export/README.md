# Isolated Quick Export

Quick Export turns one supported simulation file or OpenFOAM case into an
interactive figure HTML and a self-contained document HTML without creating a
paper project beside the source data.

## How isolation works

The launcher creates a temporary host directory and mounts it as the writable
4Dpapers workspace. It mounts the directory that contains the target (the
target's parent) at `/workspace/source`, read-only.

The whole directory is mounted, not the single file, because readers open
companions beside the target: an XDMF file needs its HDF5 file, a `.series` or
`.pvd` index needs its step files, and a `.foam` marker needs its case
directory. Everything in that directory is visible inside the container, so a
file in `~/Downloads` exposes all of `~/Downloads`. Keep the data in a folder of
its own. When the target is itself a directory, its parent is mounted.

A dedicated output directory is the only persistent writable mount. Quick mode
generates no PNG and retains only:

- `fig-<name>.html` — the interactive figure used by the preview.
- `<title>-standalone.html` — the portable document with the figure embedded.

The browser also downloads the standalone document. Stopping the launcher
removes the container and temporary workspace, including QMD, Quarto cache,
state, media, and intermediate output.

The preview page loads the paper-side relay (`_extensions/4dpaper/assets/relay.js`,
served at `/quick-assets/relay.js`). It saves the camera, field and time step
chosen in the preview through `/camera/<id>` and `/field/<id>`, like a paper,
and the standalone document opens on them. Each page load starts from the
defaults: initialising the preview clears the figure's saved state.

Quick routes are opt-in. The server loads them only when
`FOURD_QUICK_TARGET` is set, so the normal dashboard continues to return 404
for `/quick.html` and `/api/quick-target`.

## Run it

Build the current image, then provide a supported file or `.foam` marker:

```bash
docker compose build
./development/quick-export/4d-quick.sh /path/to/result.vtu
```

By default, retained files go to `4dpapers-exports/` beside the source. Choose
another dedicated location with:

```bash
./development/quick-export/4d-quick.sh /path/to/case.foam \
  --output-dir /path/to/exports
```

Set `IMAGE=ghcr.io/4dpapers/4dpapers:<version>` to use a published image
instead of the local build. Use `--no-browser` for automation.

## How to verify

Unit tests, no Docker. They cover the launcher's syntax, the routes (absent in
the normal dashboard, present in Quick mode) and the retained files:

```bash
PYVISTA_OFF_SCREEN=true venv/bin/python -m pytest -q -p no:cacheprovider development/quick-export
```

Isolation smoke test, against a built image. It starts the launcher on
`HOST_PORT` (default 5013), renders the figure and the standalone document from
`tests/data/test_data.vtu`, and checks that the source file is unchanged, the
source mount is read-only, only the two HTML files are retained and the
temporary workspace is gone after shutdown:

```bash
docker compose build
IMAGE_TAG=4dpapers-local tests/e2e/smoke_quick_export.sh
```

Browser test, opt-in (`pip install -r requirements-e2e.txt`). Start the
launcher on a dataset that draws a canvas, then point the test at its page. It
waits for the preview canvas, exports with the title "Browser Quick audit" and
checks the download:

```bash
./development/quick-export/4d-quick.sh /path/to/result.vtu --no-browser \
  --output-dir /path/to/exports
FOURD_QUICK_URL=http://localhost:5007/quick.html \
  venv/bin/python -m pytest tests/e2e/test_quick_export.py
```

Add `FOURD_QUICK_STANDALONE=/path/to/exports/Browser-Quick-audit-standalone.html`
to also check that the retained document opens with a live canvas.

## Contents

- `4d-quick.sh` — isolated local launcher.
- `quick.html` — single-dataset interface.
- `backend_handlers.py` — opt-in page and API routes.
- `test_quick_export_launcher.py` — isolation and route regression checks.
