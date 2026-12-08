"""OpenFOAM cases built on the fly: layout choice, uneven processors, seams.

`write_case` hand-writes an ASCII polyMesh and fields for a mesh given as
polyhedral cells (a list of faces per cell), either whole (reconstructed) or
split over `processorN/` directories the way decomposePar does it: one
sub-mesh per processor, with `processor` patches on the shared faces.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from fourdpapers.readers import ReaderError, open_dataset

HEADER = """FoamFile
{{
    version     2.0;
    format      ascii;
    class       {cls};
    location    "{loc}";
    object      {obj};
}}

"""
HEX_FACES = [(0, 4, 7, 3), (1, 2, 6, 5), (0, 1, 5, 4), (3, 7, 6, 2), (0, 3, 2, 1), (4, 5, 6, 7)]


def grid(nx: int, ny: int, nz: int):
    """Unit hexahedra: (points, cells); a face lists global point ids, normal pointing out."""

    def pid(i, j, k):
        return i + (nx + 1) * (j + (ny + 1) * k)

    points = [(float(i), float(j), float(k)) for k in range(nz + 1) for j in range(ny + 1) for i in range(nx + 1)]
    cells = []
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                h = [pid(i, j, k), pid(i + 1, j, k), pid(i + 1, j + 1, k), pid(i, j + 1, k),
                     pid(i, j, k + 1), pid(i + 1, j, k + 1), pid(i + 1, j + 1, k + 1), pid(i, j + 1, k + 1)]  # fmt: skip
                cells.append([[h[a] for a in face] for face in HEX_FACES])
    return points, cells


def _listing(items: list[str]) -> str:
    return f"{len(items)}\n(\n" + "\n".join(items) + "\n)\n"


def _poly_mesh(points, cells, members, processor_of_cell, mine):
    """The polyMesh files of the sub-mesh of cells `members`, and what `_field` needs."""
    sides: dict[frozenset, list[tuple[int, list[int]]]] = {}
    for cell, faces in enumerate(cells):
        for face in faces:
            sides.setdefault(frozenset(face), []).append((cell, face))
    local = {g: i for i, g in enumerate(members)}
    used = sorted({p for g in members for face in cells[g] for p in face})
    renumber = {g: i for i, g in enumerate(used)}

    internal, walls, shared, seen = [], [], {}, set()
    for g in members:
        for face in cells[g]:
            key = frozenset(face)
            others = [c for c, _ in sides[key] if c != g]
            if not others:
                walls.append((local[g], face))
            elif others[0] in local:
                if key not in seen:
                    seen.add(key)
                    low, high = sorted((g, others[0]), key=lambda c: local[c])
                    internal.append((local[low], local[high], next(f for c, f in sides[key] if c == low)))
            else:
                # Both sides order a shared face by its pair of global cells.
                shared.setdefault(processor_of_cell[others[0]], []).append((tuple(sorted((g, others[0]))), local[g], face))
    internal.sort(key=lambda entry: entry[:2])
    faces = [f for _, _, f in internal]
    owner = [o for o, _, _ in internal]
    neighbour = [n for _, n, _ in internal]
    patches = [("walls", "wall", len(walls), len(faces), None)]
    faces += [f for _, f in walls]
    owner += [o for o, _ in walls]
    neighbour_cells = {}
    for other in sorted(shared):
        entries = sorted(shared[other], key=lambda entry: entry[0])
        patches.append((f"procBoundary{mine}to{other}", "processor", len(entries), len(faces), other))
        faces += [f for _, _, f in entries]
        owner += [o for _, o, _ in entries]
        neighbour_cells[other] = [next(c for c in pair if c not in local) for pair, _, _ in entries]

    def head(cls, obj):
        return HEADER.format(cls=cls, loc="constant/polyMesh", obj=obj)

    boundary = []
    for name, kind, count, start, other in patches:
        extra = f"        myProcNo        {mine};\n        neighbProcNo    {other};\n" if other is not None else ""
        boundary.append(
            f"    {name}\n    {{\n        type            {kind};\n        nFaces          {count};\n"
            f"        startFace       {start};\n{extra}    }}"
        )
    files = {
        "points": head("vectorField", "points")
        + _listing([f"({points[g][0]:g} {points[g][1]:g} {points[g][2]:g})" for g in used]),
        "faces": head("faceList", "faces")
        + _listing([f"{len(f)}({' '.join(str(renumber[p]) for p in f)})" for f in faces]),
        "owner": head("labelList", "owner") + _listing([str(o) for o in owner]),
        "neighbour": head("labelList", "neighbour") + _listing([str(n) for n in neighbour]),
        "boundary": head("polyBoundaryMesh", "boundary") + _listing(boundary),
    }
    return files, patches, neighbour_cells


def _value(v) -> str:
    return "(" + " ".join(f"{x:g}" for x in v) + ")" if isinstance(v, (tuple, list)) else f"{v:g}"


def _field(name, time, values, patches, neighbour_cells, global_values) -> str:
    vector = isinstance(values[0], (tuple, list))
    kind = "vector" if vector else "scalar"
    text = HEADER.format(cls="volVectorField" if vector else "volScalarField", loc=time, obj=name)
    text += f"dimensions      [0 0 0 0 0 0 0];\n\ninternalField   nonuniform List<{kind}> {len(values)}("
    text += " ".join(_value(v) for v in values) + ");\n\nboundaryField\n{\n"
    for patch, type_, _, _, other in patches:
        if type_ == "wall":
            text += f"    {patch}\n    {{\n        type            zeroGradient;\n    }}\n"
        else:
            shown = [global_values[c] for c in neighbour_cells[other]]
            text += (
                f"    {patch}\n    {{\n        type            processor;\n"
                f"        value           nonuniform List<{kind}> {len(shown)}({' '.join(_value(v) for v in shown)});\n    }}\n"
            )
    return text + "}\n"


def write_case(root: Path, points, cells, fields, processor_of_cell=None, stub="case.foam") -> Path:
    """Write the case; `fields` is {time: {field: one value per cell}}. Returns the stub path."""
    root.mkdir(parents=True)
    (root / stub).write_text("")
    if processor_of_cell is None:
        groups = {None: list(range(len(cells)))}
    else:
        groups = {}
        for cell, processor in enumerate(processor_of_cell):
            groups.setdefault(processor, []).append(cell)
    for processor, members in groups.items():
        base = root if processor is None else root / f"processor{processor}"
        files, patches, neighbour_cells = _poly_mesh(
            points, cells, members, processor_of_cell or [0] * len(cells), processor or 0
        )
        (base / "constant" / "polyMesh").mkdir(parents=True)
        for name, body in files.items():
            (base / "constant" / "polyMesh" / name).write_text(body)
        for time, per_field in fields.items():
            (base / time).mkdir(exist_ok=True)
            for name, values in per_field.items():
                text = _field(name, time, [values[m] for m in members], patches, neighbour_cells, values)
                (base / time / name).write_text(text)
    return root / stub


def _row_case(root: Path, *, decomposed: bool, times=("0", "0.1", "0.2"), shift=0.0) -> Path:
    """Four cells in a row on two processors; T is 1..4 times 1, 10, 100 at the three times, plus `shift`."""
    points, cells = grid(4, 1, 1)
    scale = {"0": 1.0, "0.1": 10.0, "0.2": 100.0}
    fields = {t: {"T": [scale[t] * (c + 1) + shift for c in range(4)]} for t in times}
    return write_case(root, points, cells, fields, [0, 0, 1, 1] if decomposed else None)


def _t(mesh) -> list[float]:
    return np.asarray(mesh.cell_data["T"]).tolist()


# ── which layout is read ───────────────────────────────────────────────────


def _reconstructed_top_level(case: Path, times=("0", "0.1", "0.2"), shift=0.0) -> None:
    """Add the whole-mesh constant/ and time directories next to what is already there."""
    whole = _row_case(case.parent / "whole", decomposed=False, times=times, shift=shift).parent
    shutil.copytree(whole / "constant", case / "constant")
    for time in times:
        shutil.copytree(whole / time, case / time)
    shutil.rmtree(whole)


def test_usual_decomposepar_layout_is_read_decomposed(tmp_path):
    # decomposePar leaves 0/ and constant/ at the top level and writes every time under processor*/.
    case = _row_case(tmp_path / "case", decomposed=True).parent
    _reconstructed_top_level(case, times=("0",))
    with open_dataset(case / "case.foam") as ds:
        assert ds.time_steps == pytest.approx((0.0, 0.1, 0.2))
        assert _t(ds.mesh(2)) == pytest.approx([100, 200, 300, 400])


def test_reconstructed_times_win_over_processors_that_hold_fewer(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=True).parent
    _reconstructed_top_level(case)
    for processor in ("processor0", "processor1"):
        shutil.rmtree(case / processor / "0")
        shutil.rmtree(case / processor / "0.1")
    with open_dataset(case / "case.foam") as ds:
        assert ds.time_steps == pytest.approx((0.0, 0.1, 0.2))
        assert [_t(ds.mesh(i))[0] for i in range(3)] == pytest.approx([1, 10, 100])


def test_reconstructed_times_win_over_processors_with_the_same_number(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=True).parent
    _reconstructed_top_level(case, shift=1000.0)  # told apart from the processors by their values
    with open_dataset(case / "case.foam") as ds:
        assert ds.n_steps == 3
        assert _t(ds.mesh(1)) == pytest.approx([1010, 1020, 1030, 1040])


def test_reconstructed_case_wins_over_processors_that_hold_only_the_mesh(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=True).parent
    _reconstructed_top_level(case)
    for processor in ("processor0", "processor1"):
        for time in ("0", "0.1", "0.2"):
            shutil.rmtree(case / processor / time)
    with open_dataset(case / "case.foam") as ds:
        assert ds.n_steps == 3
        assert _t(ds.mesh(2)) == pytest.approx([100, 200, 300, 400])


def test_reconstructed_case_wins_over_a_leftover_empty_processor_directory(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=False).parent
    (case / "processor0").mkdir()
    with open_dataset(case / "case.foam") as ds:
        assert ds.n_steps == 3
        assert _t(ds.mesh(1)) == pytest.approx([10, 20, 30, 40])


def test_empty_time_directories_do_not_count_as_reconstructed_times(tmp_path):
    # Processors hold three times, the top level three empty directories: still decomposed.
    case = _row_case(tmp_path / "case", decomposed=True).parent
    _reconstructed_top_level(case, times=("0",))
    for time in ("0.1", "0.2"):
        (case / time).mkdir()
    with open_dataset(case / "case.foam") as ds:
        assert _t(ds.mesh(2)) == pytest.approx([100, 200, 300, 400])


def test_processors_without_a_top_level_mesh_are_read_decomposed(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=True).parent
    (case / "0").mkdir()  # a stray time directory is no reason to look for a mesh there
    (case / "0" / "T").write_text("not a field")
    with open_dataset(case / "case.foam") as ds:
        assert ds.n_steps == 3
        assert _t(ds.mesh(0)) == pytest.approx([1, 2, 3, 4])


# ── collated processorsN/ ──────────────────────────────────────────────────


def test_collated_times_next_to_a_top_level_mesh_are_refused(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=False, times=("0",)).parent
    (case / "processors2" / "0.1").mkdir(parents=True)
    (case / "processors2" / "0.1" / "T").write_text("collated")
    (case / "processors2" / "constant").mkdir()
    with pytest.raises(ReaderError, match="collated.*reconstructPar"):
        open_dataset(case / "case.foam")


def test_collated_time_directory_is_refused_even_when_it_is_empty(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=False, times=("0",)).parent
    (case / "processors2" / "0.1").mkdir(parents=True)
    with pytest.raises(ReaderError, match="collated"):
        open_dataset(case / "case.foam")


def test_collated_directory_without_new_times_is_ignored(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=False).parent
    (case / "processors2" / "0.1").mkdir(parents=True)
    (case / "processors2" / "0.1" / "T").write_text("same time as the top level")
    with open_dataset(case / "case.foam") as ds:
        assert ds.n_steps == 3


# ── a processor that disagrees with the others ─────────────────────────────


def test_a_time_missing_on_one_processor_raises_naming_it(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=True).parent
    shutil.rmtree(case / "processor1" / "0.2")
    with open_dataset(case / "case.foam") as ds:
        assert _t(ds.mesh(1)) == pytest.approx([10, 20, 30, 40])
        with pytest.raises(ReaderError, match=r"processor1.*0\.2"):
            ds.mesh(2)


def test_a_time_missing_on_processor0_is_a_step_that_raises(tmp_path):
    # The reader takes its time list from processor0; a time only the others have must not vanish.
    case = _row_case(tmp_path / "case", decomposed=True).parent
    shutil.rmtree(case / "processor0" / "0.2")
    with open_dataset(case / "case.foam") as ds:
        assert ds.time_steps == pytest.approx((0.0, 0.1, 0.2))
        assert _t(ds.mesh(1)) == pytest.approx([10, 20, 30, 40])
        with pytest.raises(ReaderError, match=r"processor0.*0\.2"):
            ds.mesh(2)


def test_a_field_missing_on_one_processor_raises_naming_it(tmp_path):
    points, cells = grid(4, 1, 1)
    fields = {"0": {"T": [1.0, 2.0, 3.0, 4.0], "Vm": [5.0, 6.0, 7.0, 8.0]}}
    case = write_case(tmp_path / "case", points, cells, fields, [0, 0, 1, 1]).parent
    (case / "processor1" / "0" / "Vm").unlink()
    with open_dataset(case / "case.foam") as ds:
        with pytest.raises(ReaderError, match=r"processor1.*'Vm'"):
            ds.mesh(0)
        with pytest.raises(ReaderError, match=r"processor1.*'Vm'"):
            ds.fields(0)


def test_files_that_are_not_fields_may_differ_between_processors(tmp_path):
    case = _row_case(tmp_path / "case", decomposed=True).parent
    (case / "processor1" / "0" / "notes.txt").write_text("scratch")
    (case / "processor0" / "0" / ".DS_Store").write_text("x")
    with open_dataset(case / "case.foam") as ds:
        assert _t(ds.mesh(0)) == pytest.approx([1, 2, 3, 4])
        assert ds.fields(0).cell == ("T",)


# ── processor seams: point data must equal the serial read ─────────────────


def _staircase(i, j, k) -> int:
    return 0 if i + j < 3 else (1 if k < 2 else 2)


SEAM_CASES = {
    # One cell on processor 0, the other seven on processor 1: every seam point is shared by 2 processors.
    "2x2x2-one-against-seven": ((2, 2, 2), lambda i, j, k: 0 if (i, j, k) == (0, 0, 0) else 1),
    # Three processors in a staircase: seam points shared by up to 3 processors, edges between seams.
    "4x4x4-staircase": ((4, 4, 4), _staircase),
}


def _by_position(mesh) -> np.ndarray:
    """Point indices in coordinate order, which does not depend on how the points were numbered."""
    return np.lexsort(np.asarray(mesh.points).T[::-1])


@pytest.mark.parametrize("name", sorted(SEAM_CASES))
def test_decomposed_point_data_equals_the_serial_read_at_every_point(tmp_path, name):
    shape, owner = SEAM_CASES[name]
    points, cells = grid(*shape)
    rng = np.random.default_rng(7)
    fields = {
        time: {
            "T": [float(v) for v in rng.uniform(0, 100, len(cells))],
            "U": [tuple(float(x) for x in v) for v in rng.uniform(-5, 5, (len(cells), 3))],
        }
        for time in ("0", "0.5")
    }
    nx, ny, _ = shape
    processors = [owner(c % nx, (c // nx) % ny, c // (nx * ny)) for c in range(len(cells))]
    serial = write_case(tmp_path / "serial", points, cells, fields)
    decomposed = write_case(tmp_path / "decomposed", points, cells, fields, processors)
    with open_dataset(serial) as whole, open_dataset(decomposed) as split:
        assert split.n_steps == whole.n_steps == 2
        for step in range(2):
            a, b = whole.mesh(step), split.mesh(step)
            assert (a.n_points, a.n_cells) == (b.n_points, b.n_cells)
            order_a, order_b = _by_position(a), _by_position(b)
            assert np.array_equal(np.asarray(a.points)[order_a], np.asarray(b.points)[order_b])
            for field in ("T", "U"):
                got = np.asarray(b.point_data[field], dtype=float)[order_b]
                want = np.asarray(a.point_data[field], dtype=float)[order_a]
                assert np.abs(got - want).max() <= 1e-9, f"{field} differs at a point, step {step}"


def test_seam_values_are_the_plain_average_of_the_cells_around_the_point(tmp_path):
    # 2x2x2 with T = 100 in one cell only: the point shared by all eight cells averages them.
    points, cells = grid(2, 2, 2)
    values = [100.0] + [0.0] * 7
    case = write_case(tmp_path / "case", points, cells, {"0": {"T": values}}, [0] + [1] * 7)
    with open_dataset(case) as ds:
        mesh = ds.mesh(0)
        centre = np.flatnonzero((np.asarray(mesh.points) == [1.0, 1.0, 1.0]).all(axis=1))
        assert mesh.point_data["T"][centre].tolist() == [12.5]


def test_seam_points_off_the_boundary_stay_exact_when_walls_are_fixed_value(tmp_path):
    # A whole mesh gives boundary points the patch value, not the cell average. Seam points that
    # are also on a patch are the one place the decomposed read cannot follow that; all others must.
    points, cells = grid(4, 4, 4)
    rng = np.random.default_rng(3)
    fields = {"0": {"T": [float(v) for v in rng.uniform(0, 100, len(cells))]}}
    processors = [_staircase(c % 4, (c // 4) % 4, c // 16) for c in range(len(cells))]
    serial = write_case(tmp_path / "serial", points, cells, fields)
    decomposed = write_case(tmp_path / "decomposed", points, cells, fields, processors)
    for field_file in tmp_path.rglob("0/T"):
        field_file.write_text(
            field_file.read_text().replace(
                "type            zeroGradient;", "type            fixedValue;\n        value           uniform 1000;"
            )
        )
    with open_dataset(serial) as whole, open_dataset(decomposed) as split:
        a, b = whole.mesh(0), split.mesh(0)
        order_a, order_b = _by_position(a), _by_position(b)
        where = np.asarray(a.points)[order_a]
        want = np.asarray(a.point_data["T"], dtype=float)[order_a]
        got = np.asarray(b.point_data["T"], dtype=float)[order_b]
        inside = ((where > 0) & (where < 4)).all(axis=1)
        assert inside.sum() == 27
        assert np.abs(got - want)[inside].max() <= 1e-9
        assert (want[~inside] == 1000.0).all()
        assert (got[~inside] == 1000.0).any()  # boundary points away from the seams keep the patch value
