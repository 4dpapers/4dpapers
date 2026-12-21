"""Fixtures for browser tests: a real server on a throwaway workspace, and a browser."""
from __future__ import annotations

import contextlib
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
NIEDERER = REPO / "examples" / "niederer" / "data" / "niederer"

MAIN_QMD = """---
title: "Smoke paper"
format: html
---

## Figure

{{< 4d-image id="fig-slab" src="data/niederer/niederer.vtk.series" field="Vm" time="last" caption="Slab <b>caption</b>" >}}

{{< include sections/intro.qmd >}}
"""

INTRO_QMD = """## Intro

Intro text.
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def workspace(tmp_path_factory) -> Path:
    """A paper workspace laid out the way the container entrypoint prepares one."""
    root = tmp_path_factory.mktemp("workspace")
    for name in ("_quarto.yml", "_quarto-apphtml.yml", "_quarto-paperview.yml"):
        shutil.copy(REPO / name, root / name)
    (root / "_extensions").symlink_to(REPO / "_extensions")
    (root / "scripts").symlink_to(REPO / "scripts")
    shutil.copytree(NIEDERER, root / "data" / "niederer")
    (root / "sections").mkdir()
    (root / "main.qmd").write_text(MAIN_QMD)
    (root / "sections" / "intro.qmd").write_text(INTRO_QMD)
    return root


@contextlib.contextmanager
def serving(workspace: Path, **environment: str):
    """Run the real server on `workspace` and yield its base URL."""
    port = _free_port()
    env = {
        **os.environ,
        "PROJECT_ROOT": str(workspace),
        "FOURD_BIND_ADDRESS": "127.0.0.1",
        "FOURD_BUILD_RATE_PER_MINUTE": "1000",
        "PYTHONDONTWRITEBYTECODE": "1",
        **environment,
    }
    env.pop("FOURD_API_KEY", None)
    log_path = workspace.parent / "server.log"
    with open(log_path, "w") as log:
        process = subprocess.Popen(
            [sys.executable, str(REPO / "serve.py"), "--port", str(port)],
            cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60
        while True:
            if process.poll() is not None:
                raise RuntimeError(f"server exited during startup:\n{log_path.read_text()}")
            try:
                # 503 means "up but degraded" (for instance Quarto missing): still up.
                urllib.request.urlopen(f"{base}/api/health", timeout=2)
                break
            except urllib.error.HTTPError:
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise RuntimeError(f"server did not start:\n{log_path.read_text()}")
                time.sleep(0.2)
        yield base
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.fixture(scope="module")
def server(workspace) -> str:
    """Base URL of a dashboard server running on `workspace`."""
    with serving(workspace) as base:
        yield base


@pytest.fixture(scope="module")
def quick_workspace(tmp_path_factory) -> Path:
    """A Quick Export workspace: initialised as the entrypoint does, the series staged under source/."""
    root = tmp_path_factory.mktemp("quick-workspace")
    subprocess.run(
        [sys.executable, "-m", "fourdpapers", "init", str(root), "--no-starter"],
        cwd=REPO, check=True, capture_output=True,
    )
    shutil.copytree(NIEDERER, root / "source")
    return root


@pytest.fixture(scope="module")
def quick_server(quick_workspace, tmp_path_factory) -> str:
    """Base URL of a server in Quick Export mode on the staged series."""
    with serving(
        quick_workspace,
        FOURD_QUICK_TARGET=str(quick_workspace / "source" / "niederer.vtk.series"),
        FOURD_QUICK_OUTPUT=str(tmp_path_factory.mktemp("quick-retained")),
    ) as base:
        yield base


# Module scope, not session: Playwright's sync API keeps an asyncio loop
# running for as long as it is open, and tests elsewhere in the suite that
# start their own loop hang until it is closed.
@pytest.fixture(scope="module")
def browser():
    """Chrome if it is installed, else Playwright's own Chromium; skipped when neither starts."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        failures = []
        for options in ({"channel": "chrome"}, {}):
            try:
                instance = playwright.chromium.launch(headless=True, **options)
            except Exception as exc:  # launch errors are plain playwright Errors
                failures.append(str(exc).splitlines()[0])
                continue
            try:
                yield instance
            finally:
                instance.close()
            return
        pytest.skip("no browser could be launched: " + " | ".join(failures))


@pytest.fixture
def page(browser, server):
    """A fresh dashboard page. Fails the test if the page raised an uncaught error."""
    context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(server + "/", wait_until="load")
    page.locator(".file-tree-item.file", has_text="main.qmd").wait_for()
    try:
        yield page
    finally:
        context.close()
    assert errors == [], f"uncaught page errors: {errors}"
