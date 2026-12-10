"""The `fourdpapers` command: every subcommand, run for real, read as JSON."""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from fourdpapers import cli
from fourdpapers.publish import find_quarto
from fourdpapers.readers import open_dataset
from tests.fixtures.figures import shortcode
from tests.fixtures.niederer import NIEDERER_DIR, NIEDERER_SERIES

REPO = Path(__file__).resolve().parents[1]
needs_quarto = pytest.mark.skipif(find_quarto() is None, reason="quarto executable not installed")
needs_latex = pytest.mark.skipif(shutil.which("lualatex") is None, reason="lualatex executable not installed")

_PROJECT_ENV = ("QUARTO_PROJECT_DIR", "PROJECT_ROOT", "FOURD_IGNORE_UI_STATE")


@pytest.fixture
def run(capsys, monkeypatch, tmp_path):
    """Run the command in-process; returns (exit code, the JSON it printed)."""
    for name in _PROJECT_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)

    def invoke(*argv) -> tuple[int, dict]:
        capsys.readouterr()
        code = cli.main([str(arg) for arg in argv])
        out = capsys.readouterr().out
        # stdout is one JSON document and nothing else.
        return code, json.loads(out)

    return invoke


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG file"
    return struct.unpack(">II", data[16:24])


@pytest.fixture
def workspace(tmp_path, run) -> Path:
    """An initialised workspace holding the Niederer data and one figure."""
    root = tmp_path / "paper"
    code, _ = run("init", root, "--no-starter")
    assert code == 0
    shutil.copytree(NIEDERER_DIR, root / "data" / "niederer")
    (root / "main.qmd").write_text(
        "---\ntitle: CLI paper\nformat: html\n---\n\nCLI_SENTINEL\n\n"
        + shortcode("4d-image", id="slab", src="data/niederer/niederer.vtk.series", field="Vm", time="last"),
        encoding="utf-8",
    )
    return root


# ── inspect ───────────────────────────────────────────────────────────────────


def test_inspect_describes_the_example(run):
    code, result = run("inspect", NIEDERER_SERIES, "--all-steps")
    assert code == 0 and result["ok"] is True
    assert result["format"] == "series" and result["n_steps"] == 8
    assert len(result["time_steps"]) == 8 and result["time_steps"] == sorted(result["time_steps"])
    assert result["mesh"] == {
        "type": "PolyData", "n_points": 11052, "n_cells": 11050, "bounds": pytest.approx(result["mesh"]["bounds"]),
    }
    assert set(result["fields"]) == {"Jsi", "Vm", "activationTime", "externalStimulusCurrent", "ionicCurrent"}
    assert result["fields"]["Vm"]["association"] == "point" and result["fields"]["Vm"]["components"] == 1
    with open_dataset(NIEDERER_SERIES) as dataset:
        assert result["fields"]["Vm"]["range"] == pytest.approx(list(dataset.field_range("Vm")))
    assert result["ranges_cover"] == "all steps"


def test_inspect_one_step_and_without_ranges(run):
    code, result = run("inspect", NIEDERER_SERIES, "--step", "0")
    assert code == 0 and result["step"] == 0 and result["ranges_cover"] == "step 0"
    with open_dataset(NIEDERER_SERIES) as dataset:
        assert result["fields"]["Vm"]["range"] == pytest.approx(list(dataset.field_range("Vm", [0])))
    code, result = run("inspect", NIEDERER_SERIES, "--no-ranges")
    assert code == 0 and "range" not in result["fields"]["Vm"] and result["ranges_cover"] is None


def test_inspect_reports_vectors_and_cell_data(run, tmp_path):
    import numpy as np
    import pyvista as pv

    mesh = pv.Plane(i_resolution=2, j_resolution=2)
    mesh.point_data["U"] = np.tile([3.0, 4.0, 0.0], (mesh.n_points, 1))
    mesh.cell_data["p"] = np.arange(mesh.n_cells, dtype=float)
    mesh.save(tmp_path / "m.vtp")
    code, result = run("inspect", tmp_path / "m.vtp")
    assert code == 0
    assert result["fields"]["U"] == {
        "association": "point", "components": 3, "dtype": "float64", "range": [5.0, 5.0],
    }
    assert result["fields"]["p"]["association"] == "cell" and result["fields"]["p"]["range"] == [0.0, 3.0]


@pytest.mark.parametrize("argument, needle", [
    ("missing.vtu", "No such file"),
    ("notes.docx", "Unsupported format"),
])
def test_inspect_fails_as_json(run, tmp_path, argument, needle):
    (tmp_path / "notes.docx").write_text("x")
    code, result = run("inspect", tmp_path / argument)
    assert code == 1 and result["ok"] is False and needle in result["error"]


def test_inspect_rejects_a_step_that_does_not_exist(run):
    code, result = run("inspect", NIEDERER_SERIES, "--step", "8")
    assert code == 1 and "steps 0 to 7" in result["error"]


# ── snapshot ──────────────────────────────────────────────────────────────────


def test_snapshot_writes_a_picture_and_says_what_it_shows(run, tmp_path):
    code, result = run("snapshot", NIEDERER_SERIES, "--field", "Vm", "--time", "last", "-o", tmp_path / "out" / "s.png")
    assert code == 0 and result["ok"] is True
    assert png_size(Path(result["output"])) == (900, 600)
    assert (result["field"], result["step"], result["n_steps"]) == ("Vm", 7, 8)
    with open_dataset(NIEDERER_SERIES) as dataset:
        assert result["range"] == pytest.approx(list(dataset.field_range("Vm")))
        assert result["time"] == dataset.time_steps[7]
    assert set(result["camera"]) >= {"position", "focal_point", "view_up"}
    # Only the picture: no vector twin, no state, no cache where the command ran.
    assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["s.png"]
    assert not (tmp_path / ".cache").exists() and not (tmp_path / "state").exists()


def test_snapshot_camera_can_be_fed_back_and_changed(run, tmp_path):
    _, first = run("snapshot", NIEDERER_SERIES, "--field", "Vm", "-o", tmp_path / "a.png")
    _, same = run("snapshot", NIEDERER_SERIES, "--field", "Vm", "-o", tmp_path / "b.png",
                  "--camera", json.dumps(first["camera"]))
    for key, value in first["camera"].items():
        assert same["camera"][key] == pytest.approx(value), key
    assert (tmp_path / "a.png").read_bytes() == (tmp_path / "b.png").read_bytes()

    camera_file = tmp_path / "cam.json"
    camera_file.write_text(json.dumps(
        {"position": [0.01, 0.0015, 0.08], "focal_point": [0.01, 0.0015, 0.0035], "view_up": [0, 1, 0]}))
    _, moved = run("snapshot", NIEDERER_SERIES, "--field", "Vm", "-o", tmp_path / "c.png", "--camera", f"@{camera_file}")
    assert moved["camera"]["position"] == [0.01, 0.0015, 0.08]
    assert (tmp_path / "c.png").read_bytes() != (tmp_path / "a.png").read_bytes()

    _, preset = run("snapshot", NIEDERER_SERIES, "-o", tmp_path / "d.png", "--camera", "xy")
    assert preset["ok"] and preset["field"] is None and preset["range"] is None
    assert preset["camera"]["position"][2] > preset["camera"]["focal_point"][2]


def test_snapshot_can_also_write_the_interactive_figure(run, tmp_path):
    from tests.fixtures.figures import read_figure_html

    code, result = run("snapshot", NIEDERER_SERIES, "--field", "Vm", "--time", "2",
                       "-o", tmp_path / "s.png", "--html", tmp_path / "s.html")
    assert code == 0
    html = read_figure_html(Path(result["html"]))
    assert html.active_field == "Vm" and html.step_on_load == 2
    assert html.range_on_load == pytest.approx(result["range"])


@pytest.mark.parametrize("extra, needle", [
    (["--field", "Nope"], "'Nope' is not in the data"),
    (["--time", "99"], "steps 0 to 7"),
    (["--camera", "sideways"], "camera must be one of"),
    (["--camera", '{"position": [0, 0, 1]}'], "invalid camera"),
])
def test_snapshot_refuses_what_it_cannot_draw(run, tmp_path, extra, needle):
    code, result = run("snapshot", NIEDERER_SERIES, "-o", tmp_path / "s.png", *extra)
    assert code == 1 and result["ok"] is False and needle in result["error"]
    assert not (tmp_path / "s.png").exists()
    if "Nope" in extra:
        assert "Vm" in result["available_fields"]


# ── init ──────────────────────────────────────────────────────────────────────


def test_init_makes_an_empty_directory_a_workspace(run, tmp_path):
    root = tmp_path / "new" / "paper"
    code, result = run("init", root)
    assert code == 0 and result["project"] == str(root.resolve())
    assert {"main.qmd", "sections/01_introduction.qmd", "_quarto.yml", ".gitignore"} <= set(result["created"])
    assert result["linked"] == ["_extensions", "_quarto-apphtml.yml", "_quarto-paperview.yml"]
    assert (root / "_extensions" / "4dpaper" / "shortcodes.lua").is_file()
    assert (root / "_extensions").resolve() == (REPO / "_extensions").resolve()
    assert (root / "state" / "figures").is_dir() and (root / "_output").is_dir()
    assert "jupyter" not in (root / "main.qmd").read_text(), "a starter with no cells needs no kernel"


def test_init_is_safe_to_repeat_and_keeps_the_authors_files(run, tmp_path):
    root = tmp_path / "paper"
    run("init", root)
    (root / "main.qmd").write_text("# mine\n")
    (root / "_quarto.yml").write_text("project:\n  output-dir: _output\n")
    code, result = run("init", root)
    assert code == 0 and result["created"] == []
    assert (root / "main.qmd").read_text() == "# mine\n"
    assert (root / "_quarto.yml").read_text() == "project:\n  output-dir: _output\n"
    assert not (root / "_extensions" / "_extensions").exists()


def test_init_gives_an_existing_project_no_starter_paper(run, tmp_path):
    root = tmp_path / "paper"
    root.mkdir()
    (root / "thesis.qmd").write_text("# existing\n")
    code, result = run("init", root)
    assert code == 0 and not (root / "main.qmd").exists()
    assert "_quarto.yml" in result["created"]


def test_init_links_beside_the_projects_own_extensions(run, tmp_path):
    root = tmp_path / "paper"
    (root / "_extensions" / "other").mkdir(parents=True)
    (root / "_extensions" / "other" / "_extension.yml").write_text("title: other\n")
    code, result = run("init", root, "--no-starter")
    assert code == 0 and "_extensions/4dpaper" in result["linked"]
    assert (root / "_extensions" / "4dpaper").is_symlink()
    assert (root / "_extensions" / "other" / "_extension.yml").read_text() == "title: other\n"
    assert not (root / "main.qmd").exists()


def test_init_replaces_a_dangling_link_and_reports_what_it_left(run, tmp_path, capsys):
    root = tmp_path / "paper"
    root.mkdir()
    os.symlink("../../nowhere", root / "_extensions")
    (root / "_quarto-paperview.yml").write_text("# my own profile\n")
    code, result = run("init", root, "--no-starter")
    assert code == 0
    assert (root / "_extensions" / "4dpaper" / "_extension.yml").is_file()
    assert (root / "_quarto-paperview.yml").read_text() == "# my own profile\n"
    assert any("_quarto-paperview.yml exists" in warning for warning in result["warnings"])


# ── validate ──────────────────────────────────────────────────────────────────


def test_validate_passes_a_good_paper(run, workspace):
    code, result = run("validate", workspace / "main.qmd")
    assert code == 0 and result["ok"] is True and result["errors"] == []
    assert result["paper"] == "main.qmd" and result["documents"] == ["main.qmd"]
    assert [(f["id"], f["kind"]) for f in result["figures"]] == [("slab", "4d-image")]
    assert result["figures"][0]["sources"] == [str((workspace / "data/niederer/niederer.vtk.series").resolve())]
    # A project directory names its main paper.
    assert run("validate", workspace)[1]["paper"] == "main.qmd"


def test_validate_finds_every_kind_of_problem_with_file_and_line(run, workspace):
    (workspace / "sections").mkdir()
    (workspace / "sections" / "results.qmd").write_text(
        "## Results\n\n"
        + shortcode("4d-image", id="gone", src="data/absent.vtu", field="U")
        + "\n" + shortcode("4d-image", id="slab", src="data/niederer/niederer.vtk.series", field="Vm", time="first")
        + "\n" + shortcode("4d-image", id="typo", src="data/niederer/niederer.vtk.series", field="Vmm", fields="Vm,Nope")
        + "\n" + shortcode("4d-image", id="far", src="@hpc/case.foam")
        + "\n" + shortcode("4d-image", id="late", src="data/niederer/niederer.vtk.series", field="Vm", time="40")
        + "\n{{< 4d-imgae id=\"x\" >}}\n"
    )
    (workspace / "main.qmd").write_text(
        (workspace / "main.qmd").read_text() + "\n{{< include sections/results.qmd >}}\n"
    )

    code, result = run("validate", workspace / "main.qmd")

    assert code == 1 and result["ok"] is False
    assert result["documents"] == ["main.qmd", "sections/results.qmd"]
    by_code = {issue["code"]: issue for issue in result["errors"]}
    assert set(by_code) == {"missing-source", "duplicate-id", "unknown-field", "unknown-shortcut"}
    assert (by_code["missing-source"]["file"], by_code["missing-source"]["line"], by_code["missing-source"]["figure"]) \
        == ("sections/results.qmd", 3, "gone")
    assert by_code["duplicate-id"]["figure"] == "slab" and "main.qmd" in by_code["duplicate-id"]["message"]
    unknown = [issue["message"] for issue in result["errors"] if issue["code"] == "unknown-field"]
    assert len(unknown) == 2 and "'Vmm'" in unknown[0] and "'Nope'" in unknown[1] and "activationTime" in unknown[0]
    assert "@hpc" in by_code["unknown-shortcut"]["message"]
    warning_codes = {issue["code"] for issue in result["warnings"]}
    assert warning_codes == {"shortcode", "time-out-of-range"}
    assert any("4d-imgae" in issue["message"] and issue["line"] == 13 for issue in result["warnings"])


def test_validate_without_data_checks_paths_only(run, workspace):
    (workspace / "main.qmd").write_text(
        shortcode("4d-image", id="typo", src="data/niederer/niederer.vtk.series", field="Vmm"))
    code, result = run("validate", workspace / "main.qmd", "--no-data")
    assert code == 0 and result["data_checked"] is False


def test_validate_says_when_the_project_is_not_wired(run, tmp_path):
    (tmp_path / "bare").mkdir()
    (tmp_path / "bare" / "main.qmd").write_text("# T\n")
    code, result = run("validate", tmp_path / "bare" / "main.qmd")
    assert code == 1
    messages = " ".join(issue["message"] for issue in result["errors"])
    assert "fourdpapers init" in messages and {issue["code"] for issue in result["errors"]} == {"project"}


def test_validate_needs_a_paper(run, tmp_path):
    code, result = run("validate", tmp_path / "nothing.qmd")
    assert code == 1 and "not a .qmd file" in result["error"]


# ── state ─────────────────────────────────────────────────────────────────────

CAMERA = {"position": [1.0, 2.0, 3.0], "focal_point": [0.0, 0.0, 0.0], "view_up": [0.0, 0.0, 1.0]}


def test_state_round_trip(run, tmp_path):
    project = tmp_path / "paper"
    project.mkdir()
    code, shown = run("state", "show", "fig-a", "--project", project)
    assert code == 0 and shown["camera"] is None and shown["selection"] == {} and shown["locked"] is False

    code, saved = run("state", "set-camera", "fig-a", "--project", project, "--camera", json.dumps(CAMERA))
    assert code == 0 and saved["changed"] is True and saved["camera"] == CAMERA
    assert json.loads((project / "state" / "camera_fig-a.json").read_text()) == CAMERA
    assert run("state", "set-camera", "fig-a", "--project", project, "--camera", json.dumps(CAMERA))[1]["changed"] is False

    code, selected = run("state", "set-field", "fig-a", "--project", project, "--field", "U", "--time", "3")
    assert code == 0 and selected["selection"] == {"field": "U", "time": "3"}

    code, listed = run("state", "list", "--project", project)
    assert [figure["fig_id"] for figure in listed["figures"]] == ["fig-a"]

    code, cleared = run("state", "clear", "fig-a", "--project", project)
    assert code == 0 and sorted(cleared["removed"]) == ["camera_fig-a.json", "field_fig-a.json"]
    assert cleared["camera"] is None and not list((project / "state").glob("*.json"))


@pytest.mark.parametrize("argv, needle", [
    (["show", "../etc"], "invalid figure id"),
    (["set-camera", "fig", "--camera", "xy"], "not a view preset"),
    (["set-camera", "fig", "--camera", '{"position": 1}'], "invalid camera"),
    (["set-field", "fig"], "needs --field and/or --time"),
])
def test_state_refuses_bad_input(run, tmp_path, argv, needle):
    code, result = run("state", *argv, "--project", tmp_path)
    assert code == 1 and needle in result["error"]
    assert not (tmp_path / "state").exists()


# ── render ────────────────────────────────────────────────────────────────────


@needs_quarto
def test_render_html_is_one_self_contained_file_and_state_shows_the_figure(run, workspace, tmp_path):
    code, result = run("render", workspace / "main.qmd", "--to", "html", "-o", tmp_path / "paper.html")
    assert code == 0, result
    assert result["format"] == "html" and result["output"] == str(tmp_path / "paper.html")
    text = (tmp_path / "paper.html").read_text(encoding="utf-8")
    assert "CLI_SENTINEL" in text and "srcdoc=" in text and result["bytes"] == len(text.encode())
    assert (workspace / "_output" / "main-standalone.html").is_file()

    code, shown = run("state", "show", "slab", "--project", workspace)
    assert shown["shows"]["field"] == "Vm" and shown["shows"]["step"] == 7
    assert {"slab.html", "slab.png", "slab.meta.json"} <= set(shown["generated"])


@needs_quarto
def test_render_honours_saved_selections_unless_told_not_to(run, workspace):
    run("state", "set-field", "slab", "--project", workspace, "--time", "0")
    code, result = run("render", workspace, "--to", "preview")
    assert code == 0 and any("overrides the shortcode" in warning for warning in result["warnings"])
    assert run("state", "show", "slab", "--project", workspace)[1]["shows"]["step"] == 0

    code, result = run("render", workspace, "--to", "preview", "--ignore-ui-state")
    assert code == 0 and result["warnings"] == []
    assert run("state", "show", "slab", "--project", workspace)[1]["shows"]["step"] == 7


@needs_quarto
@needs_latex
def test_render_pdf(run, workspace):
    code, result = run("render", workspace / "main.qmd", "--to", "pdf")
    assert code == 0, result
    assert Path(result["output"]).read_bytes().startswith(b"%PDF-")


@needs_quarto
def test_render_failure_carries_the_log(run, workspace):
    (workspace / "main.qmd").write_text(shortcode("4d-image", id="gone", src="data/absent.vtu"))
    code, result = run("render", workspace / "main.qmd", "--to", "html", "--log-lines", "40")
    assert code == 1 and result["ok"] is False and result["exit_code"] != 0
    assert any("absent.vtu" in line for line in result["log"])


# ── doctor ────────────────────────────────────────────────────────────────────


def _checks(result) -> dict:
    return {check["name"]: check for check in result["checks"]}


def _fake_quarto(directory: Path, version: str) -> Path:
    directory.mkdir(exist_ok=True)
    script = directory / "quarto"
    script.write_text(f"#!/bin/sh\necho {version}\n")
    script.chmod(0o755)
    return directory


def test_doctor_reports_every_check_in_one_object(run):
    code, result = run("doctor")
    checks = _checks(result)
    assert {"python", "quarto", "lualatex", "node", "pyvista", "vtk", "offscreen"} <= set(checks)
    for check in result["checks"]:
        assert check["status"] in ("ok", "warning", "error") and check["detail"]
        assert ("fix" in check) == (check["status"] != "ok")
    assert checks["python"]["status"] == "ok" and checks["pyvista"]["status"] == "ok"
    assert checks["vtk"]["status"] == "ok" and checks["offscreen"]["status"] == "ok", checks["offscreen"]
    # ok and the exit status follow the errors, and only the errors.
    assert result["ok"] == (code == 0) == all(c["status"] != "error" for c in result["checks"])


def test_doctor_warns_about_a_quarto_that_is_not_the_pinned_one(run, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{_fake_quarto(tmp_path / 'bin', '1.7.0')}{os.pathsep}{os.environ['PATH']}")
    code, result = run("doctor")
    quarto = _checks(result)["quarto"]
    assert quarto["status"] == "warning" and "1.7.0" in quarto["detail"] and "1.8.27" in quarto["detail"]
    assert "1.8.27" in quarto["fix"]
    assert code == (0 if result["ok"] else 1) and "quarto" not in result.get("error", "")


def test_doctor_accepts_the_pinned_quarto(run, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{_fake_quarto(tmp_path / 'bin', '1.8.27')}{os.pathsep}{os.environ['PATH']}")
    _, result = run("doctor")
    assert _checks(result)["quarto"]["status"] == "ok"


def test_doctor_fails_without_quarto_and_only_warns_without_lualatex(run, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(cli, "find_quarto", lambda: None)
    code, result = run("doctor")
    checks = _checks(result)
    assert checks["quarto"]["status"] == "error" and "https://quarto.org" in checks["quarto"]["fix"]
    assert checks["lualatex"]["status"] == "warning" and "PDF" in checks["lualatex"]["detail"]
    assert checks["node"]["status"] == "ok"  # tests only: informational
    assert code == 1 and result["ok"] is False and "quarto" in result["error"]


def test_doctor_runs_the_project_wiring_check(run, tmp_path):
    (tmp_path / "bare").mkdir()
    _, bare = run("doctor", "--project", tmp_path / "bare")
    project = _checks(bare)["project"]
    assert project["status"] == "error" and "fourdpapers init" in project["fix"]
    assert bare["ok"] is False

    code, _ = run("init", tmp_path / "wired")
    assert code == 0
    _, wired = run("doctor", "--project", tmp_path / "wired")
    assert _checks(wired)["project"]["status"] == "ok"
    assert "project" not in _checks(run("doctor")[1])

    _, absent = run("doctor", "--project", tmp_path / "nowhere")
    assert _checks(absent)["project"]["status"] == "error"


# ── --format text ─────────────────────────────────────────────────────────────


@pytest.fixture
def run_text(capsys, monkeypatch, tmp_path):
    """Run the command in-process; returns (exit code, stdout, stderr) as text."""
    for name in _PROJECT_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)

    def invoke(*argv) -> tuple[int, str, str]:
        capsys.readouterr()
        code = cli.main([str(arg) for arg in argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return invoke


def test_json_stays_the_default_and_can_be_asked_for(run, run_text):
    assert run("inspect", NIEDERER_SERIES)[1]["ok"] is True
    code, out, _ = run_text("--format", "json", "inspect", NIEDERER_SERIES)
    assert code == 0 and json.loads(out)["ok"] is True


def test_format_is_accepted_after_the_command_too(run_text):
    code, out, _ = run_text("inspect", NIEDERER_SERIES, "--format", "text")
    assert code == 0 and not out.lstrip().startswith("{")


def test_inspect_as_text_is_a_table_of_fields(run_text):
    code, out, _ = run_text("--format", "text", "inspect", NIEDERER_SERIES, "--all-steps")
    assert code == 0
    lines = out.splitlines()
    header = next(line for line in lines if line.split()[:2] == ["FIELD", "ASSOCIATION"])
    assert "COMPONENTS" in header and "RANGE" in header
    vm = next(line for line in lines if line.split()[:1] == ["Vm"])
    assert "point" in vm
    assert any("steps" in line for line in lines[:4])


def test_inspect_failure_as_text_keeps_the_exit_status(run_text, tmp_path):
    code, out, err = run_text("--format", "text", "inspect", tmp_path / "missing.vtk")
    assert code == 1 and "error:" in err and out == ""


def test_validate_as_text_prints_file_line_message(run_text, workspace):
    main = workspace / "main.qmd"
    main.write_text(
        main.read_text() + "\n\n" + shortcode("4d-image", id="bad", src="data/niederer/niederer.vtk.series", field="Nope"),
        encoding="utf-8",
    )
    code, out, err = run_text("--format", "text", "validate", main)
    assert code == 1
    issue = next(line for line in out.splitlines() if "unknown-field" in line or "Nope" in line)
    assert issue.startswith("main.qmd:") and issue.split(":")[1].isdigit() and "Nope" in issue
    assert "problem" in err


def test_validate_as_text_for_a_good_paper(run_text, workspace):
    code, out, _ = run_text("--format", "text", "validate", workspace / "main.qmd")
    assert code == 0 and "no problems" in out.lower() and "1 figure" in out


def test_doctor_as_text_is_one_line_per_check(run_text, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{_fake_quarto(tmp_path / 'bin', '1.7.0')}{os.pathsep}{os.environ['PATH']}")
    code, out, _ = run_text("--format", "text", "doctor")
    lines = out.splitlines()
    quarto = next(line for line in lines if line.startswith("warning") and "quarto" in line)
    assert "1.7.0" in quarto
    assert any(line.startswith("ok") and "python" in line for line in lines)
    assert any(line.strip().startswith("fix:") and "1.8.27" in line for line in lines)
    assert code in (0, 1)


def test_other_commands_have_a_text_summary(run_text, tmp_path):
    code, out, _ = run_text("--format", "text", "init", tmp_path / "w")
    assert code == 0 and str(tmp_path / "w") in out and not out.lstrip().startswith("{")
    code, out, _ = run_text(
        "--format", "text", "snapshot", NIEDERER_SERIES, "--field", "Vm", "-o", tmp_path / "s.png")
    assert code == 0 and str(tmp_path / "s.png") in out and "Vm" in out
    code, out, _ = run_text("--format", "text", "state", "list", "--project", tmp_path / "w")
    assert code == 0 and not out.lstrip().startswith("{")


def test_a_bad_format_is_a_usage_error(tmp_path):
    out = subprocess.run(
        [sys.executable, "-m", "fourdpapers", "--format", "yaml", "doctor"], capture_output=True, text=True, cwd=tmp_path)
    assert out.returncode == 2 and "usage:" in out.stderr and out.stdout == ""


# ── help ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "command", ["inspect", "snapshot", "init", "validate", "render", "state", "doctor", "serve"])
def test_every_subcommand_help_has_examples(command, tmp_path):
    out = subprocess.run(
        [sys.executable, "-m", "fourdpapers", command, "--help"], capture_output=True, text=True, cwd=tmp_path, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "Examples:" in out.stdout and f"fourdpapers {command}" in out.stdout.split("Examples:")[1]


def test_help_examples_keep_their_line_breaks(tmp_path):
    out = subprocess.run(
        [sys.executable, "-m", "fourdpapers", "snapshot", "--help"], capture_output=True, text=True, cwd=tmp_path)
    commands = [line.strip() for line in out.stdout.split("Examples:")[1].splitlines() if line.strip()]
    # Two examples, each whole on its own line (the default formatter would re-wrap them into prose).
    assert len(commands) == 2 and all(line.startswith("fourdpapers snapshot ") for line in commands)
    assert "--field Vm --time last -o /tmp/vm.png" in commands[0]


# ── The command as installed ──────────────────────────────────────────────────


def test_console_script_is_registered():
    scripts = {entry.name: entry.value for entry in metadata.distribution("fourdpapers").entry_points}
    assert scripts.get("fourdpapers") == "fourdpapers.cli:main"


def test_module_invocation_prints_json_only_on_stdout(tmp_path):
    out = subprocess.run(
        [sys.executable, "-m", "fourdpapers", "snapshot", str(NIEDERER_SERIES), "--field", "Vm", "-o", str(tmp_path / "s.png")],
        capture_output=True, text=True, cwd=tmp_path, timeout=300,
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout)["ok"] is True
    assert "Generated (PNG)" in out.stderr


def test_usage_errors_exit_2(tmp_path):
    out = subprocess.run([sys.executable, "-m", "fourdpapers", "snapshot"], capture_output=True, text=True, cwd=tmp_path)
    assert out.returncode == 2 and "usage:" in out.stderr and out.stdout == ""


def test_serve_passes_its_options_to_the_server(tmp_path):
    out = subprocess.run(
        [sys.executable, "-m", "fourdpapers", "serve", "--workspace", str(tmp_path / "absent"), "--port", "5999"],
        capture_output=True, text=True, cwd=tmp_path, timeout=60,
    )
    assert out.returncode == 2 and "Workspace does not exist" in out.stderr
