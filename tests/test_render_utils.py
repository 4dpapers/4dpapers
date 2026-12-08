"""Source path resolution and the freshness check behind the figure cache."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from fourdpapers.figures.utils import (
    source_signature,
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
        outputs = [tmp_path / "fig.html", tmp_path / "fig.png"]
        for output in outputs:
            output.write_text("x")
        meta = tmp_path / "fig.meta.json"
        write_meta(meta, digest, {"step": 3})
        return outputs, meta

    def test_fresh_when_inputs_match_and_outputs_exist(self, tmp_path):
        outputs, meta = self._built(tmp_path)
        assert outputs_fresh(outputs, meta, "abc") is True

    def test_stale_when_inputs_changed(self, tmp_path):
        outputs, meta = self._built(tmp_path)
        assert outputs_fresh(outputs, meta, "different") is False

    def test_stale_when_any_output_is_missing(self, tmp_path):
        outputs, meta = self._built(tmp_path)
        outputs[1].unlink()
        assert outputs_fresh(outputs, meta, "abc") is False

    def test_stale_when_never_built(self, tmp_path):
        assert outputs_fresh([tmp_path / "fig.html"], tmp_path / "fig.meta.json", "abc") is False

    def test_garbage_meta_file_means_stale(self, tmp_path):
        outputs, meta = self._built(tmp_path)
        meta.write_text("[1, 2")
        assert outputs_fresh(outputs, meta, "abc") is False


class TestSourceSignature:
    """What a figure's fingerprint knows about the files behind its source."""

    def test_plain_file_is_its_own_size_and_time(self, tmp_path):
        source = tmp_path / "a.vtu"
        source.write_text("data")
        before = source_signature(source)
        assert [entry[0] for entry in before] == ["a.vtu"]
        os.utime(source, (1_000, 1_000))
        assert source_signature(source) != before

    def test_series_and_pvd_include_their_members(self, tmp_path):
        for name in ("s_0.vtp", "s_1.vtp", "unrelated.vtp"):
            (tmp_path / name).write_text("x")
        series = tmp_path / "s.vtp.series"
        series.write_text('{"files": [{"name": "s_0.vtp", "time": 0}, {"name": "s_1.vtp", "time": 1}]}')
        pvd = tmp_path / "s.pvd"
        pvd.write_text('<VTKFile><Collection><DataSet timestep="0" file="s_1.vtp"/></Collection></VTKFile>')
        assert [e[0] for e in source_signature(series)] == ["s.vtp.series", "s_0.vtp", "s_1.vtp"]
        assert [e[0] for e in source_signature(pvd)] == ["s.pvd", "s_1.vtp"]
        before = source_signature(series)
        (tmp_path / "s_1.vtp").write_text("changed")
        assert source_signature(series) != before

    def test_case_marker_covers_the_whole_case(self, tmp_path):
        (tmp_path / "0").mkdir()
        (tmp_path / "0" / "T").write_text("t")
        foam = tmp_path / "case.foam"
        foam.write_text("")
        before = source_signature(foam)
        (tmp_path / "0.5").mkdir()
        (tmp_path / "0.5" / "T").write_text("t")
        assert source_signature(foam) != before

    def test_xdmf_includes_the_heavy_data_it_names(self, tmp_path):
        (tmp_path / "mesh.h5").write_text("x")
        xdmf = tmp_path / "mesh.xdmf"
        xdmf.write_text('<Xdmf><DataItem Format="HDF">mesh.h5:/points</DataItem></Xdmf>')
        assert [e[0] for e in source_signature(xdmf)] == ["mesh.xdmf", "mesh.h5"]

    def test_unreadable_index_and_missing_member_do_not_raise(self, tmp_path):
        series = tmp_path / "bad.series"
        series.write_text("{not json")
        assert [e[0] for e in source_signature(series)] == ["bad.series"]
        series.write_text('{"files": [{"name": "gone.vtp", "time": 0}]}')
        assert source_signature(series)[1] == ["gone.vtp", None, None]

