"""OpenFOAM cases: the committed two-cell fixture in both layouts.

`tests/data/openfoam_tiny` is hand-written ASCII: two unit hexahedra side by
side, times 0, 0.1 and 0.2, `T` = 300, 310, 320 (uniform) and `Vm` present
only from 0.1 on. `decomposed/` splits the same case one cell per processor.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from fourdpapers.readers import Fields, ReaderError, open_dataset

TINY = Path(__file__).resolve().parent / "data" / "openfoam_tiny"
LAYOUTS = ["reconstructed", "decomposed"]


def _tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


@pytest.mark.parametrize("layout", LAYOUTS)
def test_time_steps_and_per_step_values(layout):
    with open_dataset(TINY / layout / "tiny.foam") as ds:
        assert ds.time_steps == pytest.approx((0.0, 0.1, 0.2))
        # All steps are read before any is checked: a reader that recycled its
        # output object would overwrite the earlier meshes.
        meshes = [ds.mesh(step) for step in range(3)]
        for mesh, temperature in zip(meshes, (300.0, 310.0, 320.0)):
            assert (mesh.n_points, mesh.n_cells) == (12, 2)
            assert mesh.cell_data["T"].tolist() == [temperature, temperature]
            assert mesh.point_data["T"].tolist() == [temperature] * 12
        assert sorted(ds.mesh(1).cell_data["Vm"].tolist()) == [-80.0, -70.0]
        assert sorted(ds.mesh(2).cell_data["Vm"].tolist()) == [-60.0, 20.0]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_fields_differ_per_step_and_the_union_sees_late_fields(layout):
    with open_dataset(TINY / layout / "tiny.foam") as ds:
        assert ds.fields(0) == Fields(point=("T",), cell=("T",))
        assert ds.fields(1) == Fields(point=("T", "Vm"), cell=("T", "Vm"))
        assert ds.fields() == Fields(point=("T", "Vm"), cell=("T", "Vm"))
        assert ds.field_range("T") == (300.0, 320.0)
        assert ds.field_range("Vm", association="cell") == (-80.0, 20.0)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_reading_leaves_no_temp_files_and_does_not_touch_the_case(layout, tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    case = tmp_path / "case"
    shutil.copytree(TINY / layout, case)
    before = _tree(case)

    ds = open_dataset(case / "tiny.foam")
    ds.mesh(2)
    assert list(scratch.iterdir()) == []
    ds.close()

    assert list(scratch.iterdir()) == []
    assert _tree(case) == before
    with pytest.raises(ReaderError, match="closed"):
        ds.mesh(1)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_relative_case_path(layout, monkeypatch):
    monkeypatch.chdir(TINY)
    with open_dataset(Path(layout) / "tiny.foam") as ds:
        assert ds.mesh(1).n_cells == 2


def test_openfoam_suffix_alias(tmp_path):
    shutil.copytree(TINY / "reconstructed", tmp_path / "case")
    (tmp_path / "case" / "tiny.foam").rename(tmp_path / "case" / "tiny.openfoam")
    with open_dataset(tmp_path / "case" / "tiny.openfoam") as ds:
        assert ds.n_steps == 3


def test_only_real_processor_directories_mean_decomposed(tmp_path):
    case = tmp_path / "case"
    shutil.copytree(TINY / "reconstructed", case)
    (case / "processor_notes.txt").write_text("not a processor directory")
    (case / "processors8").mkdir()
    (case / "processorX").mkdir()
    with open_dataset(case / "tiny.foam") as ds:
        mesh = ds.mesh(1)
        assert (mesh.n_points, mesh.n_cells) == (12, 2)


def test_case_without_a_mesh_raises(tmp_path):
    (tmp_path / "empty.foam").write_text("")
    with pytest.raises(ReaderError, match="constant"):
        open_dataset(tmp_path / "empty.foam")


def test_collated_only_case_says_so(tmp_path):
    (tmp_path / "case.foam").write_text("")
    (tmp_path / "processors8").mkdir()
    with pytest.raises(ReaderError, match="collated"):
        open_dataset(tmp_path / "case.foam")
