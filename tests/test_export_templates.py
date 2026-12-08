"""Tests for the HTML export template engine."""
from __future__ import annotations

import base64
import re
from pathlib import Path

import pytest

from fourdpapers.publish import templates as mod


REMOTE_RE = re.compile(r"https?://", re.IGNORECASE)
FONTS_DIR = Path(__file__).parent.parent / "dashboard" / "static" / "vendor" / "fonts"
PRESETS = ["academic", "modern", "compact", "preprint"]


@pytest.mark.parametrize("name", ["academic", "modern", "compact", "preprint"])
def test_template_contains_no_remote_urls(name):
    """Offline export must not reach the network.

    The publish validators reject remote subresources during offline
    export, so any remote reference here breaks that path outright.
    Matches bare `@import "https://..."` as well as url()-wrapped forms.
    """
    css = mod.TEMPLATES[name]
    found = REMOTE_RE.findall(css)
    assert not found, f"template {name!r} references remote resources: {css[:400]}"


def test_remote_url_guard_detects_bare_css_import():
    """Guard the guard: a bare @import must be caught, not just url(...)."""
    assert REMOTE_RE.findall('@import "https://fonts.googleapis.com/css2?family=X";')
    assert REMOTE_RE.findall("@import url('https://fonts.googleapis.com/css2?family=X');")
    assert not REMOTE_RE.findall("src: url('CrimsonPro-400.woff2') format('woff2');")


def test_apply_template_injects_preset_before_head_close():
    html = "<html><head><title>t</title></head><body><p>x</p></body></html>"
    out = mod.apply_template(html, template="academic")
    assert 'id="fourd-template-preset"' in out
    assert out.index('id="fourd-template-preset"') < out.index("</head>")


def test_unknown_template_name_is_rejected():
    """Silent fallback hides a typo in a published document's styling."""
    with pytest.raises(ValueError, match="unknown template"):
        mod.apply_template("<html><head></head><body></body></html>",
                           template="no-such-template")


def test_custom_css_cannot_close_its_style_block():
    """The threat is closing <style> early, not the presence of text.

    Escaped markup left inside the element is inert CSS. What must never
    happen is the element terminating, which would make everything after
    it live markup in a document shared with reviewers.
    """
    out = mod.apply_template(
        "<html><head></head><body></body></html>",
        template="modern",
        custom_css="body{color:red}</style><script>alert(1)</script>",
    )
    custom_start = out.index('id="fourd-template-custom"')
    # The first `</style>` after the custom block opens must be the one
    # the template itself emits, not one smuggled in by the author.
    injected = out[custom_start:]
    assert "<\\/style" in injected, "the author's closing tag was not escaped"
    # And the document must not contain an unescaped author-supplied close
    # that precedes the template's own.
    assert injected.count("</style>") == 1, (
        "custom CSS closed the style block early"
    )


def test_apply_template_includes_custom_css_when_given():
    html = "<html><head></head><body></body></html>"
    out = mod.apply_template(html, template="modern", custom_css="body{color:red}")
    assert 'id="fourd-template-custom"' in out
    assert "body{color:red}" in out


def test_apply_template_omits_custom_block_when_css_blank():
    html = "<html><head></head><body></body></html>"
    out = mod.apply_template(html, template="modern", custom_css="   ")
    assert 'id="fourd-template-custom"' not in out


def test_inject_figure_index_lists_each_figcaption():
    html = (
        '<html><body><main id="quarto-document-content">'
        "<figure><figcaption>First figure</figcaption></figure>"
        "<figure><figcaption>Second figure</figcaption></figure>"
        "</main></body></html>"
    )
    out = mod.inject_figure_index(html)
    assert "First figure" in out
    assert "Second figure" in out
    assert out.count("<table") >= 1


def test_inject_figure_index_is_noop_without_figures():
    html = '<html><body><main id="quarto-document-content"><p>no figures</p></main></body></html>'
    out = mod.inject_figure_index(html)
    assert "<table" not in out


def test_strip_html_tags_decodes_entities():
    assert mod._strip_html_tags("<em>a</em> &amp; <b>b</b>") == "a & b"


def test_figure_index_escapes_caption_markup():
    """An entity-encoded tag in a caption must not become live markup."""
    html_doc = (
        '<html><body><main id="quarto-document-content">'
        "<figure><figcaption>Flow in &lt;script&gt;alert(1)&lt;/script&gt; region"
        "</figcaption></figure></main></body></html>"
    )
    out = mod.inject_figure_index(html_doc)
    assert "<script>alert(1)</script>" not in out
    assert "&lt;script&gt;" in out


@pytest.mark.parametrize("name", PRESETS)
def test_every_family_a_preset_names_first_is_embedded(name):
    """A preset that names a web font must ship it, or it renders in a fallback."""
    css = mod.TEMPLATES[name]
    leading_families = set(re.findall(r"font-family:\s*'([^']+)'", css))
    embedded_families = {family for family, _, _, _ in mod.TEMPLATE_FONTS[name]}
    assert leading_families and leading_families == embedded_families


@pytest.mark.parametrize("name", PRESETS)
def test_embedded_fonts_are_the_vendored_files(name):
    html = "<html><head><title>t</title></head><body></body></html>"
    out = mod.apply_template(html, template=name, fonts_dir=FONTS_DIR)
    faces = re.findall(
        r"@font-face \{\s*font-family: '([^']+)';\s*font-style: (\w+);\s*font-weight: (\d+);"
        r"\s*font-display: swap;\s*src: url\(data:font/woff2;base64,([A-Za-z0-9+/=]+)\) format\('woff2'\);",
        out,
    )
    assert len(faces) == len(mod.TEMPLATE_FONTS[name])
    for (family, weight, style, file_name), face in zip(mod.TEMPLATE_FONTS[name], faces):
        assert face[:3] == (family, style, str(weight))
        data = base64.b64decode(face[3])
        assert data == (FONTS_DIR / file_name).read_bytes()
        assert data[:4] == b"wOF2"
    assert out.index('id="fourd-template-fonts"') < out.index('id="fourd-template-preset"') < out.index("</head>")
    assert not REMOTE_RE.findall(out)


def test_without_a_fonts_directory_no_font_block_is_emitted():
    out = mod.apply_template("<html><head></head><body></body></html>", template="academic")
    assert "fourd-template-fonts" not in out and "@font-face" not in out


def test_custom_preset_embeds_no_fonts():
    out = mod.apply_template(
        "<html><head></head><body></body></html>", template="custom", fonts_dir=FONTS_DIR
    )
    assert "@font-face" not in out


def test_a_missing_font_file_is_an_error_not_a_silent_fallback(tmp_path):
    with pytest.raises(FileNotFoundError):
        mod.apply_template("<html><head></head><body></body></html>", template="modern", fonts_dir=tmp_path)
