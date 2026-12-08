"""Tests for the standalone case-preview render script."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import dashboard.upload_plugin as upload_plugin
from scripts.render_case_preview import _select_field
from tests.fixtures.figures import read_figure_html

_PROJECT_ROOT = Path(__file__).parent.parent


def test_explicit_field_wins_over_available_fields():
    assert _select_field("p", ["U", "p"]) == "p"


def test_defaults_to_first_available_field():
    assert _select_field("", ["Vm", "p"]) == "Vm"


def test_empty_when_no_field_and_no_available_fields():
    assert _select_field("", []) == ""


def test_preview_subprocess_adds_html_only_flag_when_requested(monkeypatch, tmp_path):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    upload_plugin._run_preview_subprocess(
        tmp_path / "case.vtu", "fig-case", "auto", html_only=True
    )

    assert captured["command"][-1] == "--html-only"


def _run_script(tmp_path, *extra: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PROJECT_ROOT": str(tmp_path), "PYVISTA_OFF_SCREEN": "true"}
    env.pop("QUARTO_PROJECT_DIR", None)
    return subprocess.run(
        [sys.executable, str(_PROJECT_ROOT / "scripts" / "render_case_preview.py"), "--fig-id", "fig-case", *extra],
        capture_output=True, text=True, env=env, timeout=300, cwd=str(tmp_path),
    )


def test_script_renders_a_case_end_to_end(tmp_path, niederer_case):
    proc = _run_script(tmp_path, "--case", str(niederer_case), "--decimate", "auto")

    assert proc.returncode == 0, proc.stderr
    payload = json.loads([line for line in proc.stdout.splitlines() if line.strip()][-1])
    assert payload == {
        "status": "ok",
        "field": "Jsi",
        "fields": ["Jsi", "Vm", "activationTime", "externalStimulusCurrent", "ionicCurrent"],
    }
    figures = tmp_path / "state" / "figures"
    assert (figures / "fig-case.png").exists()
    html = read_figure_html(figures / "fig-case.html")
    assert html.active_field == "Jsi"
    assert html.selector_fields == payload["fields"]
    assert html.step_on_load == 4


def test_script_honours_field_and_html_only(tmp_path, niederer_case):
    proc = _run_script(tmp_path, "--case", str(niederer_case), "--field", "Vm", "--html-only")

    assert proc.returncode == 0, proc.stderr
    figures = tmp_path / "state" / "figures"
    assert read_figure_html(figures / "fig-case.html").active_field == "Vm"
    assert not (figures / "fig-case.png").exists()


def test_script_fails_with_a_traceback_for_a_missing_case(tmp_path):
    proc = _run_script(tmp_path, "--case", str(tmp_path / "nope.vtu"))

    assert proc.returncode != 0
    assert "nope.vtu" in proc.stderr
