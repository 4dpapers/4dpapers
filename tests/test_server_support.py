"""Shared harness: a real application from ``make_app`` over a temporary workspace."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from tornado.testing import AsyncHTTPTestCase

from dashboard.server import make_app
from dashboard.settings import Settings
from fourdpapers.project import Project

API_KEY = "test-key"


def unexpected_publish(*args, **kwargs):
    raise AssertionError("this test must not render")


def unexpected_preview(*args, **kwargs):
    raise AssertionError("this test must not render a preview")


class ServerTestCase(AsyncHTTPTestCase):
    """Drives real HTTP through the real route table.

    Subclasses override ``settings_kwargs`` for configuration and assign
    ``publish`` / ``render_preview`` to stand in for Quarto and PyVista.
    """

    publish = staticmethod(unexpected_publish)
    render_preview = staticmethod(unexpected_preview)

    #: Workspace location below the temporary directory.
    workspace_subpath = "ws"

    def settings_kwargs(self) -> dict:
        return {}

    def get_app(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve() / self.workspace_subpath
        self.root.mkdir(parents=True)
        self.project = Project(self.root)
        self.settings = Settings(project=self.project, **self.settings_kwargs())
        return make_app(self.settings, publish=self.publish, render_preview=self.render_preview)

    def tearDown(self):
        super().tearDown()
        self._tmp.cleanup()

    def write(self, relative: str, content: str = "x") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def request(self, method: str, path: str, *, json_body=None, body=None, headers=None, timeout=30):
        headers = dict(headers or {})
        if json_body is not None:
            body = json.dumps(json_body)
            headers.setdefault("Content-Type", "application/json")
        if method in ("POST", "PUT", "PATCH") and body is None:
            body = b""
        # Not self.fetch: its 5 s ceiling is shorter than a real render.
        return self.io_loop.run_sync(
            lambda: self.http_client.fetch(
                self.get_url(path), method=method, body=body, headers=headers,
                raise_error=False, request_timeout=timeout,
            ),
            timeout=timeout + 5,
        )

    def get(self, path: str, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path: str, json_body=None, **kwargs):
        return self.request("POST", path, json_body=json_body, **kwargs)

    @staticmethod
    def data(response) -> dict:
        return json.loads(response.body)
