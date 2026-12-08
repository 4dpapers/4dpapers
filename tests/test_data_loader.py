"""The `SimulationData` facade: the contract today's callers rely on."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv

from scripts.data_loader import SimulationData

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"
NIEDERER = REPO / "examples" / "niederer" / "data" / "niederer" / "niederer.vtk.series"


def test_load_returns_self_and_exposes_steps():
    sim = SimulationData(str(NIEDERER))
    assert sim.load() is sim
    assert sim.n_steps == 8
    assert len(sim.time_steps) == 8
    assert sim.time_steps[0] == pytest.approx(0.00499484)
    assert sim.time_steps[-1] - sim.time_steps[0] == pytest.approx(0.03500586)


def test_time_steps_is_a_fresh_list():
    sim = SimulationData(str(NIEDERER)).load()
    times = sim.time_steps
    assert isinstance(times, list)
    times.clear()
    assert len(sim.time_steps) == 8


def test_before_load_there_is_nothing():
    sim = SimulationData(str(NIEDERER))
    assert (sim.n_steps, sim.time_steps, sim.get_mesh(0), sim.fields) == (0, [], None, [])


def test_get_mesh_returns_the_step_mesh():
    sim = SimulationData(str(NIEDERER)).load()
    mesh = sim.get_mesh(3)
    assert (mesh.n_points, mesh.n_cells) == (11052, 11050)
    assert float(mesh.point_data["Vm"].max()) == pytest.approx(1.4404425621032715)


@pytest.mark.parametrize(
    "rel",
    ["tests/data/hexbeam.vtk", "tests/data/pvd_example/bi_ventricular_fiber.pvd", "tests/data/fiber_directions.xdmf"],
)
def test_get_mesh_out_of_range_is_none(rel):
    sim = SimulationData(str(REPO / rel)).load()
    assert sim.get_mesh(sim.n_steps) is None
    assert sim.get_mesh(-1) is None
    assert sim.get_mesh(0) is not None


def test_every_mesh_stays_alive_for_the_life_of_the_object():
    sim = SimulationData(str(NIEDERER)).load()
    meshes = [sim.get_mesh(i) for i in range(sim.n_steps)]
    assert all(sim.get_mesh(i) is mesh for i, mesh in enumerate(meshes))


def test_fields_is_a_sorted_union_of_point_and_cell_names():
    sim = SimulationData(str(DATA / "hexbeam.vtk")).load()
    assert sim.fields == ["VTKorigID", "sample_cell_scalars", "sample_point_scalars"]


def test_fields_sees_fields_that_step_zero_lacks(tmp_path):
    base = pv.read(str(DATA / "test_data.vtu"))
    base.clear_data()
    late = base.copy()
    late.point_data["Vm"] = np.zeros(late.n_points)
    base.save(str(tmp_path / "f0.vtu"))
    late.save(str(tmp_path / "f1.vtu"))
    series = tmp_path / "run.vtk.series"
    series.write_text(json.dumps({"files": [{"name": "f0.vtu", "time": 0}, {"name": "f1.vtu", "time": 1}]}))
    assert SimulationData(str(series)).load().fields == ["Vm"]


def test_unsupported_format_is_a_value_error(tmp_path):
    path = tmp_path / "mesh.abc"
    path.write_text("x")
    with pytest.raises(ValueError, match="Unsupported"):
        SimulationData(str(path)).load()


def test_missing_file_is_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        SimulationData(str(tmp_path / "nope.vtu")).load()


@pytest.mark.parametrize("method", ["cleanup", "close"])
def test_reading_after_cleanup_raises(tmp_path, method):
    case = tmp_path / "case"
    shutil.copytree(DATA / "openfoam_tiny" / "decomposed", case)
    sim = SimulationData(str(case / "tiny.foam")).load()
    assert sorted(sim.get_mesh(1).cell_data.keys()) == ["T", "Vm"]
    getattr(sim, method)()
    with pytest.raises(ValueError, match="closed"):
        sim.get_mesh(2)
