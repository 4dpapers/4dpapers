"""The dashboard's static assets are complete, local, and correctly versioned.

The dashboard has no build step, so two things a bundler would do are done by
this file instead, when run as a script:

    python tests/test_frontend_assets.py stamp
        Rewrite the ?v=<hash> on every /assets/ URL in the HTML pages. The
        server caches a versioned asset for ten years, so the version has to
        change whenever the file does. Run it after editing any JS or CSS.

    python tests/test_frontend_assets.py subset-phosphor <full-phosphor.css>
        Regenerate vendor/phosphor/phosphor.css from the upstream stylesheet,
        keeping only the icons the pages use. Needed when a new icon is used.

The tests fail when either has been forgotten.
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "dashboard" / "static"
PHOSPHOR_CSS = STATIC / "vendor" / "phosphor" / "phosphor.css"
# The Quick Export page also loads the paper-side relay, which its routes serve from the extension.
QUICK_ASSETS = "/quick-assets/"
EXTENSION_ASSETS = REPO / "_extensions" / "4dpaper" / "assets"

# Every page the server can send that loads dashboard assets.
PAGES = [
    STATIC / "index.html",
    REPO / "development" / "quick-export" / "quick.html",
]
# Where icon class names are written.
ICON_SOURCES = [*PAGES, *sorted((STATIC / "js").glob("*.js"))]

ASSET_URL = re.compile(r'(?P<attr>\b(?:src|href)=")(?P<url>[^"]*)"')
ICON_USE = re.compile(r"\bph-(duotone|fill|bold) ph-([a-z0-9-]+)")
ICON_SELECTOR = re.compile(r"^\.ph-(duotone|fill|bold)\.ph-([a-z0-9-]+):(?:before|after)$")
BARE_ICON_USE = re.compile(r"""["'`\s]ph ph-[a-z]""")


def asset_version(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def referenced_urls(page: Path) -> list[str]:
    """src/href values of the page's <script> and <link> tags. Inline `data:`
    URLs (the tab icon) are not files and are left out."""
    urls = []
    for tag in re.findall(r"<(?:script|link)\b[^>]*>", page.read_text(encoding="utf-8")):
        urls += [match["url"] for match in ASSET_URL.finditer(tag) if not match["url"].startswith("data:")]
    return urls


def asset_file(url: str) -> Path:
    path = url.split("?", 1)[0]
    if path.startswith(QUICK_ASSETS):
        return EXTENSION_ASSETS / path[len(QUICK_ASSETS):]
    assert path.startswith("/assets/"), url
    return STATIC / path[len("/assets/"):]


def stamped(page_text: str) -> str:
    """The page with a current ?v= on every /assets/ URL."""
    def restamp(match: re.Match) -> str:
        url = match["url"]
        if not url.startswith("/assets/"):
            return match[0]
        path = url.split("?", 1)[0]
        return f'{match["attr"]}{path}?v={asset_version(asset_file(url))}"'

    return re.sub(
        r"<(?:script|link)\b[^>]*>",
        lambda tag: ASSET_URL.sub(restamp, tag[0]),
        page_text,
    )


def used_icons() -> set[tuple[str, str]]:
    used = set()
    for source in ICON_SOURCES:
        used.update(ICON_USE.findall(source.read_text(encoding="utf-8")))
    return used


def css_blocks(css: str) -> list[tuple[str, str]]:
    """Split a flat stylesheet into (prelude, text) top-level blocks.

    `text` is the whole block including the comment or whitespace before it.
    """
    blocks = []
    position = 0
    for match in re.finditer(r"([^{}]*)\{[^{}]*\}", css):
        prelude = re.sub(r"/\*.*?\*/", "", match[1], flags=re.DOTALL).strip()
        blocks.append((prelude, css[position:match.end()]))
        position = match.end()
    assert css[position:].strip() == "", "unparsed tail in stylesheet"
    return blocks


def defined_icons(css: str) -> set[tuple[str, str]]:
    defined = set()
    for prelude, _ in css_blocks(css):
        match = ICON_SELECTOR.match(prelude)
        if match:
            defined.add((match[1], match[2]))
    return defined


def phosphor_subset(full_css: str, keep: set[tuple[str, str]]) -> str:
    """`full_css` without the rules of icons that are not in `keep`."""
    kept = []
    for prelude, text in css_blocks(full_css):
        match = ICON_SELECTOR.match(prelude)
        if match is None or (match[1], match[2]) in keep:
            kept.append(text)
    return "".join(kept).rstrip() + "\n"


# ── Tests ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_script_and_stylesheet_is_a_vendored_file_that_exists(page):
    urls = referenced_urls(page)
    assert urls, f"{page.name} loads no assets"
    for url in urls:
        assert url.startswith(("/assets/", QUICK_ASSETS)), f"{page.name} loads {url}, which is not served by the app"
        assert asset_file(url).is_file(), f"{page.name} loads {url}, which does not exist"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_asset_versions_match_the_files(page):
    text = page.read_text(encoding="utf-8")
    assert text == stamped(text), (
        f"{page.name} has stale ?v= asset versions; run: python tests/test_frontend_assets.py stamp"
    )


def test_stylesheet_urls_resolve():
    """Fonts and images a vendored stylesheet points at are vendored too."""
    for page in PAGES:
        for url in referenced_urls(page):
            sheet = asset_file(url)
            if sheet.suffix != ".css":
                continue
            for target in re.findall(r"url\(\s*['\"]?([^'\")]+)", sheet.read_text(encoding="utf-8")):
                if target.startswith("data:"):
                    continue
                assert "://" not in target, f"{sheet.name} loads {target} from the network"
                assert (sheet.parent / target.split("?")[0].split("#")[0]).is_file(), (
                    f"{sheet.name} references missing file {target}"
                )


def test_every_icon_in_use_has_a_rule_in_the_vendored_subset():
    missing = used_icons() - defined_icons(PHOSPHOR_CSS.read_text(encoding="utf-8"))
    assert missing == set(), (
        f"icons used but not in vendor/phosphor/phosphor.css: {sorted(missing)}; "
        "see the subset-phosphor command in this file"
    )


def test_the_vendored_subset_carries_no_unused_icons():
    unused = defined_icons(PHOSPHOR_CSS.read_text(encoding="utf-8")) - used_icons()
    assert unused == set()


def test_icons_always_name_a_vendored_weight():
    """`ph ph-x` needs the regular-weight font, which is not vendored: it renders nothing."""
    for source in ICON_SOURCES:
        assert not BARE_ICON_USE.search(source.read_text(encoding="utf-8")), source.name


def test_subsetting_keeps_fonts_and_base_rules_and_drops_other_icons():
    full = (
        "/* header */\n"
        '@font-face {\n  font-family: "Phosphor-Fill";  src: url("./Phosphor-Fill.woff2") format("woff2");\n}\n\n'
        ".ph-fill {\n  line-height: 1;\n}\n\n"
        '.ph-fill.ph-play:before {\n  content: "\\e3d0";\n}\n'
        '.ph-fill.ph-acorn:before {\n  content: "\\eb9a";\n}\n'
        '.ph-duotone.ph-play:before {\n  content: "\\e3d0";\n}\n'
        '.ph-duotone.ph-play:after {\n  content: "\\e3d1";\n}\n'
    )
    subset = phosphor_subset(full, {("fill", "play"), ("duotone", "play")})
    assert "/* header */" in subset
    assert "@font-face" in subset and ".ph-fill {" in subset
    assert defined_icons(subset) == {("fill", "play"), ("duotone", "play")}
    assert subset.count(".ph-duotone.ph-play") == 2
    assert "acorn" not in subset


def test_stamping_replaces_old_versions_and_leaves_other_urls_alone(tmp_path):
    page = (
        '<script src="/assets/js/main.js?v=old"></script>\n'
        '<link href="/assets/css/app.css" rel="stylesheet"/>\n'
        '<a href="https://example.org/x.js">docs</a>\n'
    )
    result = stamped(page)
    assert f'/assets/js/main.js?v={asset_version(STATIC / "js" / "main.js")}"' in result
    assert f'/assets/css/app.css?v={asset_version(STATIC / "css" / "app.css")}"' in result
    assert '<a href="https://example.org/x.js">' in result
    assert "v=old" not in result
    assert stamped(result) == result


def main(argv: list[str]) -> int:
    if argv[1:] == ["stamp"]:
        for page in PAGES:
            text = page.read_text(encoding="utf-8")
            new = stamped(text)
            if new != text:
                page.write_text(new, encoding="utf-8")
                print(f"stamped {page.relative_to(REPO)}")
        return 0
    if len(argv) == 3 and argv[1] == "subset-phosphor":
        full = Path(argv[2]).read_text(encoding="utf-8")
        used = used_icons()
        missing = used - defined_icons(full)
        if missing:
            print(f"not in {argv[2]}: {sorted(missing)}", file=sys.stderr)
            return 1
        PHOSPHOR_CSS.write_text(phosphor_subset(full, used), encoding="utf-8")
        print(f"wrote {PHOSPHOR_CSS.relative_to(REPO)} with {len(used)} icons")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
