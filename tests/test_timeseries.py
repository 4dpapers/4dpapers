"""`4d-timeseries`: which step each frame shows."""
from __future__ import annotations

import pytest

from fourdpapers.figures.timeseries import expand_timeseries_steps, planned_frame_count


class TestExpandSteps:
    @pytest.mark.parametrize("steps, times, n_steps, expected", [
        (4, "", 100, [0, 33, 66, 99]),
        (4, "", 8, [0, 2, 5, 7]),
        (2, "", 8, [0, 7]),
        (1, "", 10, [0, 9]),           # fewer than two frames is not a series
        (4, "first,last", 50, [0, 49]),
        (4, "0,5,10", 20, [0, 5, 10]),
        (4, "0, 999", 10, [0, 9]),     # clamped to the last step
        (4, "last,first,mid", 9, [8, 0, 4]),
        (4, "2,2", 10, [2, 2]),
        (3, "abc,xyz", 10, [0, 4, 9]),  # nothing usable in `times`: fall back to `steps`
        (4, "abc,3", 10, [3]),
    ])
    def test_expansion(self, steps, times, n_steps, expected):
        assert expand_timeseries_steps("ts", steps, times, n_steps) == expected

    @pytest.mark.parametrize("n_steps", [0, 1])
    def test_static_source_gives_one_frame_and_a_warning(self, n_steps, capsys):
        assert expand_timeseries_steps("ts-static", 4, "", n_steps) == [0]
        assert "ts-static" in capsys.readouterr().err

    @pytest.mark.parametrize("steps, times, n_steps", [
        (4, "", 8), (1, "", 8), (6, "", 3), (4, "0,2,4,last", 8), (4, "abc", 8), (4, "", 1), (4, "1,x,2", 8),
    ])
    def test_planned_count_is_never_below_the_real_one(self, steps, times, n_steps):
        assert len(expand_timeseries_steps("ts", steps, times, n_steps)) <= planned_frame_count(steps, times)
