"""Shortcut routes: the API for ``_shortcuts.yml``."""
from __future__ import annotations

import yaml

from fourdpapers.figures.shortcuts import ShortcutResolver
from tests.test_server_support import ServerTestCase


class ShortcutsTest(ServerTestCase):
    def resolver(self):
        return ShortcutResolver(config_path=self.project.shortcuts_path, project_root=self.root)

    def test_listing_is_empty_without_a_config(self):
        assert self.data(self.get("/api/shortcuts")) == {"shortcuts": [], "descriptions": {}, "count": 0}

    def test_listing_reflects_edits_made_on_disk(self):
        """No cached resolver: the file is read on each request."""
        self.write("_shortcuts.yml", "shortcuts:\n  hpc:\n    path: /mnt/hpc\n    description: Cluster\n")
        assert self.data(self.get("/api/shortcuts")) == {
            "shortcuts": ["hpc"], "descriptions": {"hpc": "Cluster"}, "count": 1,
        }
        self.write("_shortcuts.yml", "shortcuts:\n  local: data\n")
        assert self.data(self.get("/api/shortcuts"))["shortcuts"] == ["local"]

    def test_created_shortcut_resolves_for_the_renderer(self):
        (self.root / "data" / "cases").mkdir(parents=True)
        response = self.post("/api/shortcuts", {"name": "cases", "path": "data/cases", "description": " Sims "})
        assert response.code == 200
        assert self.data(response) == {"status": "ok", "name": "cases", "path": str(self.root / "data/cases")}
        assert self.data(self.get("/api/shortcuts"))["descriptions"] == {"cases": "Sims"}
        assert self.resolver().resolve("@cases/run1/case.foam") == self.root / "data/cases/run1/case.foam"

    def test_create_keeps_other_shortcuts_and_replaces_same_name(self):
        (self.root / "a").mkdir()
        (self.root / "b").mkdir()
        self.post("/api/shortcuts", {"name": "one", "path": "a"})
        self.post("/api/shortcuts", {"name": "two", "path": "a"})
        self.post("/api/shortcuts", {"name": "one", "path": "b"})
        config = yaml.safe_load(self.project.shortcuts_path.read_text())
        assert list(config["shortcuts"]) == ["one", "two"]
        assert config["shortcuts"]["one"]["path"] == str(self.root / "b")

    def test_create_validates_name_and_path(self):
        (self.root / "a").mkdir()
        bad = [
            {"path": "a"},
            {"name": "", "path": "a"},
            {"name": "Has-Dash", "path": "a"},
            {"name": "9lives", "path": "a"},
            {"name": "../x", "path": "a"},
            {"name": "ok"},
            {"name": "ok", "path": "   "},
            {"name": "ok", "path": "does/not/exist"},
            {"name": "ok", "path": "a", "description": 5},
        ]
        for body in bad:
            with self.subTest(body=body):
                assert self.post("/api/shortcuts", body).code == 400
        assert not self.project.shortcuts_path.exists()

    def test_delete_removes_one_shortcut(self):
        (self.root / "a").mkdir()
        self.post("/api/shortcuts", {"name": "one", "path": "a"})
        self.post("/api/shortcuts", {"name": "two", "path": "a"})
        response = self.request("DELETE", "/api/shortcuts/one")
        assert response.code == 200
        assert self.data(response) == {"status": "ok", "deleted": "one"}
        assert self.data(self.get("/api/shortcuts"))["shortcuts"] == ["two"]
        assert self.request("DELETE", "/api/shortcuts/one").code == 404

    def test_delete_with_an_invalid_name_matches_no_route(self):
        assert self.request("DELETE", "/api/shortcuts/Bad-Name").code == 404
        assert self.request("DELETE", "/api/shortcuts/..%2f_quarto").code == 404

    def test_corrupt_config_is_reported_not_overwritten(self):
        self.write("_shortcuts.yml", "shortcuts: [unclosed\n")
        (self.root / "a").mkdir()
        assert self.post("/api/shortcuts", {"name": "one", "path": "a"}).code == 500
        assert self.project.shortcuts_path.read_text() == "shortcuts: [unclosed\n"

    def test_the_config_file_is_not_reachable_through_the_file_api(self):
        self.write("_shortcuts.yml", "shortcuts:\n  hpc: /mnt/hpc\n")
        assert self.get("/api/file?path=_shortcuts.yml").code == 403
        assert self.post("/api/file", {"path": "_shortcuts.yml", "content": "x"}).code == 403
