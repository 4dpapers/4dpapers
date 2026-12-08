"""The request gate every route passes through, and shared HTTP plumbing.

Order of checks in ``Gate.prepare``: Host allow-list, Origin (state-changing
methods only), API key, Content-Type. A handler body runs only after all four.

Threat model. Without an API key the server trusts whoever can connect, so it
binds loopback by default. A browser on the same machine can still be pointed
at it by any web page; the Host and Origin checks are what stop such a page
from reading the workspace (DNS rebinding) or changing it (cross-site POST).
Requests with no ``Origin`` header come from non-browser clients (curl,
scripts, agents) and are the supported API path.

With an API key, holders of the key are fully trusted: they can write ``.qmd``
files and render them, and rendering executes code (cells, filters, hooks).
The key is a shell-equivalent credential.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import urlsplit

import tornado.web

from dashboard.settings import Settings

API_KEY_HEADER = "X-API-Key"
API_KEY_COOKIE = "fourd_api_key"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_CORS_HEADERS = "Content-Type, X-API-Key, X-Upload-Id, X-Rel-Path"


class ApiError(tornado.web.HTTPError):
    """An error reported to the client as ``{"error": message, **extra}``."""

    def __init__(
        self, status: int, message: str, *, headers: dict[str, str] | None = None, **extra: Any
    ) -> None:
        super().__init__(status)
        self.message = message
        self.headers = headers or {}
        self.extra = extra


def split_host(host_header: str) -> str:
    """The hostname of a ``Host`` header, without port or IPv6 brackets."""
    host = host_header.strip()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if ":" in host else host


class RateLimiter:
    """Sliding-window limit per client, with a bounded number of tracked clients."""

    def __init__(self, max_events: int, *, window_s: float = 60.0, max_clients: int = 1024) -> None:
        self.max_events = max_events
        self.window_s = window_s
        self.max_clients = max_clients
        self._events: OrderedDict[str, list[float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._events)

    def retry_after(self, client: str, now: float | None = None) -> float:
        """Record one event for ``client``. Returns 0 when allowed, otherwise
        the number of seconds until the client may try again."""
        now = time.monotonic() if now is None else now
        recent = [stamp for stamp in self._events.pop(client, []) if now - stamp < self.window_s]
        if len(recent) >= self.max_events:
            self._events[client] = recent
            return max(self.window_s - (now - recent[0]), 1.0)
        recent.append(now)
        self._events[client] = recent
        while len(self._events) > self.max_clients:
            self._events.popitem(last=False)
        return 0.0


class Gate(tornado.web.RequestHandler):
    """The security checks, shared by API and static-file handlers."""

    #: Whether the route needs the API key when one is configured.
    requires_auth = True
    #: Media types a state-changing request body may have; ``None`` accepts any.
    body_types: tuple[str, ...] | None = ("application/json",)

    @property
    def cfg(self) -> Settings:
        return self.application.settings["fourd"]

    @property
    def services(self):
        return self.application.settings["services"]

    def gate_headers(self) -> None:
        self.set_header("X-Content-Type-Options", "nosniff")
        # The dashboard frames its own previews; no other site may frame it.
        self.set_header("X-Frame-Options", "SAMEORIGIN")
        origin = self.request.headers.get("Origin")
        allowed = self.cfg.allowed_origin
        if origin and allowed and origin.rstrip("/") == allowed:
            self.set_header("Access-Control-Allow-Origin", allowed)
            self.set_header("Access-Control-Allow-Headers", _CORS_HEADERS)
            self.set_header("Access-Control-Allow-Methods", "GET, HEAD, POST, DELETE, OPTIONS")
            self.set_header("Vary", "Origin")

    def gate(self) -> None:
        request = self.request
        cfg = self.cfg

        if not cfg.host_is_allowed(split_host(request.host)):
            raise ApiError(
                403,
                "Host not allowed. Add this hostname to FOURD_ALLOWED_HOSTS to serve the dashboard under it.",
            )
        if request.method == "OPTIONS":
            return
        if request.method not in SAFE_METHODS and not self._same_origin():
            raise ApiError(403, "Cross-origin request refused")
        if self.requires_auth and cfg.api_key is not None and not self._key_matches(cfg.api_key):
            raise ApiError(401, "Unauthorized: missing or invalid X-API-Key")
        if request.method not in SAFE_METHODS and self.body_types is not None:
            self._require_body_type()

    def _same_origin(self) -> bool:
        headers = self.request.headers
        origin = headers.get("Origin")
        if origin is None:
            # Browsers attach Origin to every cross-origin state-changing
            # request; Sec-Fetch-Site covers the rare case one is stripped.
            return headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")
        if self.cfg.allowed_origin and origin.rstrip("/") == self.cfg.allowed_origin:
            return True
        # The Host header has already passed the allow-list, so an Origin
        # naming the same host and port is this server's own page. The scheme
        # is not compared: behind a TLS proxy the server itself sees http.
        return urlsplit(origin).netloc.lower() == self.request.host.lower()

    def _key_matches(self, expected: str) -> bool:
        provided = (
            self.request.headers.get(API_KEY_HEADER, "")
            or self.get_cookie(API_KEY_COOKIE, default="")
            or ""
        )
        return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))

    def _require_body_type(self) -> None:
        headers = self.request.headers
        has_body = headers.get("Content-Length", "0") not in ("", "0") or "Transfer-Encoding" in headers
        if not has_body:
            return
        media_type = headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if media_type not in (self.body_types or ()):
            raise ApiError(415, f"Content-Type must be {' or '.join(self.body_types or ())}")

    def write_error(self, status_code: int, **kwargs: Any) -> None:
        payload: dict[str, Any] = {"error": self._reason}
        exc_info = kwargs.get("exc_info")
        if exc_info is not None:
            error = exc_info[1]
            if isinstance(error, ApiError):
                payload = {"error": error.message, **error.extra}
                for name, value in error.headers.items():
                    self.set_header(name, value)
            elif not isinstance(error, tornado.web.HTTPError):
                payload = {"error": "Internal server error"}
        self.set_header("Content-Type", "application/json")
        self.finish(payload)

    def client_ip(self) -> str:
        """The client address for rate limiting.

        ``X-Forwarded-For`` is honoured only when the socket peer is a proxy
        listed in FOURD_TRUSTED_PROXIES; otherwise any client could pick its
        own rate-limit bucket.
        """
        peer = self.request.remote_ip
        proxies = self.cfg.trusted_proxies
        if not proxies or not _in_networks(peer, proxies):
            return peer
        forwarded = [
            hop.strip()
            for hop in self.request.headers.get("X-Forwarded-For", "").split(",")
            if hop.strip()
        ]
        for hop in reversed(forwarded):
            if not _in_networks(hop, proxies):
                return hop
        return peer


def _in_networks(address: str, networks) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(parsed in network for network in networks)


class ApiHandler(Gate):
    """Base class of every API route: gate, JSON helpers, JSON errors."""

    def set_default_headers(self) -> None:
        self.gate_headers()
        self.set_header("Content-Type", "application/json")
        self.set_header("Cache-Control", "no-store")

    def prepare(self) -> None:
        self.gate()

    def options(self, *args: str, **kwargs: str) -> None:
        self.set_status(204)

    def json_body(self) -> dict[str, Any]:
        """The request body as a JSON object; an empty body is ``{}``."""
        body = self.request.body
        if len(body) > self.cfg.max_json_body_bytes:
            raise ApiError(413, f"Request body exceeds {self.cfg.max_json_body_bytes // (1024 * 1024)} MB limit")
        if not body:
            return {}
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ApiError(400, f"Invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "Request body must be a JSON object")
        return data

    def rate_limit(self, limiter: RateLimiter) -> None:
        wait = limiter.retry_after(self.client_ip())
        if wait:
            raise ApiError(
                429,
                "Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(int(wait) + 1)},
            )


class GatedStaticFileHandler(Gate, tornado.web.StaticFileHandler):
    """Static files behind the same gate as the API."""

    def set_default_headers(self) -> None:
        self.gate_headers()

    def prepare(self) -> None:
        self.gate()


class WorkspaceFileHandler(GatedStaticFileHandler):
    """Build output and figure assets: authenticated and never cached, because
    a rebuild replaces them under the same name."""

    def set_extra_headers(self, path: str) -> None:
        self.set_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")


class PublicAssetHandler(GatedStaticFileHandler):
    """The dashboard's own HTML, JS and CSS. Not secret, so the login page can
    load before the user has entered a key."""

    requires_auth = False


class IndexHandler(PublicAssetHandler):
    def set_extra_headers(self, path: str) -> None:
        # The page names its scripts and stylesheets by content stamp; it must
        # be revalidated or a browser keeps loading the assets of an old build.
        self.set_header("Cache-Control", "no-cache")

    def get(self, path: str = "", include_body: bool = True):
        return super().get("index.html", include_body)

    def head(self, path: str = ""):
        return self.get(include_body=False)


class DenyHandler(ApiHandler):
    """Runtime state other than figure assets is never served."""

    def get(self, path: str) -> None:
        raise ApiError(403, "Access denied")

    def head(self, path: str) -> None:
        raise ApiError(403, "Access denied")
