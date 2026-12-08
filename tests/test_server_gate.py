"""The request gate: Host allow-list, Origin, API key and Content-Type on every route."""
from __future__ import annotations

import re

import pytest

from dashboard.http import RateLimiter, split_host
from dashboard.server import route_table
from dashboard.settings import Settings
from fourdpapers.project import Project
from fourdpapers.publish import TargetNotFound
from tests.test_server_support import API_KEY, ServerTestCase

_SETTINGS = Settings(project=Project("/nonexistent"))
ROUTE_TABLE = route_table(_SETTINGS)
STATE_CHANGING = [(method, pattern) for method, pattern, _ in ROUTE_TABLE if method not in ("GET", "HEAD")]
KEY_ROUTES = [(method, pattern) for method, pattern, auth in ROUTE_TABLE if auth == "key"]


def concrete(pattern: str) -> str:
    """A URL matching a route pattern."""
    return re.sub(r"\([^)]*\)", "probe", pattern)


def test_route_table_snapshot():
    """The whole HTTP surface. A route added or removed must be changed here on purpose."""
    assert ROUTE_TABLE == [
        ("GET", "/", "public"),
        ("HEAD", "/", "public"),
        ("GET", "/assets/(.*)", "public"),
        ("HEAD", "/assets/(.*)", "public"),
        ("GET", "/api/files", "key"),
        ("GET", "/api/file", "key"),
        ("POST", "/api/file", "key"),
        ("POST", "/camera/([^/]+)", "key"),
        ("GET", "/camera-lock/([^/]+)", "key"),
        ("POST", "/camera-lock/([^/]+)", "key"),
        ("GET", "/field/([^/]+)", "key"),
        ("POST", "/field/([^/]+)", "key"),
        ("POST", "/api/compile", "key"),
        ("GET", "/api/compile/status", "key"),
        ("POST", "/api/export", "key"),
        ("POST", "/api/export-with-template", "key"),
        ("GET", "/api/export-templates", "key"),
        ("GET", "/api/health", "public"),
        ("POST", "/upload/file", "key"),
        ("POST", "/upload/finish", "key"),
        ("GET", "/api/providers", "key"),
        ("GET", "/api/agents", "key"),
        ("POST", "/api/ai/chat", "key"),
        ("GET", "/api/shortcuts", "key"),
        ("POST", "/api/shortcuts", "key"),
        ("DELETE", "/api/shortcuts/([a-z_][a-z0-9_]*)", "key"),
        ("POST", "/api/verify", "key"),
        ("GET", "/state/figures/(.*)", "key"),
        ("HEAD", "/state/figures/(.*)", "key"),
        ("GET", "/state/(.*)", "key"),
        ("HEAD", "/state/(.*)", "key"),
        ("GET", "/output/(.*)", "key"),
        ("HEAD", "/output/(.*)", "key"),
    ]


def test_there_are_state_changing_routes_to_check():
    assert len(STATE_CHANGING) >= 10


class NoKeyGateTest(ServerTestCase):
    """No API key: the quick-start configuration, where the gate is the only defence."""

    def own_origin(self) -> str:
        return f"http://127.0.0.1:{self.get_http_port()}"

    def send(self, method, pattern, headers):
        return self.request(method, concrete(pattern), headers=headers, body=b"" if method == "POST" else None)

    def test_cross_origin_state_changing_requests_are_refused_on_every_route(self):
        for method, pattern in STATE_CHANGING:
            with self.subTest(method=method, route=pattern):
                response = self.send(method, pattern, {"Origin": "http://evil.example"})
                assert response.code == 403, (method, pattern, response.code)
                assert self.data(response) == {"error": "Cross-origin request refused"}

    def test_null_origin_is_refused_on_every_route(self):
        for method, pattern in STATE_CHANGING:
            with self.subTest(method=method, route=pattern):
                assert self.send(method, pattern, {"Origin": "null"}).code == 403

    def test_cross_site_fetch_metadata_without_origin_is_refused_on_every_route(self):
        for method, pattern in STATE_CHANGING:
            with self.subTest(method=method, route=pattern):
                assert self.send(method, pattern, {"Sec-Fetch-Site": "cross-site"}).code == 403

    def test_same_origin_requests_pass_the_gate_on_every_route(self):
        for method, pattern in STATE_CHANGING:
            with self.subTest(method=method, route=pattern):
                response = self.send(method, pattern, {"Origin": self.own_origin()})
                assert response.code != 403, (method, pattern, response.body)

    def test_requests_without_origin_pass_the_gate_on_every_route(self):
        """curl, scripts and agents send no Origin header."""
        for method, pattern in STATE_CHANGING:
            with self.subTest(method=method, route=pattern):
                response = self.send(method, pattern, {})
                assert response.code != 403, (method, pattern, response.body)

    def test_unknown_host_is_refused_on_every_route(self):
        """DNS rebinding: the browser reaches us under the attacker's domain."""
        for method, pattern, _ in ROUTE_TABLE:
            with self.subTest(method=method, route=pattern):
                response = self.send(method, pattern, {"Host": "evil.example:5006"})
                assert response.code == 403, (method, pattern, response.code)

    def test_rebinding_origin_matching_its_own_host_is_still_refused(self):
        response = self.post(
            "/api/file",
            {"path": "x.qmd", "content": "pwned"},
            headers={"Host": "evil.example:5006", "Origin": "http://evil.example:5006"},
        )
        assert response.code == 403
        assert not (self.root / "x.qmd").exists()

    def test_loopback_names_and_ip_literals_are_accepted_hosts(self):
        for host in ("localhost:5006", "LOCALHOST", "paper.localhost:5006", "127.0.0.1:9", "[::1]:5006", "192.168.1.20:5006"):
            with self.subTest(host=host):
                assert self.get("/api/files", headers={"Host": host}).code == 200

    def test_unknown_paths_are_gated_too(self):
        assert self.get("/nope").code == 404
        assert self.get("/nope", headers={"Host": "evil.example"}).code == 403

    def test_json_routes_refuse_other_content_types(self):
        """text/plain is what a cross-site form or no-preflight fetch can send."""
        for content_type in ("text/plain", "application/x-www-form-urlencoded", ""):
            with self.subTest(content_type=content_type):
                response = self.request(
                    "POST",
                    "/api/file",
                    body='{"path": "x.qmd", "content": "pwned"}',
                    headers={"Content-Type": content_type},
                )
                assert response.code == 415
        assert not (self.root / "x.qmd").exists()

    def test_json_content_type_with_charset_is_accepted(self):
        response = self.request(
            "POST",
            "/api/file",
            body='{"path": "x.qmd", "content": "ok"}',
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        assert response.code == 200
        assert (self.root / "x.qmd").read_text() == "ok"

    def test_the_audited_cross_origin_compile_attack_writes_nothing(self):
        """One POST used to drop a _quarto.yml with a pre-render command and run it."""
        response = self.request(
            "POST",
            "/api/compile",
            body='{"files": {"_quarto.yml": "project:\\n  pre-render: touch pwned\\n"}}',
            headers={"Origin": "http://evil.example", "Content-Type": "text/plain", "Host": "localhost:5006"},
        )
        assert response.code == 403
        assert not (self.root / "_quarto.yml").exists()

    def test_responses_forbid_content_sniffing_and_foreign_framing(self):
        for path in ("/api/files", "/", "/assets/js/auth.js", "/nope"):
            with self.subTest(path=path):
                headers = self.get(path).headers
                assert headers["X-Content-Type-Options"] == "nosniff"
                assert headers["X-Frame-Options"] == "SAMEORIGIN"

    def test_no_cors_grant_for_other_origins(self):
        response = self.request("OPTIONS", "/api/file", headers={
            "Origin": "http://evil.example", "Access-Control-Request-Method": "POST",
        })
        assert "Access-Control-Allow-Origin" not in response.headers


class AllowedOriginGateTest(ServerTestCase):
    def settings_kwargs(self):
        return {"allowed_origin": "https://paper.example.com", "allowed_hosts": frozenset({"alias.example.org"})}

    def test_configured_origin_may_change_state_and_gets_cors_headers(self):
        response = self.post(
            "/api/file", {"path": "x.qmd", "content": "ok"}, headers={"Origin": "https://paper.example.com"}
        )
        assert response.code == 200
        assert response.headers["Access-Control-Allow-Origin"] == "https://paper.example.com"

    def test_host_of_the_allowed_origin_and_extra_hosts_are_accepted(self):
        assert self.get("/api/files", headers={"Host": "paper.example.com"}).code == 200
        assert self.get("/api/files", headers={"Host": "alias.example.org:8443"}).code == 200
        assert self.get("/api/files", headers={"Host": "other.example.com"}).code == 403

    def test_page_served_through_tls_proxy_is_same_origin(self):
        """Behind Caddy the browser's Origin is https://<host> while we see plain http."""
        response = self.post(
            "/api/file",
            {"path": "y.qmd", "content": "ok"},
            headers={"Host": "alias.example.org", "Origin": "https://alias.example.org"},
        )
        assert response.code == 200


class KeyGateTest(ServerTestCase):
    def settings_kwargs(self):
        return {"api_key": API_KEY}

    def send(self, method, pattern, headers):
        return self.request(method, concrete(pattern), headers=headers, body=b"" if method == "POST" else None)

    def test_every_key_route_returns_401_without_the_key(self):
        for method, pattern in KEY_ROUTES:
            with self.subTest(method=method, route=pattern):
                assert self.send(method, pattern, {}).code == 401

    def test_every_key_route_returns_401_with_a_wrong_key(self):
        for method, pattern in KEY_ROUTES:
            with self.subTest(method=method, route=pattern):
                assert self.send(method, pattern, {"X-API-Key": API_KEY + "x"}).code == 401
                assert self.send(method, pattern, {"X-API-Key": API_KEY[:-1]}).code == 401

    def test_every_key_route_accepts_the_key_as_header_or_cookie(self):
        for method, pattern in KEY_ROUTES:
            with self.subTest(method=method, route=pattern):
                assert self.send(method, pattern, {"X-API-Key": API_KEY}).code != 401
                assert self.send(method, pattern, {"Cookie": f"fourd_api_key={API_KEY}"}).code != 401

    def test_a_valid_key_does_not_excuse_a_cross_origin_request(self):
        response = self.post(
            "/api/file",
            {"path": "x.qmd", "content": "pwned"},
            headers={"X-API-Key": API_KEY, "Origin": "http://evil.example"},
        )
        assert response.code == 403

    def test_public_routes_need_no_key(self):
        assert self.get("/").code == 200
        assert self.get("/assets/js/auth.js").code == 200
        assert self.get("/api/health").code in (200, 503)

    def test_non_ascii_key_attempt_is_rejected_not_crashed(self):
        assert self.get("/api/files", headers={"Cookie": "fourd_api_key=é"}).code == 401


def no_paper(project, target, fmt, csl, log, **kwargs):
    raise TargetNotFound("no paper")


class RateLimitTest(ServerTestCase):
    def settings_kwargs(self):
        return {"build_rate_per_minute": 2}

    publish = staticmethod(no_paper)

    def test_spoofed_forwarded_for_does_not_buy_a_new_bucket(self):
        codes = [
            self.post("/api/compile", {}, headers={"X-Forwarded-For": f"10.0.0.{index}"}).code
            for index in range(4)
        ]
        assert codes == [404, 404, 429, 429]

    def test_rate_limited_response_says_when_to_retry(self):
        for _ in range(2):
            self.post("/api/compile", {})
        response = self.post("/api/compile", {})
        assert response.code == 429
        assert int(response.headers["Retry-After"]) >= 1


class TrustedProxyRateLimitTest(ServerTestCase):
    def settings_kwargs(self):
        import ipaddress

        return {"build_rate_per_minute": 1, "trusted_proxies": (ipaddress.ip_network("127.0.0.0/8"),)}

    publish = staticmethod(no_paper)

    def test_forwarded_for_is_used_when_the_peer_is_a_trusted_proxy(self):
        first = self.post("/api/compile", {}, headers={"X-Forwarded-For": "203.0.113.5"})
        second = self.post("/api/compile", {}, headers={"X-Forwarded-For": "203.0.113.6"})
        repeat = self.post("/api/compile", {}, headers={"X-Forwarded-For": "203.0.113.5"})
        assert (first.code, second.code, repeat.code) == (404, 404, 429)

    def test_client_cannot_prepend_a_fake_hop(self):
        """Only the hop the trusted proxy appended counts."""
        first = self.post("/api/compile", {}, headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.9"})
        second = self.post("/api/compile", {}, headers={"X-Forwarded-For": "2.2.2.2, 203.0.113.9"})
        assert (first.code, second.code) == (404, 429)


def test_rate_limiter_table_is_bounded():
    limiter = RateLimiter(5, max_clients=100)
    for index in range(10_000):
        assert limiter.retry_after(f"client-{index}", now=float(index) / 1000) == 0
    assert len(limiter) == 100


def test_rate_limiter_window_slides():
    limiter = RateLimiter(2, window_s=60)
    assert limiter.retry_after("a", now=0) == 0
    assert limiter.retry_after("a", now=1) == 0
    assert limiter.retry_after("a", now=2) > 0
    assert limiter.retry_after("b", now=2) == 0
    assert limiter.retry_after("a", now=61) == 0


@pytest.mark.parametrize("header,expected", [
    ("localhost:5006", "localhost"),
    ("localhost", "localhost"),
    ("[::1]:5006", "::1"),
    ("[::1]", "::1"),
    ("192.168.1.2:80", "192.168.1.2"),
])
def test_split_host(header, expected):
    assert split_host(header) == expected
