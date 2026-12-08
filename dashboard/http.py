"""The request gate every route passes through, and shared HTTP plumbing.

Order of checks in ``Gate.prepare``: Host allow-list, Origin (state-changing
methods only), API key, Content-Type. They run on the request head: a request
that fails one is answered before any of its body is read, and a handler body
runs only after all four. Handlers never override ``prepare``; per-request
setup goes in ``after_gate`` (``make_app`` enforces this).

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
import re
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import unquote, urlsplit

import tornado.web

from dashboard.settings import Settings
from fourdpapers import workspace

API_KEY_HEADER = "X-API-Key"
API_KEY_COOKIE = "fourd_api_key"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_CORS_HEADERS = "Content-Type, X-API-Key, X-Upload-Id, X-Rel-Path"
_HOST_HEADER = re.compile(r"(?:\[([0-9A-Fa-f:.]+)\]|([^:\[\]\s/@]+))(?::\d{1,5})?")
# How long a client may take to send a request body once its head was accepted.
BODY_TIMEOUT_S = 600.0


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
    """The hostname of a ``Host`` header, without port or IPv6 brackets; empty
    when the header is not ``host``, ``host:port`` or ``[v6]:port``."""
    match = _HOST_HEADER.fullmatch(host_header.strip())
    if match is None:
        return ""
    return match.group(1) or match.group(2)


def client_bucket(address: str) -> str | None:
    """The rate-limit identity of an IP address: IPv4-mapped addresses count as
    their IPv4 form and an IPv6 /64 as one client. ``None`` if not an address."""
    try:
        parsed = ipaddress.ip_address(address.strip())
    except ValueError:
        return None
    if parsed.version == 6:
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network((int(parsed) >> 64 << 64, 64)))
    return str(parsed)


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


@tornado.web.stream_request_body
class Gate(tornado.web.RequestHandler):
    """The security checks, shared by API and static-file handlers.

    Request bodies are streamed, so ``prepare`` (and with it the gate) runs as
    soon as the request head has arrived. A body is kept only up to
    ``max_json_body_bytes``; read it with ``body_bytes()``.
    """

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

    def initialize(self, **kwargs: Any) -> None:
        self._body_chunks: list[bytes] = []
        self._body_size = 0
        self._body_too_large = False
        super().initialize(**kwargs)

    def prepare(self) -> None:
        self.gate()
        connection = self.request.connection
        if hasattr(connection, "set_body_timeout"):
            connection.set_body_timeout(BODY_TIMEOUT_S)
        declared = self.request.headers.get("Content-Length", "")
        if declared.isdigit() and int(declared) > self.max_body_bytes():
            raise self.body_too_large()
        self.after_gate()

    def after_gate(self) -> None:
        """Per-request setup, run once the request has passed the gate."""

    def max_body_bytes(self) -> int:
        return self.cfg.max_json_body_bytes

    def body_too_large(self) -> ApiError:
        return ApiError(413, f"Request body exceeds {self.max_body_bytes() // (1024 * 1024)} MB limit")

    def data_received(self, chunk: bytes) -> None:
        self._body_size += len(chunk)
        if self._body_size > self.max_body_bytes():
            # Read and dropped: the method answers 413 once the client is done sending.
            self._body_too_large = True
            self._body_chunks.clear()
        else:
            self._body_chunks.append(chunk)

    def body_bytes(self) -> bytes:
        """The request body."""
        if self._body_too_large:
            raise self.body_too_large()
        if len(self._body_chunks) > 1:
            self._body_chunks = [b"".join(self._body_chunks)]
        return self._body_chunks[0] if self._body_chunks else b""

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
        # An origin is scheme://host[:port] and nothing else.
        parts = urlsplit(origin)
        if parts.scheme.lower() not in ("http", "https") or parts.path or parts.query or parts.fragment:
            return False
        # The Host header has already passed the allow-list, so an Origin
        # naming the same host and port is this server's own page. The scheme
        # is not compared: behind a TLS proxy the server itself sees http.
        return parts.netloc.lower() == self.request.host.lower()

    def _key_matches(self, expected: str) -> bool:
        provided = (
            self.request.headers.get(API_KEY_HEADER, "")
            # The dashboard stores the key percent-encoded (encodeURIComponent).
            or unquote(self.get_cookie(API_KEY_COOKIE, default="") or "")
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
        own = client_bucket(peer) or peer
        proxies = self.cfg.trusted_proxies
        if not proxies or not _in_networks(peer, proxies):
            return own
        forwarded = [
            hop.strip()
            for hop in self.request.headers.get("X-Forwarded-For", "").split(",")
            if hop.strip()
        ]
        for hop in reversed(forwarded):
            bucket = client_bucket(hop)
            if bucket is None:
                # Not an address: whoever wrote it, it identifies nobody.
                return own
            if not _in_networks(hop, proxies):
                return bucket
        return own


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

    def options(self, *args: str, **kwargs: str) -> None:
        self.set_status(204)

    def json_body(self) -> dict[str, Any]:
        """The request body as a JSON object; an empty body is ``{}``."""
        body = self.body_bytes()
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


class WorkspaceFileHandler(GatedStaticFileHandler):
    """Build output and figure assets: authenticated and never cached, because
    a rebuild replaces them under the same name.

    Quarto copies whatever a document lists as ``resources:`` into the output
    directory, and a symlink can point anywhere, so each file is checked
    against the workspace policy before it is served.
    """

    def validate_absolute_path(self, root: str, absolute_path: str) -> str | None:
        if not workspace.check_served(root, absolute_path):
            raise ApiError(403, "Access denied")
        return super().validate_absolute_path(root, absolute_path)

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
