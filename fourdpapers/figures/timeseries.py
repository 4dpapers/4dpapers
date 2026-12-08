"""Step selection for `4d-timeseries`."""
from __future__ import annotations

import sys

from .view import resolve_time_index


def _time_tokens(times: str) -> list[str]:
    tokens = [token.strip().lower() for token in times.split(",")]
    return [t for t in tokens if t in ("first", "mid", "last") or t.lstrip("-").isdigit()]


def planned_frame_count(steps: int, times: str) -> int:
    """The most frames a timeseries can have, known without loading its data."""
    return len(_time_tokens(times)) or max(2, int(steps))


def expand_timeseries_steps(fig_id: str, steps: int, times: str, n_steps: int) -> list[int]:
    """The step shown by each frame: explicit `times`, else `steps` evenly spaced."""
    tokens = _time_tokens(times)
    if tokens:
        return [resolve_time_index(token, n_steps) for token in tokens]
    if n_steps <= 1:
        print(
            f"WARNING: timeseries '{fig_id}' source has only {n_steps} step(s) — generating a single frame.",
            file=sys.stderr,
        )
        return [0]
    count = max(2, int(steps))
    return [round(i * (n_steps - 1) / (count - 1)) for i in range(count)]
