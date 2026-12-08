"""Run ``quarto render`` for one paper."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from fourdpapers.project import Project

RENDER_TIMEOUT_S = 1800

# Install locations that a service or GUI-launched process often lacks on PATH.
_EXTRA_QUARTO_DIRS = ("/opt/quarto/bin", "/Applications/quarto/bin", "/usr/local/bin", "/opt/homebrew/bin")


def _search_path() -> str:
    parts = [part for part in os.environ.get("PATH", "").split(os.pathsep) if part]
    parts += [extra for extra in _EXTRA_QUARTO_DIRS if extra not in parts]
    return os.pathsep.join(parts)


def find_quarto() -> str | None:
    return shutil.which("quarto", path=_search_path())


def render_environment(project: Project, extra: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    # Hooks and executable cells must run under the interpreter that has this
    # package installed, whatever `python3` resolves to on the caller's PATH.
    interpreter_dir = str(Path(sys.executable).parent)
    env["PATH"] = os.pathsep.join([interpreter_dir, _search_path()])
    env["QUARTO_PYTHON"] = sys.executable
    env["PROJECT_ROOT"] = str(project.root)
    env.update(extra)
    return env


def clear_stale_render_state(project: Project, qmd: Path) -> None:
    """Remove Quarto scratch state that has broken re-renders on bind mounts.

    A stale ``<stem>_files`` directory has deadlocked Quarto's ensureDirSync,
    and ``.quarto/project-cache`` becomes an unreadable "readonly database"
    after renders by different users. Both are regenerated on demand.
    """
    for stale in (
        qmd.parent / f"{qmd.stem}_files",
        project.output_dir / f"{qmd.stem}_files",
        project.root / ".quarto" / "project-cache",
    ):
        shutil.rmtree(stale, ignore_errors=True)


def run_quarto(
    project: Project,
    qmd: Path,
    arguments: list[str],
    env_overrides: dict[str, str],
    log: list[str],
    *,
    timeout: float = RENDER_TIMEOUT_S,
) -> int:
    """Run ``quarto render <qmd> <arguments>``, appending output lines to ``log``
    as they arrive. Returns the exit code (127 when Quarto is not installed)."""
    quarto = find_quarto()
    if quarto is None:
        log.append("quarto executable not found; install Quarto (https://quarto.org/docs/get-started/)")
        return 127

    process = subprocess.Popen(
        [quarto, "render", str(qmd), *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=str(qmd.parent),
        env=render_environment(project, env_overrides),
    )

    def pump() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            log.append(line.rstrip("\n"))

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        reader.join(timeout=5)
        log.append(f"quarto render timed out after {timeout:.0f} seconds")
        return 124
    reader.join()
    return process.returncode
