"""Shared by the hook scripts beside it: run a `main()` of the installed library.

The hooks stay in the extension because `_quarto.yml` files name them by
path. Everything they do lives in the `fourdpapers` package.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def run(module_name: str) -> None:
    try:
        from fourdpapers.project import extension_dir
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] != "fourdpapers":
            raise
        sys.exit(
            f"{_HERE.name} hook: cannot import the 'fourdpapers' package ({exc}).\n\n"
            "Quarto must run this hook with the Python environment 4Dpapers is\n"
            "installed in. From the 4Dpapers source tree, in that environment:\n\n"
            "    pip install -e .\n"
        )
    # The Lua filter beside this file and the Python that generates what it
    # embeds must come from the same copy of the code.
    installed = extension_dir().resolve()
    if installed != _HERE:
        sys.exit(
            f"ERROR: this project uses the 4dpaper extension at {_HERE}, but the installed "
            f"fourdpapers package belongs to {installed}. Figures would be built by a "
            "different copy of the code than the filter that embeds them. Relink the "
            "extension with: fourdpapers init <project directory>"
        )
    sys.exit(importlib.import_module(module_name).main() or 0)
