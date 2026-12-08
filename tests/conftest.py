"""Shared fixtures."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

from tests.fixtures.figures import HookRun, Paper, ScreenshotSpy
from tests.fixtures.niederer import assert_case_present

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = REPO_ROOT / "_extensions" / "4dpaper" / "4dpaper.py"


@pytest.fixture(scope="session")
def fourdpaper_hook():
    """The Quarto pre-render hook, loaded by path.

    This is the ONE legitimate importlib load in the suite. The hook is a
    script whose module name would be `4dpaper` — not a valid Python
    identifier — so it cannot be imported by name however the package is
    laid out. Every other module is a normal import.
    """
    spec = importlib.util.spec_from_file_location("fourdpaper_hook", HOOK_PATH)
    assert spec and spec.loader, f"cannot load {HOOK_PATH}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def project_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def niederer_case() -> Path:
    """The committed example .vtk.series. Fails if absent."""
    return assert_case_present()


@pytest.fixture(scope="session")
def niederer_sim(niederer_case):
    from scripts.data_loader import SimulationData
    return SimulationData(str(niederer_case)).load()


_PROJECT_ENV = (
    "QUARTO_PROJECT_DIR", "PROJECT_ROOT", "QUARTO_PROJECT_INPUT_FILES", "QUARTO_DOCUMENT_PATH",
    "QUARTO_NO_EXECUTE", "FOURD_IGNORE_UI_STATE", "FOURD_APP_MODE", "FOURD_PAPER_VIEW",
)


@pytest.fixture
def paper(tmp_path, monkeypatch, fourdpaper_hook, capsys) -> Paper:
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
            fourdpaper_hook.main()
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
