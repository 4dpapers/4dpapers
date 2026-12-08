"""File and static routes over HTTP: what a client can read, write and fetch."""
from __future__ import annotations

import os
import sys

import pytest

from tests.test_server_support import API_KEY, ServerTestCase


def _case_insensitive_filesystem(path) -> bool:
    probe = path / "CaseProbe"
    probe.write_text("x")
    try:
        return (path / "caseprobe").exists()
    finally:
        probe.unlink()


class FileApiTest(ServerTestCase):
    def get_app(self):
        app = super().get_app()
        self.write("main.qmd", "# ok")
        self.write("sections/intro.qmd", "intro")
        self.write("dashboard/auth.py", "SECRET")
        self.write(".git/config", "[core]")
        self.write(".env", "FOURD_API_KEY=secret")
        self.write("CLAUDE.md", "internal")
        self.write("AGENTS.md", "internal")
        self.write("agents.yaml", "internal")
        self.write("_shortcuts.yml", "shortcuts: {}")
        self.write("private.pem", "private")
        self.write("_extensions/4dpaper/_extension.yml", "title: x")
        self.write("_quarto.yml", "project:\n  output-dir: _output\n")
        self.write("state/camera_fig.json", "{}")
        self.write("state/upload_tmp/abcd/secret.txt", "secret")
        return app

    def read(self, path):
        return self.get(f"/api/file?path={path}")

    def save(self, path, content="pwned"):
        return self.post("/api/file", {"path": path, "content": content})

    def test_reads_a_normal_file(self):
        response = self.read("main.qmd")
        assert response.code == 200
        assert response.body == b"# ok"
        assert response.headers["Content-Type"].startswith("text/plain")

    def test_denied_reads_in_every_spelling(self):
        for path in (
            "dashboard/auth.py", "Dashboard/auth.py", "DASHBOARD/AUTH.PY",
            ".git/config", ".GIT/config", ".Git/Config",
            ".env", ".ENV",
            "CLAUDE.md", "claude.md", "Claude.Md",
            "AGENTS.md", "agents.md",
            "agents.yaml", "Agents.yaml", "AGENTS.YAML",
            "_shortcuts.yml", "_Shortcuts.yml",
            "private.pem", "PRIVATE.PEM",
            "_extensions/4dpaper/_extension.yml", "_Extensions/4dpaper/_extension.yml",
            "state/camera_fig.json", "State/camera_fig.json",
            "state/upload_tmp/abcd/secret.txt",
        ):
            with self.subTest(path=path):
                response = self.read(path)
                assert response.code == 403, (path, response.code, response.body[:80])
                assert b"SECRET" not in response.body and b"secret" not in response.body

    def test_every_kind_of_key_material_is_denied(self):
        """The old server's test listed these suffixes; the new suite kept only .pem."""
        for name in ("tls.key", "tls.crt", "site.cert", "bundle.p12", "identity.pfx", "sub/dir/Server.KEY"):
            self.write(name, "KEYMATERIAL")
            with self.subTest(name=name):
                response = self.read(name)
                assert response.code == 403, (name, response.code)
                assert b"KEYMATERIAL" not in response.body
        listed = [entry["path"] for entry in self.data(self.get("/api/files"))["files"]]
        assert not [path for path in listed if path.lower().endswith((".key", ".crt", ".cert", ".p12", ".pfx"))]

    def test_denied_writes_in_every_spelling(self):
        for path in (
            "Dashboard/static/js/zz_probe.js", "dashboard/static/js/zz_probe.js",
            ".GIT/config", ".git/hooks/pre-commit",
            "_Extensions/4dpaper/evil.yml", "_extensions/4dpaper/evil.yml",
            "claude.md", "CLAUDE.md", "Agents.yaml",
            "_quarto.yml", "_Quarto.yml", "_quarto-paperview.yml", "_QUARTO.YML",
            "sub/_extension.yml",
            "state/figures/evil.html", "_output/evil.html",
            "run.py", "filter.lua", "tool.sh",
        ):
            with self.subTest(path=path):
                response = self.save(path)
                assert response.code == 403, (path, response.code, response.body[:120])
        assert not (self.root / "dashboard" / "static").exists()
        assert not (self.root / "sub").exists()
        assert (self.root / "_quarto.yml").read_text() == "project:\n  output-dir: _output\n"
        assert (self.root / ".git" / "config").read_text() == "[core]"
        assert (self.root / "CLAUDE.md").read_text() == "internal"

    def test_traversal_and_absolute_paths_are_rejected(self):
        outside = self.root.parent / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        for path in ("../outside.txt", "sections/../../outside.txt", "%2e%2e/outside.txt", str(outside)):
            with self.subTest(path=path):
                assert self.read(path).code in (400, 403)
        for path in ("../written.qmd", "sections/../../written.qmd", str(self.root.parent / "written.qmd")):
            with self.subTest(path=path):
                assert self.save(path).code in (400, 403)
        assert not (self.root.parent / "written.qmd").exists()

    def test_symlink_out_of_the_workspace_is_not_followed(self):
        outside = self.root.parent / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        os.symlink(outside, self.root / "link.txt")
        assert self.read("link.txt").code == 403
        assert self.save("link.txt").code == 403
        assert outside.read_text() == "outside"

    def test_writes_create_parent_directories(self):
        response = self.save("sections/new/part.qmd", "hello")
        assert response.code == 200
        assert self.data(response) == {"status": "saved", "path": "sections/new/part.qmd"}
        assert (self.root / "sections/new/part.qmd").read_text() == "hello"

    def test_missing_file_is_404_and_binary_is_415(self):
        assert self.read("nope.qmd").code == 404
        (self.root / "data").mkdir()
        (self.root / "data" / "blob.txt").write_bytes(b"\xff\xfe\x00binary")
        assert self.read("data/blob.txt").code == 415

    def test_oversized_content_is_413(self):
        response = self.save("big.txt", "x" * (10 * 1024 * 1024 + 1))
        assert response.code == 413
        assert not (self.root / "big.txt").exists()

    def test_malformed_json_is_400(self):
        response = self.request("POST", "/api/file", body="{not json", headers={"Content-Type": "application/json"})
        assert response.code == 400
        response = self.request("POST", "/api/file", body="[1, 2]", headers={"Content-Type": "application/json"})
        assert response.code == 400

    def test_file_tree_lists_only_visible_entries(self):
        listing = self.data(self.get("/api/files"))
        paths = [entry["path"] for entry in listing["files"]]
        assert paths == [
            "_output", "sections", "state", "state/figures",
            "_quarto.yml", "main.qmd", "sections/intro.qmd",
        ]
        assert listing["count"] == len(paths)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX paths")
class AncestorNamedWorkspaceTest(ServerTestCase):
    """A workspace whose own ancestors have protected names must still work."""

    workspace_subpath = "tests/thesis_files/scripts/Library/paper"

    def test_lists_reads_and_writes(self):
        self.write("main.qmd", "# nested")
        listing = self.data(self.get("/api/files"))
        assert "main.qmd" in [entry["path"] for entry in listing["files"]]
        assert self.get("/api/file?path=main.qmd").body == b"# nested"
        assert self.post("/api/file", {"path": "notes.md", "content": "n"}).code == 200
        assert (self.root / "notes.md").read_text() == "n"


class StaticRoutesTest(ServerTestCase):
    def settings_kwargs(self):
        return {"api_key": API_KEY}

    def get_app(self):
        app = super().get_app()
        self.write("_output/paper.html", "<html>paper</html>")
        self.write("state/figures/fig.html", "<html>figure</html>")
        self.write("state/upload_tmp/probe/secret.txt", "secret")
        self.write("state/camera_fig.json", "{}")
        self.write("secret.txt", "top secret")
        return app

    def keyed(self, path, method="GET"):
        return self.request(method, path, headers={"X-API-Key": API_KEY})

    def test_output_needs_the_key_and_is_never_cached(self):
        assert self.get("/output/paper.html").code == 401
        response = self.keyed("/output/paper.html")
        assert response.code == 200
        assert b"paper" in response.body
        assert response.headers["Cache-Control"] == "no-store, no-cache, must-revalidate, max-age=0"

    def test_output_head_probe_works(self):
        assert self.keyed("/output/paper.html", method="HEAD").code == 200
        assert self.keyed("/output/missing.html", method="HEAD").code == 404

    def test_figures_need_the_key(self):
        assert self.get("/state/figures/fig.html").code == 401
        assert b"figure" in self.keyed("/state/figures/fig.html").body

    def test_other_runtime_state_is_never_served(self):
        for path in ("/state/upload_tmp/probe/secret.txt", "/state/camera_fig.json", "/state/"):
            with self.subTest(path=path):
                assert self.get(path).code == 401
                assert self.keyed(path).code == 403

    def test_static_routes_reject_traversal(self):
        for path in (
            "/output/../secret.txt",
            "/output/%2e%2e/secret.txt",
            "/output/..%2fsecret.txt",
            "/state/figures/../camera_fig.json",
            "/state/figures/%2e%2e/camera_fig.json",
            "/assets/../auth.py",
            "/assets/%2e%2e/%2e%2e/serve.py",
            "/output//etc/passwd",
        ):
            with self.subTest(path=path):
                response = self.keyed(path)
                assert response.code in (403, 404), (path, response.code)
                assert b"top secret" not in response.body

    def test_dashboard_assets_and_index_are_public(self):
        index = self.get("/")
        assert index.code == 200
        assert b"<html" in index.body.lower()
        assert self.get("/assets/js/auth.js").code == 200
        assert self.request("HEAD", "/").code == 200

    def test_index_is_revalidated_so_new_asset_stamps_are_picked_up(self):
        # index.html names every script and stylesheet with a ?v=<hash> stamp.
        # A browser that reuses a stale copy keeps loading the old assets.
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                response = self.request(method, "/")
                assert response.headers.get("Cache-Control") == "no-cache"
        # Stamped assets may be cached for as long as the stamp is unchanged.
        stamped = self.get("/assets/js/auth.js?v=abc")
        assert "max-age" in stamped.headers.get("Cache-Control", "")


class CaseInsensitiveDiskTest(ServerTestCase):
    """On macOS and Docker Desktop mounts ``Dashboard/`` IS ``dashboard/``."""

    def test_write_through_a_differently_cased_protected_directory(self):
        if not _case_insensitive_filesystem(self.root):
            pytest.skip("filesystem is case-sensitive")
        self.write("dashboard/static/js/app.js", "original")
        response = self.post("/api/file", {"path": "Dashboard/static/js/app.js", "content": "pwned"})
        assert response.code == 403
        assert (self.root / "dashboard/static/js/app.js").read_text() == "original"
        assert self.get("/api/file?path=DASHBOARD/static/js/app.js").code == 403
