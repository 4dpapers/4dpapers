#!/usr/bin/env python3
"""Write the attribute tables of docs/guide/shortcodes.md.

The attribute names come from the parser (``_KNOWN`` and ``_KNOWN_NUMBERED``
in ``fourdpapers/figures/parser.py``), so the guide cannot drift from what
``fourdpapers validate`` accepts. Only the one-line explanations are written
here. An attribute without an explanation stops the script.

    python scripts/generate_shortcode_reference.py          # rewrite the page
    python scripts/generate_shortcode_reference.py --check  # fail if it is out of date
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from fourdpapers.figures.parser import _KNOWN, _KNOWN_NUMBERED  # noqa: E402

PAGE = REPO / "docs" / "guide" / "shortcodes.md"

# What each attribute means. A kind can say it differently under its own name.
MEANING = {
    "id": "A short name for the figure: letters, digits, `-` and `_`. Every figure needs its own.",
    "caption": "The text printed under the figure.",
    "height": "How tall the figure is, for example `500px`.",
    "src": "The data file or folder. A path from the paper's folder, or `@name/path` (see [Shortcuts](#shortcuts-for-long-paths)).",
    "field": "The field shown when the figure opens.",
    "fields": "The fields the reader can switch between, separated by commas.",
    "time": "The step shown: `first`, `mid` (the default), `last`, or a step number.",
    "style": "A named look from `_4dpaper_styles.yml`.",
    "decimate": "Simplify a heavy surface: `auto` (the default), `none`, or the fraction of faces to remove, such as `0.8`.",
    "stride": "Use every nth step of the timeline.",
    "layout": "The grid as `COLSxROWS`, for example `2x1`.",
    "camera": "`independent` (the default) or `sync`, which makes all the figures turn together.",
    "steps": "How many frames to show. The default is 4.",
    "times": "The frames to show, instead of `steps`: for example `0,2,last`.",
    "fps": "Frames per second of the video. The default is 10.",
    "ncols": "The number of columns, instead of `layout`.",
    "gap": "The space between cells, for example `12px`.",
    "cmap": "The colour map of this source, for example `viridis`.",
    "line_width": "The line width of this source, for sources drawn as lines.",
    "colorbar": "Whether this source shows a colour bar.",
    "opacity": "How see-through this source is, from 0 to 1.",
    "cap": "The caption of this cell.",
    "alt": "The text a screen reader says for this cell.",
}
# Numbered attributes that mean something other than the plain attribute.
NUMBERED_MEANING = {
    "4d-panel": {
        "id": "The name of this cell's figure. A cell without one is skipped.",
        "src": "The data of this cell.",
        "field": "The field this cell shows.",
        "fields": "The fields the reader can switch between in this cell.",
        "time": "The step this cell shows.",
        "style": "The named look of this cell.",
        "decimate": "Simplification for this cell.",
        "stride": "Every nth step for this cell.",
    },
    "4d-multi-image": {
        "src": "The data of this source. You need at least one.",
        "field": "The field this source shows.",
        "fields": "The fields the reader can switch between for this source.",
        "decimate": "Simplification for this source.",
    },
    "4d-graph-panel": {
        "id": "The name of this cell's graph. A cell without one is skipped.",
        "src": "The Plotly JSON file of this cell.",
    },
}
KIND_MEANING = {
    "4d-multi-image": {"time": "The step shown, for all sources.", "stride": "Every nth step, for all sources.",
                       "style": "A named look for the whole scene."},
    "4d-panel": {"style": "A named look for every cell that does not set its own.",
                 "decimate": "Simplification for every cell that does not set its own.",
                 "stride": "Every nth step for every cell that does not set its own."},
    "4d-video": {"field": "The field drawn in the video.", "time": "The step shown in the poster picture."},
    "4d-timeseries": {"field": "The field shown in every frame."},
    "4d-graph": {"src": "The Plotly JSON file."},
}

# Written by hand, because the Python parser does not know these: the Lua filter
# in _extensions/4dpaper/shortcodes.lua reads them. Keep in step with
# `fourd_subimages` there.
HAND_WRITTEN = """\
| Attribute | What it does |
|---|---|
| `id` | An optional name for the figure, so you can refer to it. |
| `caption` | The text printed under the grid. |
| `layout` | The grid as `COLSxROWS`, for example `3x1`. |
| `ncols` | The number of columns, instead of `layout`. |
| `gap` | The space between pictures, for example `12px`. |
| `src1`, `src2`, … | The picture files, one per cell. |
| `cap1`, `cap2`, … | The caption of each picture. |
| `alt1`, `alt2`, … | The text a screen reader says for each picture. |
"""


def meaning(kind: str, name: str, *, numbered: bool) -> str:
    if numbered and name in NUMBERED_MEANING.get(kind, {}):
        return NUMBERED_MEANING[kind][name]
    if not numbered and name in KIND_MEANING.get(kind, {}):
        return KIND_MEANING[kind][name]
    try:
        return MEANING[name]
    except KeyError:
        raise SystemExit(
            f"no explanation for attribute '{name}' of {kind}: add it to MEANING in {Path(__file__).name}"
        ) from None


def table(kind: str) -> str:
    first = ("id", "caption", "height")
    plain = sorted(_KNOWN[kind], key=lambda n: (first.index(n) if n in first else len(first), n))
    rows = [(f"`{n}`", meaning(kind, n, numbered=False)) for n in plain]
    for name in sorted(_KNOWN_NUMBERED.get(kind, ())):
        rows.append((f"`{name}1`, `{name}2`, …", meaning(kind, name, numbered=True)))
    lines = ["| Attribute | What it does |", "|---|---|"]
    lines += [f"| {a} | {m} |" for a, m in rows]
    return "\n".join(lines) + "\n"


def block(kind: str) -> str:
    return f"<!-- BEGIN GENERATED {kind} -->"


def tables() -> dict[str, str]:
    return {kind: table(kind) for kind in _KNOWN}


def fill(text: str) -> str:
    """The page with every generated block replaced by a fresh table."""
    for kind, body in tables().items():
        pattern = re.compile(rf"({re.escape(block(kind))}\n).*?(<!-- END GENERATED {re.escape(kind)} -->)", re.S)
        if not pattern.search(text):
            raise SystemExit(f"{PAGE.name} has no marker pair for {kind}")
        text = pattern.sub(lambda m, body=body: m.group(1) + "\n" + body + "\n" + m.group(2), text)
    hand = re.compile(r"(<!-- BEGIN HAND-WRITTEN 4d-subimages -->\n).*?(<!-- END HAND-WRITTEN 4d-subimages -->)", re.S)
    if not hand.search(text):
        raise SystemExit(f"{PAGE.name} has no marker pair for 4d-subimages")
    return hand.sub(lambda m: m.group(1) + "\n" + HAND_WRITTEN + "\n" + m.group(2), text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="change nothing; exit 1 if the page is out of date")
    args = parser.parse_args()
    current = PAGE.read_text(encoding="utf-8")
    updated = fill(current)
    if args.check:
        if updated != current:
            print(f"{PAGE.relative_to(REPO)} is out of date: run python scripts/generate_shortcode_reference.py",
                  file=sys.stderr)
            return 1
        return 0
    if updated != current:
        PAGE.write_text(updated, encoding="utf-8")
        print(f"updated {PAGE.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
