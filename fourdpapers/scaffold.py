"""Prepare a directory to be a paper workspace.

A workspace is a Quarto project wired to the 4dpaper extension of this
installation. `init_workspace` creates what is missing and never overwrites
what the author already has, so it is safe to run on every start.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .project import APP_ROOT, EXTENSION_NAME, Project, extension_dir

PROFILES = ("_quarto-apphtml.yml", "_quarto-paperview.yml")

QUARTO_PROJECT = """\
project:
  title: "4Dpapers Project"
  output-dir: _output
  pre-render:
    - _extensions/4dpaper/4dpaper.py
  post-render:
    - _extensions/4dpaper/inject_figures.py
    - _extensions/4dpaper/cache_bust_assets.py
filters:
  - _extensions/4dpaper/breakable-code.lua
"""

STARTER_PAPER = """\
---
title: "4Dpapers Scientific Analysis"
subtitle: "Powered by Quarto + vtk.js"
author:
  - name: "Your Name"
    affiliation: "Your Institution"
date: today
abstract: |
  This is a 4Dpapers project. Write in Quarto Markdown, embed live 3D figures
  with `4d-image` shortcodes, and compile to HTML or PDF.
format:
  html:
    code-fold: true
    toc: true
  pdf:
    keep-tex: false
---

# Introduction

Replace this with your content.

{{< include sections/01_introduction.qmd >}}
"""

STARTER_SECTION = """\
## Introduction

Add your introduction here.
"""

STARTER_BIBLIOGRAPHY = """\
@article{example2024,
  title={Example Citation},
  author={Example, Author},
  year={2024}
}
"""

GITIGNORE = """\
# Build artifacts
_output/
_freeze/
.quarto/
.cache/

# State files (runtime)
state/figures/
state/*.json
state/upload_tmp/

# Links into the 4Dpapers installation (machine-specific; `fourdpapers init` recreates them)
_extensions
_quarto-apphtml.yml
_quarto-paperview.yml

# Configuration (machine-specific)
_shortcuts.yml

# Python
__pycache__/
*.py[cod]
.venv/
venv/

# IDE
.vscode/
.cursor/
*.swp
.DS_Store
"""


@dataclass
class InitReport:
    project: Path
    created: list[str] = field(default_factory=list)
    linked: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "project": str(self.project),
            "created": self.created,
            "linked": self.linked,
            "kept": self.kept,
            "warnings": self.warnings,
        }


def init_workspace(root: Path | str, *, starter: bool = True) -> InitReport:
    """Make `root` a workspace. With `starter`, an empty directory also gets a
    first paper. Returns what was created, linked and left alone."""
    project = Project(Path(root).expanduser().resolve())
    root = project.root
    report = InitReport(project=root)
    root.mkdir(parents=True, exist_ok=True)

    def write(relative: str, content: str) -> None:
        path = root / relative
        if path.exists() or path.is_symlink():
            report.kept.append(relative)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        report.created.append(relative)

    def link(relative: str, source: Path) -> None:
        # An existing link is refreshed. Anything else already there is the
        # author's and is left alone: replacing it would delete their copy.
        path = root / relative
        if path.is_symlink():
            if os.readlink(path) != str(source):
                path.unlink()
                path.symlink_to(source)
            report.linked.append(relative)
        elif path.exists():
            report.kept.append(relative)
            report.warnings.append(
                f"{relative} exists and is not a link to {source}; the workspace's own copy is used"
            )
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(source)
            report.linked.append(relative)

    has_project = (root / "_quarto.yml").exists() or any(root.glob("*.qmd"))
    if starter and not has_project:
        write("main.qmd", STARTER_PAPER)
        write("sections/01_introduction.qmd", STARTER_SECTION)
        write("references.bib", STARTER_BIBLIOGRAPHY)
        for directory in ("data", "media"):
            (root / directory).mkdir(exist_ok=True)

    write("_quarto.yml", QUARTO_PROJECT)
    write(".gitignore", GITIGNORE)
    project.figures_dir.mkdir(parents=True, exist_ok=True)
    project.output_dir.mkdir(parents=True, exist_ok=True)

    # Quarto resolves the extension and the render profiles relative to the project.
    extensions = root / "_extensions"
    if extensions.is_dir() and not extensions.is_symlink():
        # The project has extensions of its own: ours goes beside them.
        link(f"_extensions/{EXTENSION_NAME}", extension_dir())
    else:
        link("_extensions", extension_dir().parent)
    for profile in PROFILES:
        link(profile, APP_ROOT / profile)
    return report
