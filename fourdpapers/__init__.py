"""4Dpapers: scientific papers with live 3D/4D figures.

readers     open_dataset(path): a mesh per time step, whatever the format
figures     turn the 4d-* shortcodes of a paper into interactive HTML and static images
publish     publish(project, ...): render a paper to HTML or PDF through Quarto
signing     sign and verify exported HTML
project     where a paper workspace keeps its files; figure_state: saved cameras and selections
scaffold    init_workspace(dir): make a directory a workspace
cli         the `fourdpapers` command

The Quarto extension under ``_extensions/4dpaper`` and the dashboard server
(``dashboard``) are clients of this package.
"""
from pathlib import Path as _Path

__version__ = (_Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8").strip()
