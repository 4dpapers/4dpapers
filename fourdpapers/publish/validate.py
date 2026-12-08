"""Checks on render inputs and outputs.

A render that exits 0 can still be unusable: figures left as placeholders,
references to assets only the dashboard serves, a truncated PDF. These checks
turn those into errors that name the problem.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from fourdpapers.project import Project

from .errors import InvalidRequest, OutputRejected

_MIN_VALID_PDF_BYTES = 1000
_PLACEHOLDER_MARKERS = (
    "not yet rendered",
    "not rendered — click Rebuild HTML",
    "run 'Export PDF'",
    "run 'Rebuild HTML'",
)
_REMOTE_SUBRESOURCE_RE = re.compile(
    r"<(?:img|script|link)\b[^>]*\b(?:src|href)=[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
_CSS_URL_RE = re.compile(r"url\(\s*[\"']?([^\"')]+)[\"']?\s*\)", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(
    r"@import\s+(?:url\(\s*)?[\"']?(https?://[^\"')\s;]+)",
    re.IGNORECASE,
)
_REMOTE_MD_ASSET_RE = re.compile(r"!\[[^\]]*\]\(\s*(https?://[^\s)]+)", re.IGNORECASE)
_INCLUDE_DIRECTIVE_RE = re.compile(
    r"\{\{<\s*include\s+(?:\"([^\"]+)\"|'([^']+)'|(\S+?))\s*>\}\}",
    re.IGNORECASE,
)
_FENCED_BLOCK_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
_RAW_PASSTHROUGH_BLOCK_RE = re.compile(r"```\{=[^}\n]*\}\n(.*?)```", re.DOTALL)
_BARE_URL_RE = re.compile(r"https?://[^\s\"'()<>{}\[\]]+", re.IGNORECASE)
_SUBRESOURCE_RE = re.compile(
    r"<(?:img|script|link|iframe|video|audio|source)\b[^>]*?\b(?:src|href)=[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
_SELF_SUFFICIENT_PREFIXES = ("data:", "#", "http://", "https://", "//", "about:", "blob:", "mailto:")
_FIGURE_ASSET_RE = re.compile(r'src="((?:\.\./state/figures|/state/figures)/[^"]+)"')


def _is_remote_url(url: str) -> bool:
    return url.strip().lower().startswith(("http://", "https://", "ftp://", "//"))


def _has_placeholder(text: str) -> bool:
    return any(marker in text for marker in _PLACEHOLDER_MARKERS)


def validate_standalone_html(html_path: Path) -> None:
    """A downloadable HTML must not depend on assets only the dashboard serves."""
    text = html_path.read_text(encoding="utf-8")
    if "../state/figures/" in text or "/state/figures/" in text:
        raise OutputRejected(
            "Standalone HTML export still references app-served figure assets under state/figures."
        )
    if _has_placeholder(text):
        raise OutputRejected(
            "Standalone HTML export contains unresolved figure placeholders. Rebuild the figures first."
        )
    local = [ref for ref in _SUBRESOURCE_RE.findall(text) if not ref.lower().startswith(_SELF_SUFFICIENT_PREFIXES)]
    if local:
        raise OutputRejected(
            "Standalone HTML export still links files that will not travel with it: "
            + ", ".join(dict.fromkeys(local[:5]))
        )


def validate_paperview_html(project: Project, html_path: Path, *, allow_remote: bool = False) -> None:
    """The static paper view must have every figure asset it references."""
    text = html_path.read_text(encoding="utf-8")
    if _has_placeholder(text):
        raise OutputRejected(
            "Paperview HTML contains unresolved figure placeholders. Static figure generation failed."
        )

    if not allow_remote:
        remote = [
            url
            for url in _REMOTE_SUBRESOURCE_RE.findall(text) + _CSS_URL_RE.findall(text)
            if _is_remote_url(url)
        ]
        if remote:
            raise OutputRejected(
                "Paperview HTML references remote assets, which are disabled for "
                f"offline export: {', '.join(remote[:3])}"
            )

    missing: list[str] = []
    for reference in _FIGURE_ASSET_RE.findall(text):
        reference_path = unquote(urlsplit(reference).path)
        if reference_path.startswith("/state/figures/"):
            asset = project.root / reference_path.lstrip("/")
        else:
            asset = html_path.parent / reference_path
        if not asset.resolve().exists():
            missing.append(reference)
    if missing:
        raise OutputRejected(
            f"Paperview HTML references missing figure assets: {', '.join(missing[:3])}"
        )


def validate_pdf(pdf_path: Path) -> None:
    if not pdf_path.exists():
        raise OutputRejected(f"PDF output not found: {pdf_path.name}")
    data = pdf_path.read_bytes()
    if not data.startswith(b"%PDF-"):
        raise OutputRejected(f"PDF output is not a PDF: {pdf_path.name}")
    if b"%%EOF" not in data[-2048:] or len(data) < _MIN_VALID_PDF_BYTES:
        raise OutputRejected(f"PDF output appears truncated or empty: {pdf_path.name}")


def _strip_fenced_code_blocks(text: str) -> str:
    """Drop fenced code blocks but keep raw passthrough blocks (```{=latex}):
    Quarto copies those verbatim into the output, so a remote reference inside
    one still reaches the render."""

    def replace(match: re.Match[str]) -> str:
        info = match.group(1).strip()
        return match.group(0) if info.startswith("{=") and info.endswith("}") else ""

    return _FENCED_BLOCK_RE.sub(replace, text)


def find_remote_source(qmd_path: Path, _visited: set[Path] | None = None) -> str | None:
    """The first remote URL referenced by ``qmd_path`` or anything it includes.

    Papers are thin wrappers around ``{{< include >}}`` files, so the scan
    follows includes (relative to the including file, cycle-safe). A missing
    included file is skipped: Quarto reports that better than this can.
    """
    visited = _visited if _visited is not None else set()
    resolved = qmd_path.resolve()
    if resolved in visited:
        return None
    visited.add(resolved)

    try:
        text = qmd_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        if _visited is None:
            raise
        return None

    stripped = _strip_fenced_code_blocks(text)
    raw_block_urls: list[str] = []
    for raw_block in _RAW_PASSTHROUGH_BLOCK_RE.finditer(stripped):
        raw_block_urls.extend(_BARE_URL_RE.findall(raw_block.group(1)))

    found = (
        _REMOTE_MD_ASSET_RE.findall(stripped)
        + [
            url
            for url in (
                _REMOTE_SUBRESOURCE_RE.findall(stripped)
                + _CSS_URL_RE.findall(stripped)
                + _CSS_IMPORT_RE.findall(stripped)
            )
            if _is_remote_url(url)
        ]
        + raw_block_urls
    )
    if found:
        return found[0]

    for match in _INCLUDE_DIRECTIVE_RE.finditer(stripped):
        include_path = next(group for group in match.groups() if group)
        result = find_remote_source(qmd_path.parent / include_path, visited)
        if result:
            return result
    return None


def require_no_remote_sources(qmd_path: Path) -> None:
    """Reject remote assets before a PDF render.

    Quarto's LaTeX writer downloads remote images to embed them. An offline
    export must not reach the network, and when it cannot, pandoc fails with a
    Lua traceback instead of naming the asset.
    """
    found = find_remote_source(qmd_path)
    if found:
        raise InvalidRequest(f"Remote resources are disabled during offline PDF export: {found}")
