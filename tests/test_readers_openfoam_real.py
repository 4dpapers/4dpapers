"""Real OpenFOAM output (tests/data/openfoam_real): a case solved by OpenFOAM v2412
on four processors, read decomposed and reconstructed."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from fourdpapers.readers import open_dataset

REAL = Path(__file__).parent / "data" / "openfoam_real"
DECOMPOSED = REAL / "decomposed" / "case.foam"
RECONSTRUCTED = REAL / "reconstructed" / "case.foam"
TIMES = (0.0, 0.1, 0.2, 0.3)


def _by_position(reference: np.ndarray, other: np.ndarray) -> np.ndarray:
    """For each row of `other`, the index of the same point in `reference`."""
    index = {tuple(np.round(p, 9)): i for i, p in enumerate(reference)}
    return np.array([index[tuple(np.round(p, 9))] for p in other])


def test_both_layouts_have_the_solver_steps_and_fields():
    for case in (DECOMPOSED, RECONSTRUCTED):
        with open_dataset(case) as dataset:
            assert dataset.time_steps == pytest.approx(TIMES)
            assert set(dataset.fields().cell) == {"T", "U"}
            assert dataset.mesh(0).n_cells == 64


@pytest.mark.parametrize("step", range(len(TIMES)))
def test_a_decomposed_run_reads_exactly_like_its_reconstruction(step):
    """Point values at processor seams that lie on a fixed-value wall were
    wrong by up to the whole range (U: 1.0 where the wall holds 0)."""
    with open_dataset(RECONSTRUCTED) as whole, open_dataset(DECOMPOSED) as split:
        a, b = whole.mesh(step), split.mesh(step)
        assert (a.n_points, a.n_cells) == (b.n_points, b.n_cells) == (125, 64)
        points = _by_position(a.points, b.points)
        cells = _by_position(a.cell_centers().points, b.cell_centers().points)
        for name in ("T", "U"):
            np.testing.assert_array_equal(np.asarray(b.cell_data[name]), np.asarray(a.cell_data[name])[cells])
            np.testing.assert_allclose(
                np.asarray(b.point_data[name]), np.asarray(a.point_data[name])[points], rtol=0, atol=1e-6,
                err_msg=f"point {name} at step {step}",
            )


def test_fixed_value_walls_reach_the_points_on_them():
    """The walls hold U = 0 and T = 0.25: points on a wall away from the inlet carry exactly that."""
    with open_dataset(DECOMPOSED) as dataset:
        mesh = dataset.mesh(3)
        x, y = mesh.points[:, 0], mesh.points[:, 1]
        wall_only = (np.isclose(y, 0.0) | np.isclose(y, 1.0)) & (x > 0.2) & (x < 0.8)
        z = mesh.points[:, 2]
        wall_only &= (z > 0.2) & (z < 0.8)
        assert wall_only.sum() >= 4
        np.testing.assert_allclose(np.asarray(mesh.point_data["U"])[wall_only], 0.0, atol=1e-6)
        np.testing.assert_allclose(np.asarray(mesh.point_data["T"])[wall_only], 0.25, atol=1e-6)


def test_the_cli_reports_the_same_ranges_for_both_layouts(tmp_path):
    from fourdpapers import cli

    def ranges(case: Path) -> dict:
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli.main(["inspect", str(case), "--all-steps"]) == 0
        return {name: info["range"] for name, info in json.loads(out.getvalue())["fields"].items()}

    split, whole = ranges(DECOMPOSED), ranges(RECONSTRUCTED)
    assert split.keys() == whole.keys() == {"T", "U"}
    for name in split:
        assert split[name] == pytest.approx(whole[name])
