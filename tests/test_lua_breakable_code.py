"""breakable-code.lua lets long inline code wrap in PDF output. Run it through pandoc."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

FILTER = Path(__file__).resolve().parents[1] / "_extensions" / "4dpaper" / "breakable-code.lua"


def render(markdown: str, to: str) -> str:
    quarto = shutil.which("quarto")
    assert quarto, "quarto is required to run the Lua filter tests (it bundles pandoc)"
    result = subprocess.run(
        [quarto, "pandoc", "--from", "markdown", "--to", to, "--wrap", "none", "--lua-filter", str(FILTER)],
        input=markdown, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_inline_code_can_break_at_path_separators_and_case_changes_in_latex():
    tex = render("See `state/figures/myFigure_v2.html`.", "latex")
    assert tex == (
        r"See \texttt{state/\allowbreak{}figures/\allowbreak{}my\allowbreak{}Figure\_\allowbreak{}"
        r"v2.\allowbreak{}html}."
    )


def test_latex_special_characters_in_inline_code_are_escaped():
    tex = render(r"`a_b & 50% {x} $y #z ~ ^ \n`", "latex")
    assert tex == (
        r"\texttt{a\_\allowbreak{}b \& 50\% \{x\} \$y \#z \textasciitilde{} "
        r"\textasciicircum{} \textbackslash{}n}"
    )


def test_html_output_is_left_alone():
    assert render("See `state/figures/x.html`.", "html") == "<p>See <code>state/figures/x.html</code>.</p>"
