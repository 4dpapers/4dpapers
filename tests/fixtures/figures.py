"""Helpers for tests that run the figure pipeline and look at what it produced."""
from __future__ import annotations

import base64
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from tests.fixtures.niederer import NIEDERER_SERIES

HARNESS = Path(__file__).with_name("run_figure_js.js")


@dataclass
class HookRun:
    code: int
    log: str
    stdout: str

    def lines(self, needle: str) -> list[str]:
        return [line for line in self.log.splitlines() if needle in line]


@dataclass
class Paper:
    root: Path
    run: Callable[[], HookRun]

    @property
    def figures(self) -> Path:
        return self.root / "state" / "figures"

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def state(self, name: str, payload: dict) -> Path:
        return self.write(f"state/{name}", json.dumps(payload))

    def produced(self) -> set[str]:
        return {p.name for p in self.figures.iterdir()} if self.figures.is_dir() else set()


def shortcode(kind: str, **attrs) -> str:
    """A shortcode with double-quoted attributes; `src` defaults to the Niederer series."""
    if kind in ("4d-image", "4d-video", "4d-timeseries"):
        attrs.setdefault("src", str(NIEDERER_SERIES))
    body = " ".join(f'{key}="{value}"' for key, value in attrs.items())
    return "{{< " + kind + " " + body + " >}}\n"


# ── Reading a generated interactive figure ────────────────────────────────────


def _json_after(text: str, marker: str):
    return json.JSONDecoder().raw_decode(text, text.index(marker) + len(marker))[0]


def _decode(b64: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype="<f4")


@dataclass
class FigureHtml:
    """The data a generated vtk.js figure embeds for its controls."""

    time_indices: list[int]
    time_idx: int
    active_field: str
    field_ranges: dict
    time_ranges: dict
    time_labels: list[str]
    field_data: dict
    time_data: dict
    selector_fields: list[str]
    time_points: list[str]

    @property
    def step_on_load(self) -> int | None:
        return self.time_indices[self.time_idx] if self.time_indices else None

    @property
    def range_on_load(self) -> list[float] | None:
        """The range the script applies when it shows its first frame."""
        ranges = self.time_ranges if self.time_indices else self.field_ranges
        return ranges.get(self.active_field)

    def frame(self, index: int, field_name: str | None = None) -> np.ndarray:
        return _decode(self.time_data[field_name or self.active_field][index])

    def values_on_load(self) -> np.ndarray:
        if self.time_indices:
            return self.frame(self.time_idx)
        return _decode(self.field_data[self.active_field])


def read_figure_html(path: Path) -> FigureHtml:
    text = Path(path).read_text(encoding="utf-8")
    controls = text[text.rindex("var TIME_INDICES"):]
    select = re.search(r'<select id="cs-field-sel-[^"]*"[^>]*>(.*?)</select>', text, re.DOTALL)
    return FigureHtml(
        time_indices=_json_after(controls, "var TIME_INDICES = "),
        time_idx=int(re.search(r"_timeIdx=(\d+)", controls).group(1)),
        active_field=_json_after(controls, "ACTIVE_FIELD="),
        field_ranges=_json_after(controls, "FIELD_RANGES="),
        time_ranges=_json_after(controls, "TIME_GLOBAL_RANGE="),
        time_labels=_json_after(controls, "TIME_LABELS="),
        field_data=_json_after(controls, "FIELD_DATA="),
        time_data=_json_after(controls, "TIME_DATA="),
        time_points=_json_after(controls, "TIME_POINTS="),
        selector_fields=re.findall(r'<option value="([^"]*)"', select.group(1)) if select else [],
    )


def step_of(values: np.ndarray, sim, field_name: str) -> int:
    """Which timestep of `sim` these values of `field_name` are. Fails unless exactly one matches."""
    matches = []
    for step in range(sim.n_steps):
        mesh = sim.mesh(step)
        for data in (mesh.point_data, mesh.cell_data):
            if field_name not in data:
                continue
            reference = np.asarray(data[field_name], dtype=np.float32)
            if reference.shape == np.shape(values) and np.allclose(reference, values, rtol=1e-5, atol=1e-6):
                matches.append(step)
                break
    assert len(matches) == 1, f"values match steps {matches}, expected exactly one"
    return matches[0]


# ── Observing static renders ──────────────────────────────────────────────────


@dataclass
class Shot:
    file: str | None
    camera_position: tuple
    background: tuple
    actors: list[dict]

    @property
    def mesh(self) -> dict:
        """The first data actor: the figure's (primary) surface."""
        return self.actors[0]


@dataclass
class ScreenshotSpy:
    shots: list[Shot] = field(default_factory=list)
    exports: int = 0

    def install(self, monkeypatch) -> None:
        import pyvista as pv

        spy = self
        original_screenshot = pv.Plotter.screenshot
        original_export = pv.Plotter.export_html

        def screenshot(plotter, filename=None, *args, **kwargs):
            actors = []
            for actor in plotter.renderer.actors.values():
                dataset = getattr(getattr(actor, "mapper", None), "dataset", None)
                if dataset is None or not hasattr(dataset, "n_points"):
                    continue
                scalars = dataset.active_scalars
                actors.append({
                    "clim": tuple(actor.mapper.scalar_range),
                    "scalars_name": dataset.active_scalars_name,
                    "scalars": None if scalars is None else np.array(scalars),
                    "n_points": dataset.n_points,
                    "n_cells": dataset.n_cells,
                    "cmap": getattr(getattr(actor.mapper.lookup_table, "cmap", None), "name", None),
                })
            spy.shots.append(Shot(
                file=None if filename is None else str(filename),
                camera_position=tuple(plotter.camera.position),
                background=tuple(plotter.background_color.float_rgb),
                actors=actors,
            ))
            return original_screenshot(plotter, filename, *args, **kwargs)

        def export_html(plotter, *args, **kwargs):
            spy.exports += 1
            return original_export(plotter, *args, **kwargs)

        monkeypatch.setattr(pv.Plotter, "screenshot", screenshot)
        monkeypatch.setattr(pv.Plotter, "export_html", export_html)

    def for_file(self, name: str) -> Shot:
        found = [shot for shot in self.shots if shot.file and Path(shot.file).name == name]
        assert len(found) == 1, f"expected one render of {name}, saw {[s.file for s in self.shots]}"
        return found[0]

    def reset(self) -> None:
        self.shots.clear()
        self.exports = 0

    @property
    def renders(self) -> int:
        return len(self.shots) + self.exports


# ── Executing the generated JavaScript ────────────────────────────────────────


def run_figure_js(node_bin: str, html_path: Path, actions: list[dict] | None = None) -> dict:
    """Load a generated figure's control scripts in Node against a stub vtk.js scene.

    Returns what the scripts did: `posted` (messages sent to the parent page,
    tagged with the phase "load" or the index of the action that caused
    them) and `applied` (every scalar array put on screen, with its range).
    """
    result = subprocess.run(
        [node_bin, str(HARNESS), str(html_path), json.dumps(actions or [])],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, f"figure script failed in Node:\n{result.stderr}"
    report = json.loads(result.stdout)
    for entry in report["applied"]:
        entry["values"] = _decode(entry.pop("values_b64"))
    return report


def scripts_in(html: str) -> list[str]:
    """The inline scripts of a snippet or page."""
    return re.findall(r"<script>(.*?)</script>", html, re.DOTALL)


def check_js_syntax(node_bin: str, script: str, tmp_path: Path, name: str = "snippet") -> None:
    path = tmp_path / f"{name}.js"
    path.write_text(script, encoding="utf-8")
    result = subprocess.run([node_bin, "--check", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, f"generated JavaScript does not parse:\n{result.stderr}"
