"""`SimulationData`: the loader interface today's figure code is written against.

A thin wrapper over `fourdpapers.readers.open_dataset`; new code should use
that directly.
"""
from __future__ import annotations

from pathlib import Path

import pyvista as pv

from fourdpapers.readers import Dataset, open_dataset


class SimulationData:
    def __init__(self, case_path: str) -> None:
        self.case_path = Path(case_path)
        self._dataset: Dataset | None = None

    def load(self) -> SimulationData:
        # Unbounded cache: callers key their own caches on mesh identity, so a
        # mesh handed out once must stay the same object until close().
        self._dataset = open_dataset(self.case_path, cache_size=None)
        return self

    @property
    def n_steps(self) -> int:
        return self._dataset.n_steps if self._dataset else 0

    @property
    def time_steps(self) -> list[float]:
        return list(self._dataset.time_steps) if self._dataset else []

    @property
    def fields(self) -> list[str]:
        """Sorted point and cell field names found at any step."""
        if self._dataset is None:
            return []
        names = self._dataset.fields()
        return sorted({*names.point, *names.cell})

    def get_mesh(self, step_index: int) -> pv.DataSet | None:
        """The mesh at `step_index`, or None when there is no such step."""
        if self._dataset is None:
            return None
        try:
            return self._dataset.mesh(step_index)
        except IndexError:
            return None

    def close(self) -> None:
        if self._dataset is not None:
            self._dataset.close()

    cleanup = close
