"""Collapse multi-block reader output into one dataset."""
from __future__ import annotations

from collections.abc import Iterable, Iterator

import numpy as np
import pyvista as pv


def leaves(block: pv.DataSet | pv.MultiBlock | None) -> Iterator[pv.DataSet]:
    """Every non-empty dataset in a (possibly nested) multi-block."""
    if isinstance(block, pv.MultiBlock):
        for child in block:
            yield from leaves(child)
    elif block is not None and block.n_points > 0:
        yield block


def combine(blocks: pv.MultiBlock | Iterable[pv.DataSet | pv.MultiBlock]) -> pv.DataSet | None:
    """Append blocks into one dataset, keeping every array of every block.

    VTK's append drops any array that is not present on all inputs. Blocks
    that lack an array get it NaN-filled instead, so a part's data is never
    lost silently. Coincident points of different blocks are not merged.
    """
    items = [blocks] if isinstance(blocks, pv.MultiBlock) else blocks
    parts = [leaf for item in items for leaf in leaves(item)]  # members may be multi-blocks themselves
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    parts = [part.copy(deep=False) for part in parts]
    for attribute in ("point_data", "cell_data"):
        _align(parts, attribute)
    return pv.merge(parts, merge_points=False)


def _align(parts: list[pv.DataSet], attribute: str) -> None:
    names = {name for part in parts for name in getattr(part, attribute).keys()}
    for name in names:
        holders = [part for part in parts if name in getattr(part, attribute)]
        if len(holders) == len(parts):
            continue
        shape = np.asarray(getattr(holders[0], attribute)[name]).shape[1:]
        for part in parts:
            data = getattr(part, attribute)
            if name in data:
                # NaN needs a float array, and VTK only appends arrays of one type.
                data[name] = np.asarray(data[name]).astype(float)
            else:
                length = part.n_points if attribute == "point_data" else part.n_cells
                data[name] = np.full((length, *shape), np.nan)
