"""Path helpers for index files that name other files."""
from __future__ import annotations

import os
import re
from pathlib import Path

from ._dataset import ReaderError

_DIGITS = re.compile(r"(\d+)")


def natural_key(path: Path) -> list[tuple[int, int | str]]:
    """Sort key under which `step_2` precedes `step_10`."""
    return [(0, int(t)) if t.isdigit() else (1, t.lower()) for t in _DIGITS.split(path.name)]


def confined(directory: Path, reference: str, *, index: Path) -> Path:
    """Resolve `reference` named by `index`, refusing anything outside `directory`.

    Index files (.series, .pvd, .xdmf) can arrive from untrusted uploads; an
    absolute or `..` reference would let one read any mesh on the machine.
    The check is lexical, so symlinks placed inside the directory still work.
    """
    candidate = Path(os.path.normpath(directory / reference))
    if Path(reference).is_absolute() or not candidate.is_relative_to(os.path.normpath(directory)):
        raise ReaderError(f"{index}: {reference!r} points outside the dataset directory")
    return candidate
