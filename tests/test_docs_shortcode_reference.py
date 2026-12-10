"""The attribute tables in docs/guide/shortcodes.md come from the parser."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "generate_shortcode_reference.py"
PAGE = REPO_ROOT / "docs" / "guide" / "shortcodes.md"


def test_committed_page_matches_the_parser():
    run = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, cwd=REPO_ROOT)
    assert run.returncode == 0, run.stderr


def test_every_shortcode_has_a_table():
    from fourdpapers.figures.parser import GENERATED_KINDS, LUA_ONLY_KINDS

    page = PAGE.read_text(encoding="utf-8")
    for kind in GENERATED_KINDS:
        assert f"<!-- BEGIN GENERATED {kind} -->" in page, kind
    for kind in LUA_ONLY_KINDS:
        assert f"<!-- BEGIN HAND-WRITTEN {kind} -->" in page, kind


def test_a_stale_page_is_caught(tmp_path, monkeypatch):
    """Adding an attribute to the parser must make the check fail."""
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import generate_shortcode_reference as gen
    finally:
        sys.path.pop(0)
    from fourdpapers.figures import parser

    monkeypatch.setitem(parser._KNOWN, "4d-graph", parser._KNOWN["4d-graph"] | {"zoom"})
    monkeypatch.setitem(gen.MEANING, "zoom", "How far in.")
    stale = gen.fill(PAGE.read_text(encoding="utf-8"))
    assert "`zoom`" in stale
    assert stale != PAGE.read_text(encoding="utf-8")
