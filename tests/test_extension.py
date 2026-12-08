"""The pre-render hook as a program: what it reads, skips, records and refuses."""
from __future__ import annotations

import json
import shutil
import subprocess

from tests.fixtures.figures import shortcode
from tests.fixtures.niederer import REPO_ROOT

GRAPH_JSON = REPO_ROOT / "examples" / "niederer" / "data" / "plots" / "niederer_signal.json"


def _graph(fig_id: str, src=GRAPH_JSON) -> str:
    return shortcode("4d-graph", id=fig_id, src=str(src))


class TestDocuments:
    def test_project_without_documents_is_a_no_op(self, paper):
        run = paper.run()
        assert run.code == 0
        assert not paper.figures.exists()

    def test_document_without_figures_creates_nothing(self, paper):
        paper.write("main.qmd", "# Prose only\n")
        run = paper.run()
        assert run.code == 0
        assert not paper.figures.exists()

    def test_includes_are_followed_relative_to_the_including_file_and_to_the_root(self, paper):
        paper.write("main.qmd", "{{< include sections/a.qmd >}}\n")
        paper.write("sections/a.qmd", _graph("in-a") + "{{< include nested/b.qmd >}}\n{{< include /shared/c.qmd >}}\n")
        paper.write("sections/nested/b.qmd", _graph("in-b"))
        paper.write("shared/c.qmd", _graph("in-c") + "{{< include /main.qmd >}}\n")

        assert paper.run().code == 0
        assert {"in-a.png", "in-b.png", "in-c.png"} <= paper.produced()

    def test_partials_are_read_only_when_included(self, paper):
        paper.write("main.qmd", "# Paper\n")
        paper.write("_draft.qmd", _graph("in-draft"))
        paper.write("notes/loose.qmd", _graph("in-notes"))

        assert paper.run().code == 0
        assert paper.produced() == set()

    def test_a_single_document_can_be_named_by_hand(self, paper, monkeypatch):
        paper.write("main.qmd", _graph("in-main"))
        paper.write("other.qmd", _graph("in-other"))
        monkeypatch.setenv("QUARTO_DOCUMENT_PATH", "other.qmd")

        assert paper.run().code == 0
        assert "in-other.png" in paper.produced() and "in-main.png" not in paper.produced()

    def test_no_execute_skips_generation(self, paper, monkeypatch):
        paper.write("main.qmd", _graph("graph"))
        monkeypatch.setenv("QUARTO_NO_EXECUTE", "1")

        assert paper.run().code == 0
        assert paper.produced() == set()

    def test_warnings_name_the_included_file(self, paper):
        paper.write("main.qmd", "{{< include sections/results.qmd >}}\n")
        paper.write("sections/results.qmd", "text\n" + shortcode("4d-pvsm", id="state", src="scene.pvsm"))

        run = paper.run()

        assert run.code == 0
        assert any("sections/results.qmd:2: 4d-pvsm" in line for line in run.lines("WARNING")), run.log


class TestFigureIds:
    def test_the_same_figure_in_two_places_is_built_once_without_complaint(self, paper):
        paper.write("main.qmd", _graph("shared") + "\ntext\n\n" + _graph("shared"))

        run = paper.run()

        assert run.code == 0
        assert run.lines("WARNING") == []
        assert len(run.lines("shared: generating")) == 1

    def test_one_id_for_two_different_figures_is_reported_with_both_places(self, paper, tmp_path):
        other = tmp_path / "other.json"
        shutil.copy(GRAPH_JSON, other)
        paper.write("main.qmd", _graph("clash") + "\n" + _graph("clash", other))

        run = paper.run()

        assert run.code == 0
        warnings = run.lines("WARNING")
        assert len(warnings) == 1
        assert "main.qmd:3" in warnings[0] and "main.qmd:1" in warnings[0] and "'clash'" in warnings[0]

    def test_a_graph_panel_cell_and_a_standalone_graph_share_one_build(self, paper):
        paper.write("main.qmd", _graph("cell")
                    + shortcode("4d-graph-panel", id="gp", src1=str(GRAPH_JSON), id1="cell"))

        run = paper.run()

        assert run.code == 0
        assert len(run.lines("cell: generating")) == 1


class TestRecord:
    def test_each_figure_records_what_it_shows(self, paper):
        paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", time="last", stride=3))

        assert paper.run().code == 0

        meta = json.loads((paper.figures / "fig.meta.json").read_text())
        shows = meta["shows"]
        assert (shows["field"], shows["step"], shows["steps"]) == ("Vm", 7, [0, 3, 6, 7])
        assert shows["time"] == "0.04"
        assert shows["ranges"]["Vm"][1] > 1.4
        assert len(meta["fingerprint"]) == 64

    def test_all_output_goes_to_stderr(self, paper):
        paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm"))
        run = paper.run()
        assert run.code == 0
        assert run.stdout == ""
        assert "fig: generating" in run.log

    def test_editing_prose_rebuilds_nothing_but_editing_a_shortcode_rebuilds_that_figure(self, paper, screenshots):
        text = shortcode("4d-image", id="one", field="Vm") + "\nSome prose.\n\n" + shortcode("4d-image", id="two", field="Vm")
        paper.write("main.qmd", text)
        assert paper.run().code == 0

        screenshots.reset()
        paper.write("main.qmd", text.replace("Some prose.", "Some better prose.\n\nAnd more."))
        assert paper.run().code == 0
        assert screenshots.renders == 0

        paper.write("main.qmd", text.replace('id="two" field="Vm"', 'id="two" field="activationTime"'))
        assert paper.run().code == 0
        assert [shot.file.rsplit("/", 1)[-1] for shot in screenshots.shots] == ["two.png"]

    def test_a_deleted_output_is_rebuilt(self, paper, screenshots):
        paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm"))
        assert paper.run().code == 0
        (paper.figures / "fig.png").unlink()

        screenshots.reset()
        assert paper.run().code == 0
        assert (paper.figures / "fig.png").exists()


class TestFailures:
    def test_every_broken_figure_is_listed_and_the_exit_code_is_one(self, paper):
        paper.write("main.qmd",
                    shortcode("4d-image", id="missing-data", src="data/nope.vtu")
                    + _graph("not-plotly", REPO_ROOT / "pyproject.toml")
                    + shortcode("4d-panel", id="panel", layout="two-by-one", src1=str(GRAPH_JSON), id1="cell")
                    + shortcode("4d-image", id="bad-shortcut", src="@nowhere/case.foam")
                    + _graph("fine"))

        run = paper.run()

        assert run.code == 1
        summary = run.log[run.log.index("4 of 5 figure(s) failed"):]
        for fig_id, reason in [
            ("missing-data", "source not found"), ("not-plotly", "JSONDecodeError"),
            ("panel", "layout must be 'COLSxROWS'"), ("bad-shortcut", "Shortcut '@nowhere' not found"),
        ]:
            assert any(f"figure '{fig_id}'" in line and reason in line for line in summary.splitlines()), summary
        assert "fine.png" in paper.produced()

    def test_a_failed_figure_is_retried_on_the_next_run(self, paper, monkeypatch):
        import pyvista as pv

        paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm"))
        with monkeypatch.context() as patch:
            patch.setattr(pv.Plotter, "screenshot", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
            assert paper.run().code == 1

        run = paper.run()
        assert run.code == 0
        assert (paper.figures / "fig.png").exists()


# ── Lua filter helpers (executed, not read) ──────────────────────────────────


def _run_lua_grid(count, layout):
    lua_bin = shutil.which("lua") or shutil.which("lua5.4")
    if lua_bin:
        cmd = [lua_bin]
    elif shutil.which("quarto"):
        cmd = ["quarto", "pandoc", "lua"]
    else:
        raise RuntimeError("no Lua interpreter available")

    script = f'''
        pandoc = pandoc or {{}}
        dofile("_extensions/4dpaper/shortcodes.lua")
        local c = _FOURD_GRID_TEST.columns({count}, "{layout}", nil)
        local r = _FOURD_GRID_TEST.rows({count}, c, "{layout}")
        print(c .. "," .. r)
    '''
    out = subprocess.run(cmd + ["-e", script], capture_output=True, text=True, cwd=str(REPO_ROOT))
    if out.returncode != 0:
        raise RuntimeError(f"lua failed: {out.stderr[:400]}")
    cols_out, rows_out = out.stdout.strip().splitlines()[-1].split(",")
    return int(cols_out), int(rows_out)


def test_grid_layout_never_clips_subfigures():
    """An explicit layout must never hide items the author supplied.

    graph-panel fixes container height at rows*450px with overflow:hidden,
    so a row count smaller than the item count silently deletes figures
    from the rendered paper.
    """
    cols, rows = _run_lua_grid(6, "2x2")
    assert cols * rows >= 6, f"layout 2x2 with 6 items shows only {cols*rows}"


def test_grid_layout_respects_explicit_layout_when_large_enough():
    assert _run_lua_grid(2, "2x2") == (2, 2)
