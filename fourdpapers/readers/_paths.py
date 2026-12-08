"""Path helpers for index files that name other files."""
from __future__ import annotations

import os
import re
from decimal import Decimal
from pathlib import Path

from ._dataset import ReaderError

_NUMBER = re.compile(r"(\d+(?:\.\d+)?)")


def natural_key(path: Path) -> list[tuple[int, Decimal | str]]:
    """Sort key under which `step_2` precedes `step_10` and `t1.25` precedes `t1.5`."""
    # split() alternates text and (captured) numbers, starting with text.
    return [(0, Decimal(t)) if i % 2 else (1, t.lower()) for i, t in enumerate(_NUMBER.split(path.name))]


def confined(directory: Path, reference: str, *, index: Path) -> Path:
    """Resolve `reference` named by `index`, refusing anything outside `directory`.

    Index files (.series, .pvd, .xdmf) can arrive from untrusted uploads; an
    absolute or `..` reference would let one read any mesh on the machine.
    An absolute reference is fine when it lies inside the directory. The check
    is lexical, so symlinks placed inside the directory still work.
    """
    candidate = Path(os.path.normpath(directory / reference))  # an absolute reference replaces `directory`
    # The real path too: an index may spell its absolute references without the directory's symlinks.
    roots = {os.path.normpath(directory), os.path.realpath(directory)}
    if not any(candidate.is_relative_to(root) for root in roots):
        raise ReaderError(f"{index}: {reference!r} points outside the dataset directory")
    return candidate
