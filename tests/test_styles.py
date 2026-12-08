"""Figure style templates: loading `_4dpaper_styles.yml` and resolving a figure's style."""
from __future__ import annotations

import pytest

from fourdpapers.figures.state import load_styles, resolve_style
from tests.fixtures.figures import shortcode

CONFIG = {
    "defaults": {"background": "white", "axis_color": "black", "cmap": "coolwarm"},
    "styles": {
        "vm-dark": {
            "background": "#1a1a2e",
            "axis_color": "white",
            "fields": {"Vm": "viridis", "activationTime": "plasma"},
        },
        "no-fields": {"background": "#222", "axis_color": "gray", "cmap": "jet"},
    },
}


class TestLoadStyles:
    def test_missing_file_means_no_styles(self, tmp_path):
        assert load_styles(tmp_path / "nonexistent.yml") == {}

    @pytest.mark.parametrize("content", [": bad: yaml: [[[", "- just\n- a list\n", ""])
    def test_unusable_file_means_no_styles(self, tmp_path, content, capsys):
        path = tmp_path / "styles.yml"
        path.write_text(content)
        assert load_styles(path) == {}
        assert str(path) in capsys.readouterr().err

    def test_valid_file(self, tmp_path):
        path = tmp_path / "styles.yml"
        path.write_text('styles:\n  vm-dark:\n    background: "#1a1a2e"\n    fields:\n      Vm: viridis\n')
        assert load_styles(path) == {"styles": {"vm-dark": {"background": "#1a1a2e", "fields": {"Vm": "viridis"}}}}


class TestResolveStyle:
    @pytest.mark.parametrize("style, field, expected", [
        ("vm-dark", "Vm", {"background": "#1a1a2e", "axis_color": "white", "cmap": "viridis"}),
        ("vm-dark", "Jsi", {"background": "#1a1a2e", "axis_color": "white", "cmap": "coolwarm"}),
        ("no-fields", "Vm", {"background": "#222", "axis_color": "gray", "cmap": "jet"}),
        ("", "Vm", {"background": "white", "axis_color": "black", "cmap": "coolwarm"}),
    ])
    def test_named_style_overrides_defaults_and_field_overrides_style(self, style, field, expected):
        assert resolve_style(CONFIG, style, field) == expected

    def test_unknown_style_uses_defaults_and_warns(self, capsys):
        assert resolve_style(CONFIG, "nonexistent", "Vm")["background"] == "white"
        assert "nonexistent" in capsys.readouterr().err

    @pytest.mark.parametrize("config", [{}, None, {"defaults": None, "styles": None}])
    def test_no_config_gives_the_built_in_style(self, config):
        assert resolve_style(config, "", "Vm") == {"background": "white", "axis_color": "black", "cmap": "coolwarm"}

    def test_transparent_background_becomes_white(self):
        assert resolve_style({"defaults": {"background": "transparent"}}, "", "Vm")["background"] == "white"


class TestStylesReachTheRenderer:
    STYLES = (
        "defaults:\n  background: white\n"
        "styles:\n  dark:\n    background: black\n    fields:\n      Vm: viridis\n"
    )

    def test_named_style_sets_background_and_field_colour_map(self, paper, screenshots):
        paper.write("_4dpaper_styles.yml", self.STYLES)
        paper.write("main.qmd", shortcode("4d-image", id="fig", field="Vm", style="dark"))

        assert paper.run().code == 0

        shot = screenshots.for_file("fig.png")
        assert shot.background == pytest.approx((0.0, 0.0, 0.0))
        assert shot.mesh["cmap"] == "viridis"

    def test_editing_the_style_file_rebuilds_the_figures_it_changes(self, paper, screenshots):
        paper.write("_4dpaper_styles.yml", self.STYLES)
        paper.write("main.qmd", shortcode("4d-image", id="styled", field="Vm", style="dark")
                    + shortcode("4d-image", id="plain", field="Vm"))
        assert paper.run().code == 0

        screenshots.reset()
        paper.write("_4dpaper_styles.yml", self.STYLES.replace("background: black", "background: navy"))
        assert paper.run().code == 0

        assert [shot.file.rsplit("/", 1)[-1] for shot in screenshots.shots] == ["styled.png"]
        assert screenshots.shots[0].background == pytest.approx((0.0, 0.0, 128 / 255))
