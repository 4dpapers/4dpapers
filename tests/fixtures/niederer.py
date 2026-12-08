"""Locators for the committed example case.

A real, redistributable 8-timestep VTK series under examples/niederer/.
Tests point here, never at an absolute path on one developer's machine.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
NIEDERER_DIR = REPO_ROOT / "examples" / "niederer" / "data" / "niederer"
NIEDERER_SERIES = NIEDERER_DIR / "niederer.vtk.series"

EXPECTED_STEPS = 8
EXPECTED_FIELDS = {"Jsi", "Vm", "activationTime", "externalStimulusCurrent", "ionicCurrent"}


def assert_case_present() -> Path:
    """Fail loudly if the committed fixture is missing.

    A missing fixture must fail, never skip — skipping is what let five
    tests sit unreachable for months.
    """
    if not NIEDERER_SERIES.is_file():
        raise AssertionError(
            f"committed example case missing at {NIEDERER_SERIES}; "
            "it is tracked in git, so check out the full repository"
        )
    return NIEDERER_SERIES
