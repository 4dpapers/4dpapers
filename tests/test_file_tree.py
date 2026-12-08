"""The workspace file policy: what the API may list, read and write."""
from __future__ import annotations

import os

import pytest

from fourdpapers import workspace


@pytest.fixture
def root(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    return ws


def _touch(root, rel, content="x"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


READ_TABLE = [
    # (relative path, readable)
    ("main.qmd", True),
    ("references.bib", True),
    ("sections/intro.qmd", True),
    ("data/case/system/controlDict", True),
    ("_quarto.yml", True),
    ("state/figures/fig.html", True),
    ("_output/main.html", True),
    # hidden directories, any spelling
    ("dashboard/auth.py", False),
    ("Dashboard/auth.py", False),
    ("DASHBOARD/static/js/x.js", False),
    ("_extensions/4dpaper/_extension.yml", False),
    ("_Extensions/4dpaper/x.yml", False),
    ("scripts/verify_signed_html.py", False),
    ("tests/test_x.py", False),
    ("venv/lib/site.py", False),
    ("node_modules/x/index.js", False),
    ("sub/__pycache__/x.pyc", False),
    # dotfiles and dot-directories
    (".env", False),
    (".git/config", False),
    (".GIT/config", False),
    (".venv/bin/python", False),
    ("sections/.hidden.qmd", False),
    # agent and shortcut files, any spelling
    ("CLAUDE.md", False),
    ("claude.md", False),
    ("Claude.MD", False),
    ("AGENTS.md", False),
    ("Agents.yaml", False),
    ("_shortcuts.yml", False),
    ("_Shortcuts.YML", False),
    # secrets
    ("private.pem", False),
    ("keys/signing.KEY", False),
    ("cert.p12", False),
    # runtime state other than figures
    ("state/camera_fig.json", False),
    ("state/upload_tmp/abcd/secret.txt", False),
    ("State/camera_fig.json", False),
    # build artifacts
    ("main_files/libs/x.js", False),
    ("main.html", False),
]


@pytest.mark.parametrize("rel,expected", READ_TABLE)
def test_read_policy(root, rel, expected):
    assert bool(workspace.check_read(root, root / rel)) is expected


WRITE_TABLE = [
    ("main.qmd", True),
    ("sections/new/intro.qmd", True),
    ("references.bib", True),
    ("_4dpaper_styles.yml", True),
    ("data/plot.json", True),
    ("data/case/system/controlDict", True),
    ("notes.txt", True),
    ("custom.css", True),
    # extension allow-list
    ("run.py", False),
    ("run.sh", False),
    ("filter.lua", False),
    ("data/mesh.vtu", False),
    # Quarto project configuration
    ("_quarto.yml", False),
    ("_Quarto.yml", False),
    ("_quarto-paperview.yml", False),
    ("_quarto.yaml", False),
    ("sub/_extension.yml", False),
    # server-owned trees
    ("state/figures/evil.html", False),
    ("_output/evil.html", False),
    ("_OUTPUT/evil.html", False),
    # everything unreadable is unwritable
    ("Dashboard/static/js/zz_probe.js", False),
    (".GIT/config", False),
    ("_Extensions/4dpaper/x.yml", False),
    ("claude.md", False),
    ("Agents.yaml", False),
    (".env", False),
]


@pytest.mark.parametrize("rel,expected", WRITE_TABLE)
def test_write_policy(root, rel, expected):
    decision = workspace.check_write(root, root / rel)
    assert bool(decision) is expected, decision.reason


@pytest.mark.parametrize("rel", ["../outside.qmd", "sections/../../outside.qmd", "/etc/passwd"])
def test_paths_outside_the_workspace_are_denied(root, rel):
    target = (root / rel) if not rel.startswith("/") else rel
    assert not workspace.check_read(root, target)
    assert not workspace.check_write(root, target)


def test_resolve_user_path_rejects_absolute_and_empty(root):
    assert workspace.resolve_user_path(root, "/etc/passwd") is None
    assert workspace.resolve_user_path(root, "") is None
    assert workspace.resolve_user_path(root, "a\x00b") is None
    assert workspace.resolve_user_path(root, "sections/a.qmd") == root / "sections/a.qmd"


@pytest.mark.parametrize("ancestor", ["tests", "scripts", "dashboard", "Library", "thesis_files", ".hidden", "venv"])
def test_workspace_under_a_protected_ancestor_name_still_works(tmp_path, ancestor):
    root = tmp_path / ancestor / "paper"
    _touch(root, "main.qmd")
    _touch(root, "sections/intro.qmd")

    assert workspace.check_read(root, root / "main.qmd")
    assert workspace.check_write(root, root / "sections/intro.qmd")
    listed = [entry["path"] for entry in workspace.list_files(root)]
    assert listed == ["sections", "main.qmd", "sections/intro.qmd"]


def test_symlink_to_a_protected_file_is_denied(root):
    secret = _touch(root, "dashboard/auth.py")
    (root / "data").mkdir()
    os.symlink(secret, root / "data" / "notes.txt")

    assert not workspace.check_read(root, root / "data" / "notes.txt")
    assert not workspace.check_write(root, root / "data" / "notes.txt")


def test_symlink_leaving_the_workspace_is_denied(root, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    os.symlink(outside, root / "notes.txt")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    os.symlink(outside_dir, root / "linked")

    assert not workspace.check_read(root, root / "notes.txt")
    assert not workspace.check_write(root, root / "notes.txt")
    assert not workspace.check_write(root, root / "linked" / "new.qmd")
    assert workspace.list_files(root) == []


def test_write_through_a_symlinked_extensions_dir_is_denied(root, tmp_path):
    """Docker links the application's ``_extensions`` into the workspace."""
    app_extensions = tmp_path / "app" / "_extensions"
    app_extensions.mkdir(parents=True)
    os.symlink(app_extensions, root / "_extensions")

    assert not workspace.check_read(root, root / "_extensions" / "4dpaper" / "x.yml")
    assert not workspace.check_write(root, root / "_extensions" / "4dpaper" / "x.yml")


def test_list_files_hides_and_does_not_descend_hidden_directories(root):
    _touch(root, "main.qmd")
    _touch(root, "sections/intro.qmd")
    _touch(root, "state/figures/fig.html")
    _touch(root, "state/camera_fig.json")
    _touch(root, "venv/lib/python/site.py")
    _touch(root, ".venv/lib/site.py")
    _touch(root, "CLAUDE.md")
    _touch(root, "main_files/libs/x.js")

    entries = workspace.list_files(root)

    assert [entry["path"] for entry in entries] == [
        "sections",
        "state",
        "state/figures",
        "main.qmd",
        "sections/intro.qmd",
        "state/figures/fig.html",
    ]
    main = next(entry for entry in entries if entry["path"] == "main.qmd")
    assert main == {"path": "main.qmd", "is_dir": False, "size": 1, "type": ".qmd"}


def test_list_files_does_not_walk_into_hidden_directories(root, monkeypatch):
    _touch(root, "main.qmd")
    for index in range(50):
        _touch(root, f"venv/lib/pkg{index}/mod.py")

    visited = []
    real_walk = os.walk

    def recording_walk(top, **kwargs):
        for current, dirs, files in real_walk(top, **kwargs):
            visited.append(current)
            yield current, dirs, files

    monkeypatch.setattr(os, "walk", recording_walk)
    workspace.list_files(root)

    assert visited == [str(root)]
