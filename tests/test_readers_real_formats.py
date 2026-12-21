"""Files written by the tools that produce these formats in practice (not by VTK)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import pyvista as pv

from fourdpapers.readers import open_dataset

DATA = Path(__file__).parent / "data"
CGNS = DATA / "real_formats" / "box.cgns"
ENSIGHT = DATA / "openfoam_real" / "ensight" / "case.case"
OPENFOAM = DATA / "openfoam_real" / "reconstructed" / "case.foam"


def test_gmsh_cgns_reads_as_the_box_it_meshed():
    with open_dataset(CGNS) as dataset:
        assert dataset.n_steps == 1
        mesh = dataset.mesh(0)
        tetra = mesh.extract_cells_by_type(pv.CellType.TETRA)
        assert tetra.n_cells == 144 and tetra.n_points == 62
        assert mesh.bounds == pytest.approx((0, 2, 0, 1, 0, 1))
        assert tetra.volume == pytest.approx(2.0)


def test_foam_to_ensight_output_reads_like_the_openfoam_case():
    """The same run, written by foamToEnsight: same steps, same fields, and the
    volume part holds the solver's cell values."""
    with open_dataset(ENSIGHT) as ensight, open_dataset(OPENFOAM) as foam:
        assert ensight.time_steps == pytest.approx(foam.time_steps)
        assert set(ensight.fields().cell) == {"T", "U"}
        for step in (0, foam.n_steps - 1):
            volume = ensight.mesh(step).extract_cells_by_type(pv.CellType.HEXAHEDRON)
            cells = foam.mesh(step)
            assert volume.n_cells == cells.n_cells == 64
            index = {tuple(np.round(c, 9)): i for i, c in enumerate(cells.cell_centers().points)}
            order = [index[tuple(np.round(c, 9))] for c in volume.cell_centers().points]
            for name in ("T", "U"):
                np.testing.assert_allclose(
                    np.asarray(volume.cell_data[name]), np.asarray(cells.cell_data[name])[order], rtol=1e-6, atol=1e-7,
                )
