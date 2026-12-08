# Contributing to 4Dpapers

Thank you for helping improve scientific publishing workflows.

## Before opening a change

Start with a Discussion for large features, new rendering architectures, or
new file-format promises. Small fixes and fixture-backed compatibility changes
can go directly to a pull request.

This repository is source-available under [LICENSE.md](LICENSE.md), not an
OSI-approved open-source license. By contributing, you agree that your
contribution can be distributed under the repository's current dual-license
model.

## Development checks

Use Python 3.11 or newer (the image and CI run 3.11). You also need
[Quarto](https://quarto.org) 1.8.27, Node, Lua 5.4 and, for the PDF tests,
`lualatex`. Install the package and the test dependencies, then run the suite
and the linter:

```bash
python3 -m venv venv
venv/bin/pip install -r requirements-e2e.txt
venv/bin/pip install -e .
PYVISTA_OFF_SCREEN=true venv/bin/python -m pytest -q -p no:cacheprovider
venv/bin/pip install ruff
venv/bin/ruff check fourdpapers dashboard
```

The browser tests use Google Chrome if it is installed, else Playwright's
Chromium (`venv/bin/python -m playwright install chromium`), and skip without
either. `tests/e2e/smoke_deployment.sh` builds the Docker image and checks a
deployment end to end.

Tests execute real code against real files: no assertions on source text and
no mock-only tests. A bug fix comes with a test that fails without it. Add a
small redistributable fixture when changing a format reader, and update the
format table in `AGENTS.md` only once the new path is tested.

After editing anything under `dashboard/static/`, refresh the asset stamps:

```bash
venv/bin/python tests/test_frontend_assets.py stamp
```

`AGENTS.md` is the reference for the layout of the code.

## Pull requests

Keep changes focused, document user-visible behavior, and include the commands
you ran. Do not commit API keys, unpublished papers, generated `_output/`
folders, or proprietary datasets.
