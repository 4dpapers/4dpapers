# Browser tests

`test_dashboard.py` starts the real server (`serve.py`) on a temporary
workspace and drives the dashboard in a headless browser: open and edit files,
insert, compile a paper with a real vtk.js figure, rotate it, export.

They run with the rest of the suite and skip only when no browser can be
launched. Google Chrome is used if it is installed; otherwise Playwright's own
Chromium (`playwright install chromium`).

```bash
pip install -r requirements-e2e.txt
pytest tests/e2e/test_dashboard.py
```

The compile test renders a figure from `examples/niederer`, so it needs Quarto
and the Python rendering dependencies, and takes tens of seconds.

`test_quick_export.py` targets a running Quick Export container and is opt-in
(`FOURD_QUICK_URL`). `test_quick_preview_state.py` starts the server in Quick
Export mode on the Niederer series and checks that the export opens on the
camera, field and step chosen in the preview.

## Deployment Smoke

For the supported single-host Docker deployment path, run:

```bash
tests/e2e/smoke_deployment.sh
```

This script builds the image, boots the app with API-key auth and privilege
drop enabled, compiles HTML, exports PDF, and checks protected routes.
