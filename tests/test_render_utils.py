"""Source path resolution and the freshness check behind the figure cache."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from fourdpaper.lib.utils import (
    code_fingerprint, fingerprint, outputs_fresh, resolve_src_path, write_meta,
)
from fourdpapers.project import Project


class TestResolveSrcPath:
    def test_relative_path_is_inside_the_current_project(self, tmp_path, monkeypatch):
        monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path))
        assert resolve_src_path("data/case.vtu") == (tmp_path / "data" / "case.vtu").resolve()

    def test_project_is_read_at_call_time(self, tmp_path, monkeypatch):
        monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path / "a"))
        first = resolve_src_path("x.vtu")
        monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path / "b"))
        assert first != resolve_src_path("x.vtu")
        assert resolve_src_path("x.vtu").parent.name == "b"

    def test_absolute_path_is_kept(self, tmp_path):
        assert resolve_src_path(str(tmp_path / "abs.vtu"), Project(tmp_path / "elsewhere")) == (tmp_path / "abs.vtu").resolve()

    def test_shortcut(self, tmp_path):
        (tmp_path / "_shortcuts.yml").write_text(f"shortcuts:\n  hpc:\n    path: {tmp_path / 'mnt'}\n")
        assert resolve_src_path("@hpc/run/case.foam", Project(tmp_path)) == (tmp_path / "mnt" / "run" / "case.foam").resolve()

    def test_shortcut_file_edits_are_picked_up(self, tmp_path):
        config = tmp_path / "_shortcuts.yml"
        config.write_text("shortcuts:\n  hpc: one\n")
        assert resolve_src_path("@hpc", Project(tmp_path)).name == "one"
        config.write_text("shortcuts:\n  hpc: two\n")
        stat = config.stat()
        os.utime(config, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
        assert resolve_src_path("@hpc", Project(tmp_path)).name == "two"

    def test_unknown_shortcut_is_an_error_listing_the_known_ones(self, tmp_path):
        (tmp_path / "_shortcuts.yml").write_text("shortcuts:\n  hpc: one\n")
        with pytest.raises(ValueError, match=r"@nope.*hpc"):
            resolve_src_path("@nope/case.foam", Project(tmp_path))


class TestFingerprint:
    def test_stable_and_order_independent(self):
        assert fingerprint({"a": 1, "b": Path("x")}) == fingerprint({"b": Path("x"), "a": 1})

    def test_changes_with_any_input(self):
        assert fingerprint({"field": "Vm", "time": "last"}) != fingerprint({"field": "Vm", "time": "3"})

    def test_code_fingerprint_is_a_digest_of_the_generator_sources(self):
        assert code_fingerprint() == code_fingerprint()
        assert len(code_fingerprint()) == 64


class TestOutputsFresh:
    def _built(self, tmp_path, digest="abc"):
        dep = tmp_path / "case.vtu"
        dep.write_text("data")
        os.utime(dep, (1_000, 1_000))
        outputs = [tmp_path / "fig.html", tmp_path / "fig.png"]
        for output in outputs:
            output.write_text("x")
            os.utime(output, (2_000, 2_000))
        meta = tmp_path / "fig.meta.json"
        write_meta(meta, digest, {"step": 3})
        return outputs, meta, dep

    def test_fresh_when_inputs_match_and_outputs_are_newer(self, tmp_path):
        outputs, meta, dep = self._built(tmp_path)
        assert outputs_fresh(outputs, meta, "abc", [dep]) is True

    def test_stale_when_inputs_changed(self, tmp_path):
        outputs, meta, dep = self._built(tmp_path)
        assert outputs_fresh(outputs, meta, "different", [dep]) is False

    def test_stale_when_any_output_is_missing(self, tmp_path):
        outputs, meta, dep = self._built(tmp_path)
        outputs[1].unlink()
        assert outputs_fresh(outputs, meta, "abc", [dep]) is False

    def test_stale_when_a_dependency_is_newer_than_the_oldest_output(self, tmp_path):
        outputs, meta, dep = self._built(tmp_path)
        os.utime(outputs[0], (5_000, 5_000))
        os.utime(dep, (3_000, 3_000))
        assert outputs_fresh(outputs, meta, "abc", [dep]) is False

    def test_stale_when_never_built(self, tmp_path):
        assert outputs_fresh([tmp_path / "fig.html"], tmp_path / "fig.meta.json", "abc", []) is False

    def test_missing_dependency_is_not_a_reason_to_rebuild(self, tmp_path):
        outputs, meta, dep = self._built(tmp_path)
        assert outputs_fresh(outputs, meta, "abc", [dep, tmp_path / "camera_fig.json"]) is True

    def test_garbage_meta_file_means_stale(self, tmp_path):
        outputs, meta, dep = self._built(tmp_path)
        meta.write_text("[1, 2")
        assert outputs_fresh(outputs, meta, "abc", [dep]) is False
