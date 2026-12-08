"""The shortcode tokenizer and the typed figure specs built on it.

The tokenizer cases mirror what Quarto 1.8 does with the same text (checked
by rendering a probe shortcode): bare and single-quoted values are accepted,
a repeated key keeps its last value, and `{{{< … >}}}` is an escape.
"""
from __future__ import annotations

import pytest

from fourdpapers.figures.parser import (
    ImageSpec, MultiImageSource, SubFigureSpec, iter_shortcodes, parse_document,
)


def _one(text: str):
    found = list(iter_shortcodes(text))
    assert len(found) == 1, found
    return found[0]


class TestTokenizer:
    def test_yields_name_attributes_and_line(self):
        name, attrs, line = _one('# Title\n\n{{< 4d-image id="fig-a" src="a.vtu" >}}\n')
        assert (name, attrs, line) == ("4d-image", {"id": "fig-a", "src": "a.vtu"}, 3)

    @pytest.mark.parametrize("text, expected", [
        ("{{< 4d-image id=fig-a src=data/a.vtu >}}", {"id": "fig-a", "src": "data/a.vtu"}),
        ("{{< 4d-image id='fig-a' src='a b.vtu' >}}", {"id": "fig-a", "src": "a b.vtu"}),
        ('{{< 4d-image id = "fig-a" >}}', {"id": "fig-a"}),
        ('{{<4d-image id="fig-a">}}', {"id": "fig-a"}),
        ("{{< 4d-image id=fig-a>}}", {"id": "fig-a"}),
        ('{{< 4d-image id="first" id="second" >}}', {"id": "second"}),
        ('{{< 4d-image id="fig" field="" >}}', {"id": "fig", "field": ""}),
    ])
    def test_reads_values_the_way_quarto_does(self, text, expected):
        assert _one(text).attrs == expected

    def test_apostrophe_inside_double_quotes_is_part_of_the_value(self):
        attrs = _one("""{{< 4d-image id="fig" caption="Purkinje's network" >}}""").attrs
        assert attrs["caption"] == "Purkinje's network"

    def test_double_quote_inside_single_quotes_is_part_of_the_value(self):
        assert _one("""{{< 4d-image id="fig" caption='say "hi"' >}}""").attrs["caption"] == 'say "hi"'

    def test_shortcode_may_span_lines(self):
        shortcode = _one('text\n{{< 4d-image\n    id="fig"\n    src="a.vtu"\n>}}\n')
        assert shortcode.attrs == {"id": "fig", "src": "a.vtu"}
        assert shortcode.line == 2

    def test_unnamed_arguments_are_kept_apart(self):
        shortcode = _one("{{< include sections/intro.qmd >}}")
        assert shortcode.name == "include"
        assert shortcode.positional == ("sections/intro.qmd",)
        assert shortcode.attrs == {}

    @pytest.mark.parametrize("text", [
        '{{{< 4d-image id="x" src="a.vtu" >}}}',
        'Inline `{{< 4d-image id="x" src="a.vtu" >}}` code.',
        'Double ``{{< 4d-image id="x" src="a.vtu" >}}`` backticks.',
        '```\n{{< 4d-image id="x" src="a.vtu" >}}\n```\n',
        '````markdown\n```\n{{< 4d-image id="x" src="a.vtu" >}}\n```\n````\n',
        '~~~\n{{< 4d-image id="x" src="a.vtu" >}}\n~~~\n',
        '```{python}\nprint("""{{< 4d-image id="x" src="a.vtu" >}}""")\n```\n',
        '<!-- {{< 4d-image id="x" src="a.vtu" >}} -->',
        '<!--\n{{< 4d-image id="x" src="a.vtu" >}}\n-->',
        '```\nnever closed\n{{< 4d-image id="x" src="a.vtu" >}}\n',
    ])
    def test_code_comments_and_escapes_are_not_figures(self, text):
        assert list(iter_shortcodes(text)) == []

    def test_text_after_a_fence_or_comment_is_read_again(self):
        text = (
            '```\n{{< 4d-image id="example" src="a.vtu" >}}\n```\n\n'
            '<!-- {{< 4d-image id="disabled" src="a.vtu" >}} -->\n'
            '{{< 4d-image id="real" src="b.vtu" >}}\n'
        )
        shortcode = _one(text)
        assert shortcode.attrs["id"] == "real"
        assert shortcode.line == 6

    def test_a_stray_backtick_does_not_hide_later_paragraphs(self):
        text = 'A stray ` backtick here.\n\n{{< 4d-image id="real" src="b.vtu" >}}\n\nAnother ` one.\n'
        assert _one(text).attrs["id"] == "real"

    def test_a_tilde_line_does_not_close_a_backtick_fence(self):
        text = '```\n~~~\n{{< 4d-image id="x" src="a.vtu" >}}\n```\n'
        assert list(iter_shortcodes(text)) == []


class TestSpecs:
    def test_image_defaults(self):
        doc = parse_document('{{< 4d-image id="fig" src="a.vtu" >}}', "paper.qmd")
        assert doc.images == [ImageSpec(id="fig", src="a.vtu", origin="paper.qmd:1")]
        assert doc.images[0].time == "mid"
        assert doc.images[0].decimate == "auto"
        assert doc.images[0].stride == 1
        assert doc.warnings == []

    def test_image_attributes_are_typed(self):
        spec = parse_document(
            '{{< 4d-image id="fig" src="a.vtu" field="Vm" fields="Vm, at ,," time="LAST" '
            'style="dark" decimate="0.5" stride="3" caption="c" height="400px" >}}'
        ).images[0]
        assert spec.fields == ("Vm", "at")
        assert spec.time == "last"
        assert (spec.style, spec.decimate, spec.stride) == ("dark", "0.5", 3)

    def test_panel_subfigures_take_their_own_and_the_panel_settings(self):
        doc = parse_document(
            '{{< 4d-panel id="p" layout="2x1" camera="sync" style="dark" decimate="none" stride="2" '
            'src1="a.vtu" id1="a" field1="Vm" time1="first" fields1="Vm,at" '
            'src2="b.vtu" id2="b" style2="light" decimate2="0.5" stride2="4" >}}'
        )
        panel = doc.panels[0]
        assert doc.warnings == []
        assert (panel.layout, panel.camera_mode, panel.height) == ("2x1", "sync", "800px")
        assert panel.subfigures == (
            SubFigureSpec(id="a", src="a.vtu", field="Vm", fields=("Vm", "at"), time="first",
                          style="dark", decimate="none", stride=2),
            SubFigureSpec(id="b", src="b.vtu", style="light", decimate="0.5", stride=4),
        )

    def test_panel_subfigure_without_an_id_is_skipped_with_a_warning(self):
        doc = parse_document('{{< 4d-panel id="p" src1="a.vtu" id1="a" src2="b.vtu" >}}', "paper.qmd")
        assert [sub.id for sub in doc.panels[0].subfigures] == ["a"]
        assert any("id2" in warning for warning in doc.warnings)

    def test_unknown_camera_mode_falls_back_with_a_warning(self):
        doc = parse_document('{{< 4d-panel id="p" camera="shared" src1="a.vtu" id1="a" >}}')
        assert doc.panels[0].camera_mode == "independent"
        assert any('camera="shared"' in warning for warning in doc.warnings)

    def test_timeseries(self):
        spec = parse_document(
            '{{< 4d-timeseries id="ts" src="a.vtu" field="Vm" times="first,5,last" decimate="none" >}}'
        ).timeseries[0]
        assert (spec.steps, spec.times, spec.height, spec.decimate) == (4, "first,5,last", "400px", "none")

    def test_video(self):
        spec = parse_document('{{< 4d-video id="vid" src="a.vtu" field="Vm" fps="24" stride="2" >}}').videos[0]
        assert (spec.fps, spec.stride, spec.time) == (24, 2, "mid")

    def test_graph_panel_cells_are_graphs(self):
        doc = parse_document(
            '{{< 4d-graph-panel id="gp" layout="2x1" src1="p1.json" id1="g1" cap1="one" src2="p2.json" id2="g2" >}}'
        )
        assert doc.warnings == []
        assert [(g.id, g.src) for g in doc.graph_panels[0].subfigures] == [("g1", "p1.json"), ("g2", "p2.json")]

    def test_multi_image_sources(self):
        spec = parse_document(
            '{{< 4d-multi-image id="mi" time="last" stride="2" src1="a.vtu" field1="Vm" fields1="Vm,at" '
            'src2="b.vtp" field2="t" cmap2="plasma" line_width2="3.5" opacity2="0.4" colorbar2="true" '
            'src3="c.vtp" >}}'
        ).multi_images[0]
        assert (spec.time, spec.stride) == ("last", 2)
        assert spec.sources == (
            MultiImageSource(src="a.vtu", field="Vm", fields=("Vm", "at")),
            MultiImageSource(src="b.vtp", field="t", cmap="plasma", line_width=3.5, opacity=0.4, colorbar=True),
            MultiImageSource(src="c.vtp", colorbar=False),
        )

    def test_includes_are_collected(self):
        doc = parse_document("{{< include sections/a.qmd >}}\n\n{{< include /shared/b.qmd >}}\n")
        assert doc.includes == ["sections/a.qmd", "/shared/b.qmd"]

    def test_static_image_grid_is_left_to_the_lua_filter(self):
        doc = parse_document('{{< 4d-subimages id="grid" src1="a.png" src2="b.png" ncols="2" >}}')
        assert doc.figures() == []
        assert doc.warnings == []


class TestWarnings:
    @pytest.mark.parametrize("text, kind, missing", [
        ('{{< 4d-image src="a.vtu" field="Vm" >}}', "4d-image", "id"),
        ('{{< 4d-image id="fig" >}}', "4d-image", "src"),
        ('{{< 4d-video id="vid" >}}', "4d-video", "src"),
        ('{{< 4d-timeseries src="a.vtu" >}}', "4d-timeseries", "id"),
        ('{{< 4d-graph id="g" >}}', "4d-graph", "src"),
        ('{{< 4d-panel src1="a.vtu" id1="a" >}}', "4d-panel", "id"),
        ('{{< 4d-multi-image id="mi" >}}', "4d-multi-image", "src1"),
    ])
    def test_missing_required_attribute_names_file_line_and_attribute(self, text, kind, missing):
        doc = parse_document("intro\n\n" + text, "sections/results.qmd")
        assert doc.figures() == []
        assert len(doc.warnings) == 1
        warning = doc.warnings[0]
        assert warning.startswith(f"sections/results.qmd:3: {kind}: missing required attribute")
        assert missing in warning

    def test_unknown_attribute_is_named_and_the_figure_is_kept(self):
        doc = parse_document('{{< 4d-image id="fig" src="a.vtu" feild="Vm" colour="red" >}}', "paper.qmd")
        assert len(doc.images) == 1
        assert len(doc.warnings) == 1
        assert doc.warnings[0].startswith("paper.qmd:1: 4d-image: unknown attribute(s) colour, feild")

    def test_numbered_attribute_of_an_unknown_family_is_reported(self):
        doc = parse_document('{{< 4d-panel id="p" src1="a.vtu" id1="a" colour1="red" >}}')
        assert any("colour1" in warning for warning in doc.warnings)

    def test_unnamed_argument_is_reported(self):
        doc = parse_document('{{< 4d-image id="fig" src="a.vtu" Vm >}}')
        assert any("unnamed argument" in warning and "Vm" in warning for warning in doc.warnings)

    def test_invalid_figure_id_is_skipped(self):
        doc = parse_document('{{< 4d-image id="../escape" src="a.vtu" >}}', "paper.qmd")
        assert doc.images == []
        assert "not a valid figure id" in doc.warnings[0]

    @pytest.mark.parametrize("attr, default", [('stride="fast"', 1), ('stride="0"', 1)])
    def test_bad_number_falls_back_with_a_warning(self, attr, default):
        doc = parse_document(f'{{{{< 4d-image id="fig" src="a.vtu" {attr} >}}}}')
        assert doc.images[0].stride == default
        assert any("stride" in warning for warning in doc.warnings)

    def test_bad_time_falls_back_with_a_warning(self):
        doc = parse_document('{{< 4d-image id="fig" src="a.vtu" time="end" >}}')
        assert doc.images[0].time == "mid"
        assert any('time="end"' in warning for warning in doc.warnings)

    def test_shortcode_without_a_generator_is_reported(self):
        doc = parse_document('{{< 4d-pvsm id="state" src="scene.pvsm" >}}', "paper.qmd")
        assert doc.figures() == []
        assert doc.warnings == [
            "paper.qmd:1: 4d-pvsm: no figure generator exists for this shortcode — nothing will be rendered for it"
        ]

    def test_misspelled_shortcode_is_reported(self):
        doc = parse_document('{{< 4d-imgae id="fig" src="a.vtu" >}}', "paper.qmd")
        assert doc.warnings[0].startswith("paper.qmd:1: unknown shortcode 4d-imgae")

    def test_other_shortcodes_are_none_of_our_business(self):
        doc = parse_document('{{< video https://example.org/v.mp4 >}} {{< meta title >}}')
        assert doc.figures() == [] and doc.warnings == []
