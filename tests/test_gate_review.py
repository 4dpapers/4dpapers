"""Defects the independent review of the server gate found (docs/refactor/wave1-review.md).

Each test reproduces one finding against the real application.
"""
from __future__ import annotations

import ipaddress
import os
import socket
from pathlib import Path

import pytest
import tornado.web

from dashboard import shortcuts_plugin
from dashboard.http import ApiHandler, Gate, split_host
from dashboard.server import make_app, route_table
from dashboard.settings import Settings, published_host
from fourdpapers.project import Project
from tests.test_server_support import API_KEY, ServerTestCase


def settings(**kwargs) -> Settings:
    return Settings(project=Project("/nonexistent"), **kwargs)


# ── Startup guard ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("proxied", [
    {"allowed_origin": "https://paper.example.com"},
    {"allowed_hosts": frozenset({"paper.example.com"})},
    {"trusted_proxies": (ipaddress.ip_network("172.16.0.0/12"),)},
])
@pytest.mark.parametrize("network", [
    {"bind_address": "0.0.0.0", "publish_spec": "127.0.0.1:5006:5006"},
    {"bind_address": "127.0.0.1"},
])
def test_keyless_server_configured_for_a_proxy_is_refused(proxied, network):
    """The production overlay publishes the app on loopback and puts Caddy in
    front of it: a loopback publish says nothing about who can reach it."""
    level, message = settings(**proxied, **network).startup_report()
    assert level == "refuse"
    assert "FOURD_API_KEY" in message


def test_keyless_proxied_server_starts_with_the_explicit_override():
    cfg = settings(bind_address="0.0.0.0", allowed_origin="https://paper.example.com", allow_insecure=True)
    assert cfg.startup_report()[0] == "warn"


@pytest.mark.parametrize("spec", [
    "localhost:1:2:3:4", "127.0.0.1:5006", "127.0.0.1::5006", "127.0.0.1:x:5006",
    "127.0.0.1:5006:5006 0.0.0.0:5006:5006", "[::1]5006:5006",
])
def test_malformed_publish_spec_never_counts_as_loopback(spec):
    assert published_host(spec) == ""
    assert settings(bind_address="0.0.0.0", publish_spec=spec).startup_report()[0] == "refuse"


@pytest.mark.parametrize("spec,host", [
    ("127.0.0.1:5006:5006", "127.0.0.1"),
    ("127.0.0.1:5006:5006/tcp", "127.0.0.1"),
    ("localhost:8000-8010:5006", "localhost"),
    ("[::1]:5006:5006", "::1"),
])
def test_well_formed_publish_spec(spec, host):
    assert published_host(spec) == host


# ── Every handler really runs the gate ────────────────────────────────────────


def test_make_app_refuses_a_handler_that_skips_the_gate(tmp_path, monkeypatch):
    class ForgetsTheGate(ApiHandler):
        def prepare(self) -> None:
            pass

        def get(self) -> None:
            self.write({"open": True})

    monkeypatch.setattr(shortcuts_plugin, "ROUTES", [*shortcuts_plugin.ROUTES, (r"/api/open", ForgetsTheGate)])
    with pytest.raises(TypeError, match="ForgetsTheGate"):
        make_app(Settings(project=Project(tmp_path), api_key=API_KEY))


def test_a_bare_gate_subclass_is_gated(tmp_path, monkeypatch):
    """Deriving from Gate is enough: the checks run in Gate.prepare itself."""

    class Bare(Gate):
        def get(self) -> None:
            self.write({"reached": True})

    monkeypatch.setattr(shortcuts_plugin, "ROUTES", [*shortcuts_plugin.ROUTES, (r"/api/bare", Bare)])

    class Case(ServerTestCase):
        def settings_kwargs(self):
            return {"api_key": API_KEY}

        def runTest(self):
            assert self.get("/api/bare").code == 401
            assert self.get("/api/bare", headers={"X-API-Key": API_KEY, "Host": "evil.example"}).code == 403
            assert self.get("/api/bare", headers={"X-API-Key": API_KEY}).code == 200

    case = Case()
    case.setUp()
    try:
        case.runTest()
    finally:
        case.tearDown()


def test_quick_export_routes_are_part_of_the_pinned_surface(tmp_path):
    base = route_table(Settings(project=Project(tmp_path)))
    quick = route_table(Settings(project=Project(tmp_path), quick_target=str(tmp_path / "x.vtu")))
    assert [route for route in quick if route not in base] == [
        ("GET", "/quick.html", "public"),
        ("HEAD", "/quick.html", "public"),
        ("GET", "/quick-assets/(relay\\.js)", "public"),
        ("HEAD", "/quick-assets/(relay\\.js)", "public"),
        ("GET", "/api/quick-target", "key"),
        ("POST", "/api/quick-init", "key"),
        ("POST", "/api/quick-export", "key"),
    ]


# ── Origin and Host parsing ───────────────────────────────────────────────────


class OriginParsingTest(ServerTestCase):
    def post_from(self, origin: str):
        return self.post("/api/file", {"path": "x.qmd", "content": "x"}, headers={"Origin": origin})

    def test_only_a_bare_http_origin_naming_this_server_is_same_origin(self):
        own = f"127.0.0.1:{self.get_http_port()}"
        for origin in (f"evil://{own}", f"file://{own}/x", f"//{own}", f"http://{own}/evil",
                       f"http://{own}?x=1", f"http://user@{own}", f"http://{own}#f"):
            with self.subTest(origin=origin):
                assert self.post_from(origin).code == 403
        for origin in (f"http://{own}", f"https://{own}", f"HTTP://{own}"):
            with self.subTest(origin=origin):
                assert self.post_from(origin).code == 200

    def test_malformed_host_headers_are_refused(self):
        for host in ("[127.0.0.1]evil.com", "127.0.0.1:evil.com", "[::1", "localhost:80:80"):
            with self.subTest(host=host):
                assert self.get("/api/files", headers={"Host": host}).code in (400, 403)


@pytest.mark.parametrize("header", ["[127.0.0.1]evil.com", "127.0.0.1:evil.com", "[::1", "a:1:2", ""])
def test_split_host_rejects_malformed_headers(header):
    assert split_host(header) == ""


def test_the_empty_hostname_is_never_allowed():
    # bind_address "" means every interface; it must not make "" an accepted name.
    assert not settings(bind_address="", api_key="k").host_is_allowed("")


# ── Request bodies are not read before the gate ───────────────────────────────


class BodyBeforeGateTest(ServerTestCase):
    def settings_kwargs(self):
        return {"api_key": API_KEY}

    def exchange(self, head: str, wait_s: float = 3.0) -> bytes:
        """Send only a request head declaring a large body and read what comes back."""
        with socket.create_connection(("127.0.0.1", self.get_http_port()), timeout=wait_s) as conn:
            conn.sendall(head.encode())
            self.io_loop.run_sync(lambda: __import__("asyncio").sleep(0.3))
            conn.settimeout(wait_s)
            try:
                return conn.recv(4096)
            except TimeoutError:
                return b""

    def test_unauthenticated_request_is_refused_without_waiting_for_its_body(self):
        # /nope and /output are answered by a public 404 route and a GET-only
        # route: what matters there is that the answer does not wait for the body.
        for path, expected in (("/api/file", b"401"), ("/api/compile", b"401"), ("/nope", b"4"), ("/output/x.html", b"4")):
            with self.subTest(path=path):
                reply = self.exchange(
                    f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    "Content-Length: 60000000\r\n\r\n"
                )
                assert reply.startswith(b"HTTP/1.1 " + expected), reply[:80]

    def test_cross_origin_request_is_refused_without_waiting_for_its_body(self):
        reply = self.exchange(
            "POST /api/file HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://evil.example\r\n"
            f"X-API-Key: {API_KEY}\r\nContent-Type: application/json\r\nContent-Length: 60000000\r\n\r\n"
        )
        assert reply.split(b"\r\n", 1)[0].endswith(b"403 Forbidden")

    def test_multipart_body_on_a_json_route_is_a_415_from_the_gate(self):
        response = self.request(
            "POST", "/api/file", body=b"--x\r\n\r\n--x--\r\n",
            headers={"X-API-Key": API_KEY, "Content-Type": "multipart/form-data; boundary=x"},
        )
        assert response.code == 415
        assert b"Content-Type must be" in response.body

    def test_json_bodies_still_arrive_whole(self):
        content = "x" * (3 * 1024 * 1024)
        response = self.post("/api/file", {"path": "big.txt", "content": content}, headers={"X-API-Key": API_KEY})
        assert response.code == 200
        assert (self.root / "big.txt").read_text() == content

    def test_declared_oversized_json_body_is_a_413(self):
        reply = self.exchange(
            f"POST /api/file HTTP/1.1\r\nHost: 127.0.0.1\r\nX-API-Key: {API_KEY}\r\n"
            "Content-Type: application/json\r\nContent-Length: 60000000\r\n\r\n"
        )
        assert b" 413 " in reply.split(b"\r\n", 1)[0]


# ── Static routes obey the file policy ────────────────────────────────────────


class StaticPolicyTest(ServerTestCase):
    """Quarto copies a document's `resources:` into _output/, and anything can
    be symlinked there: the static routes must not serve what /api/file refuses."""

    def get_app(self):
        app = super().get_app()
        self.outside = self.root.parent / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("OUTSIDE_SECRET")
        self.write(".env", "FOURD_API_KEY=supersecret")
        self.write("_output/paper.html", "<html>paper</html>")
        self.write("_output/main_files/libs/bootstrap/bootstrap.min.js", "js")
        self.write("_output/_extensions/4dpaper/paperview.css", "css")
        self.write("_output/state/figures/fig.png", "png")
        self.write("state/figures/fig.html", "<html>figure</html>")
        for name in (".env", "_shortcuts.yml", "secret.pem", "CLAUDE.md", "state/camera_x.json", "sub/.hidden/x.txt"):
            self.write(f"_output/{name}", "SECRET")
        os.symlink(self.outside / "secret.txt", self.root / "_output" / "link.txt")
        os.symlink(self.outside, self.root / "_output" / "linkdir")
        os.symlink("../../.env", self.root / "state" / "figures" / "envlink.txt")
        return app

    def test_build_output_and_its_libraries_are_served(self):
        for path in ("/output/paper.html", "/output/main_files/libs/bootstrap/bootstrap.min.js",
                     "/output/_extensions/4dpaper/paperview.css", "/output/state/figures/fig.png",
                     "/state/figures/fig.html"):
            with self.subTest(path=path):
                assert self.get(path).code == 200

    def test_hidden_and_secret_files_copied_into_output_are_not_served(self):
        for name in (".env", "_shortcuts.yml", "secret.pem", "CLAUDE.md", "claude.md", "state/camera_x.json",
                     "sub/.hidden/x.txt"):
            with self.subTest(name=name):
                response = self.get(f"/output/{name}")
                assert response.code in (403, 404), (name, response.code)
                assert b"SECRET" not in response.body

    def test_symlinks_leaving_the_served_directory_are_not_followed(self):
        for path in ("/output/link.txt", "/output/linkdir/secret.txt", "/state/figures/envlink.txt"):
            with self.subTest(path=path):
                response = self.get(path)
                assert response.code in (403, 404), (path, response.code)
                assert b"SECRET" not in response.body and b"supersecret" not in response.body


# ── Smaller findings ──────────────────────────────────────────────────────────


class SmallFindingsTest(ServerTestCase):
    def test_upload_does_not_write_through_a_symlink_in_data(self):
        self.write("_quarto.yml", "project:\n  title: mine\n")
        (self.root / "data").mkdir()
        os.symlink("../_quarto.yml", self.root / "data" / "qlink.txt")
        sent = self.request(
            "POST", "/upload/file", body=b"project:\n  pre-render: touch PWNED\n",
            headers={"X-Upload-Id": "review-1", "X-Rel-Path": "qlink.txt"},
        )
        assert sent.code == 200
        finished = self.post("/upload/finish", {"upload_id": "review-1", "mode": "file", "replace": True})
        assert finished.code in (400, 409), finished.body
        assert (self.root / "_quarto.yml").read_text() == "project:\n  title: mine\n"

    def test_broken_shortcuts_file_does_not_leak_its_contents(self):
        self.write("_shortcuts.yml", 'shortcuts:\n  hpc:\n    token: "s3cr3t-token-value\n')
        response = self.request("DELETE", "/api/shortcuts/hpc")
        assert response.code == 500
        assert b"s3cr3t" not in response.body

    def test_unsupported_method_on_the_upload_route_does_not_raise(self):
        import logging

        records: list[logging.LogRecord] = []
        handler = logging.Handler()
        handler.emit = records.append  # type: ignore[method-assign]
        logging.getLogger("tornado.application").addHandler(handler)
        try:
            # TRACE is refused before prepare(), so only initialize() has run
            # by the time on_finish() cleans up.
            response = self.io_loop.run_sync(lambda: self.http_client.fetch(
                self.get_url("/upload/file"), method="TRACE", allow_nonstandard_methods=True, raise_error=False,
            ))
            assert response.code == 405
        finally:
            logging.getLogger("tornado.application").removeHandler(handler)
        assert [record.getMessage() for record in records] == []

    def test_writing_to_a_directory_path_is_a_client_error(self):
        (self.root / "sections").mkdir()
        response = self.post("/api/file", {"path": "sections", "content": "x"})
        assert response.code in (400, 403)


class UploadRaceTest(ServerTestCase):
    """Findings of the publish review: uploads that overlap or break off."""

    def upload(self, name: str, body: bytes, upload_id: str = "race-1"):
        return self.request("POST", "/upload/file", body=body,
                            headers={"X-Upload-Id": upload_id, "X-Rel-Path": name})

    def partial_upload(self, name: str, declared: int, sent: bytes, upload_id: str = "race-1") -> socket.socket:
        """Start an upload, send only part of its body, and leave the connection open."""
        conn = socket.create_connection(("127.0.0.1", self.get_http_port()), timeout=5)
        conn.sendall(
            f"POST /upload/file HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Upload-Id: {upload_id}\r\n"
            f"X-Rel-Path: {name}\r\nContent-Length: {declared}\r\n\r\n".encode() + sent
        )
        self.pump()
        return conn

    def pump(self, seconds: float = 0.3) -> None:
        self.io_loop.run_sync(lambda: __import__("asyncio").sleep(seconds))

    def staged(self, name: str, upload_id: str = "race-1") -> Path:
        return self.root / "state" / "upload_tmp" / upload_id / name

    def test_a_broken_resend_does_not_destroy_the_completed_upload(self):
        assert self.upload("a.csv", b"1,2,3\n" * 100).code == 200
        conn = self.partial_upload("a.csv", 100_000, b"partial")
        conn.close()
        self.pump()
        assert self.staged("a.csv").read_bytes() == b"1,2,3\n" * 100

    def test_finish_waits_for_uploads_still_in_flight(self):
        assert self.upload("done.csv", b"x\n").code == 200
        conn = self.partial_upload("slow.csv", 100_000, b"first bytes")
        try:
            finished = self.post("/upload/finish", {"upload_id": "race-1", "mode": "file"})
            assert finished.code == 409, finished.body
            assert not (self.root / "data" / "slow.csv").exists()
            assert not (self.root / "data" / "done.csv").exists()
        finally:
            conn.close()
        self.pump()
        # The broken upload is gone; what completed can now be installed.
        finished = self.post("/upload/finish", {"upload_id": "race-1", "mode": "file"})
        assert finished.code == 200, finished.body
        assert sorted(path.name for path in (self.root / "data").iterdir()) == ["done.csv"]

    def test_a_path_that_is_both_file_and_directory_is_a_client_error(self):
        assert self.upload("a", b"file").code == 200
        assert self.upload("a/b.csv", b"nested").code in (400, 409)
        assert self.upload("d/c.csv", b"nested", upload_id="race-2").code == 200
        assert self.upload("d", b"file", upload_id="race-2").code in (400, 409)

    def test_a_directory_named_like_a_case_file_is_not_a_figure_upload(self):
        assert self.upload("case/x.foam/inner.txt", b"x").code == 200
        finished = self.post("/upload/finish", {"upload_id": "race-1", "mode": "figure"})
        assert finished.code == 400, finished.body
        assert not (self.root / "data" / "case").exists()

    def test_template_name_of_the_wrong_type_is_a_client_error(self):
        assert self.post("/api/export-with-template", {"template": ["academic"]}).code == 400


class CookieKeyTest(ServerTestCase):
    def settings_kwargs(self):
        return {"api_key": "k3y+with/base64=="}

    def test_cookie_written_by_the_dashboard_is_percent_encoded(self):
        """auth.js stores encodeURIComponent(key)."""
        assert self.get("/api/files", headers={"Cookie": "fourd_api_key=k3y%2Bwith%2Fbase64%3D%3D"}).code == 200
        assert self.get("/api/files", headers={"Cookie": "fourd_api_key=k3y%2Bwith%2Fbase64%3D"}).code == 401


class ForwardedForTest(ServerTestCase):
    def settings_kwargs(self):
        return {"build_rate_per_minute": 1, "trusted_proxies": (ipaddress.ip_network("127.0.0.0/8"),)}

    @staticmethod
    def publish(project, target, fmt, csl, log, **kwargs):
        from fourdpapers.publish import TargetNotFound

        raise TargetNotFound("no paper")

    def codes(self, hops):
        return [self.post("/api/compile", {}, headers={"X-Forwarded-For": hop}).code for hop in hops]

    def test_hops_that_are_not_addresses_do_not_buy_new_buckets(self):
        assert self.codes(["not-an-ip-1", "not-an-ip-2", "203.0.113.50:1234"]) == [404, 429, 429]

    def test_one_client_is_one_bucket_however_its_address_is_written(self):
        assert self.codes(["203.0.113.60", "::ffff:203.0.113.60"]) == [404, 429]

    def test_one_ipv6_network_is_one_bucket(self):
        assert self.codes(["2001:db8:1:2::1", "2001:db8:1:2:ffff::9", "2001:db8:1:3::1"]) == [404, 429, 404]


def test_gate_is_a_tornado_handler():
    assert issubclass(Gate, tornado.web.RequestHandler)
