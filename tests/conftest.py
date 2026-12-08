"""Shared fixtures."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from tests.fixtures.figures import HookRun, Paper, ScreenshotSpy
from tests.fixtures.niederer import assert_case_present

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def figure_build():
    """The module the Quarto pre-render hook runs."""
    from fourdpapers.figures import build

    return build


@pytest.fixture(scope="session")
def project_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def niederer_case() -> Path:
    """The committed example .vtk.series. Fails if absent."""
    return assert_case_present()


@pytest.fixture(scope="session")
def niederer_sim(niederer_case):
    """The committed example, open for the whole session with every step kept."""
    from fourdpapers.readers import open_dataset

    return open_dataset(niederer_case, cache_size=None)


_PROJECT_ENV = (
    "QUARTO_PROJECT_DIR", "PROJECT_ROOT", "QUARTO_PROJECT_INPUT_FILES", "QUARTO_DOCUMENT_PATH",
    "QUARTO_NO_EXECUTE", "FOURD_IGNORE_UI_STATE", "FOURD_APP_MODE", "FOURD_PAPER_VIEW",
)


@pytest.fixture
def paper(tmp_path, monkeypatch, figure_build, capsys) -> Paper:
    """An empty paper project in a temp directory, with the hook pointed at it.

    Nothing a test renders can land in the repository's own state/ or .cache/.
    """
    for name in _PROJECT_ENV:
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "paper"
    root.mkdir()
    monkeypatch.setenv("QUARTO_PROJECT_DIR", str(root))

    def run() -> HookRun:
        capsys.readouterr()
        code = 0
        try:
            figure_build.main()
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        captured = capsys.readouterr()
        return HookRun(code=code, log=captured.err, stdout=captured.out)

    return Paper(root=root, run=run)


@pytest.fixture
def screenshots(monkeypatch) -> ScreenshotSpy:
    """Records what every PyVista plotter holds at the moment it is rendered to an image."""
    spy = ScreenshotSpy()
    spy.install(monkeypatch)
    return spy


@pytest.fixture(scope="session")
def node_bin() -> str:
    """Node.js, used to execute the JavaScript the generators build as strings."""
    candidates = [os.environ.get("NODE_BIN"), shutil.which("node"), shutil.which("nodejs"),
                  "/opt/homebrew/opt/node@24/bin/node", "/opt/homebrew/bin/node", "/usr/local/bin/node"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise AssertionError(
        "Node.js is required to test the generated figure JavaScript: install it or set NODE_BIN"
    )
