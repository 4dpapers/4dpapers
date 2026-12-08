#!/usr/bin/env python3
"""Quarto post-render hook: sign rendered HTML outputs when configured."""
from __future__ import annotations

import sys

from dashboard.document_signing import sign_html_file_if_configured
from fourdpapers.project import current_project


def main() -> int:
    output_dir = current_project().output_dir
    if not output_dir.exists():
        print(f"No output directory at {output_dir} — skipping HTML signing.", file=sys.stderr)
        return 0

    signed = 0
    for html_path in sorted(output_dir.rglob("*.html")):
        if sign_html_file_if_configured(html_path):
            signed += 1
            print(f"Signed rendered HTML: {html_path}", file=sys.stderr)

    if signed == 0:
        print("Rendered HTML signing disabled or no HTML outputs found.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
