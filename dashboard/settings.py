"""Server configuration: every environment variable the server reads, in one place.

Handlers receive a ``Settings`` through the application and never consult the
environment themselves. The signing key variables (``FOURD_SIGNING_*``) are
the exception: they are read by ``dashboard.document_signing`` because the
Quarto render hooks sign figures in a separate process.
"""
from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from fourdpapers.project import Project, current_project

APP_ROOT = Path(__file__).resolve().parent.parent
_VERSION_FILE = APP_ROOT / "VERSION"

_TRUTHY = {"1", "true", "yes"}
_MIB = 1024 * 1024

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUTHY


def _text(name: str) -> str | None:
    return os.environ.get(name, "").strip() or None


def _integer(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def _names(name: str) -> frozenset[str]:
    return frozenset(item.strip().lower() for item in os.environ.get(name, "").split(",") if item.strip())


def _networks(name: str) -> tuple[IPNetwork, ...]:
    networks = []
    for item in os.environ.get(name, "").split(","):
        if item.strip():
            try:
                networks.append(ipaddress.ip_network(item.strip(), strict=False))
            except ValueError as exc:
                raise ValueError(f"{name}: {item.strip()!r} is not an IP address or CIDR range") from exc
    return tuple(networks)


def read_version() -> str:
    return _VERSION_FILE.read_text().strip() if _VERSION_FILE.exists() else "unknown"


def is_loopback(address: str) -> bool:
    """True when binding ``address`` is not reachable from another machine.
    The empty address binds every interface."""
    host = (address or "").strip().lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


_PUBLISH_SPEC = re.compile(
    r"(?:\[(?P<v6>[0-9A-Fa-f:.]+)\]|(?P<host>[^:\[\]\s/]+)):\d+(?:-\d+)?:\d+(?:-\d+)?(?:/(?:tcp|udp|sctp))?"
)


def published_host(spec: str) -> str:
    """The host-side address of a Docker ``host:hostPort:containerPort`` spec.

    Empty when the spec names no address (which publishes on every interface)
    or is not a single well-formed spec: only a spec this understands exactly
    may vouch for a loopback publish.
    """
    match = _PUBLISH_SPEC.fullmatch(spec.strip())
    if match is None:
        return ""
    return match.group("v6") or match.group("host")


@dataclass(frozen=True)
class Settings:
    project: Project

    # Network
    bind_address: str = "127.0.0.1"
    port: int = 5006
    api_key: str | None = None
    allow_insecure: bool = False
    # Docker port-publish spec ("127.0.0.1:5006:5006"), passed in by compose.
    publish_spec: str | None = None
    allowed_origin: str | None = None
    allowed_hosts: frozenset[str] = frozenset()
    trusted_proxies: tuple[IPNetwork, ...] = ()

    # Limits
    max_upload_bytes: int = 5 * 1024 * _MIB
    max_json_body_bytes: int = 50 * _MIB
    build_rate_per_minute: int = 5
    chat_rate_per_minute: int = 20
    upload_staging_max_age_s: int = 24 * 3600
    pdf_allow_remote: bool = False
    # How long an upload preview waits for a running build before giving up.
    render_lock_wait_s: float = 15.0

    # AI chat providers
    ollama_url: str = "http://host.docker.internal:11434/api/chat"
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None
    openai_url: str = "https://api.openai.com/v1/chat/completions"
    anthropic_url: str = "https://api.anthropic.com/v1/messages"
    gemini_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    chat_timeout_s: float = 60.0
    expose_agents: bool = False

    # Quick Export development mode
    quick_target: str | None = None
    quick_output: str | None = None

    # Application files
    app_root: Path = APP_ROOT
    static_dir: Path = field(default=APP_ROOT / "dashboard" / "static")
    agents_file: Path = field(default=APP_ROOT / "dashboard" / "agents.yaml")
    version: str = field(default_factory=read_version)

    @classmethod
    def from_env(cls, **overrides) -> Settings:
        values = dict(
            project=Project(current_project().root.resolve()),
            bind_address=_text("FOURD_BIND_ADDRESS") or "127.0.0.1",
            port=_integer("PORT", 5006),
            api_key=_text("FOURD_API_KEY"),
            allow_insecure=_flag("FOURD_ALLOW_INSECURE"),
            publish_spec=_text("FOURD_PUBLISH"),
            allowed_origin=(_text("FOURD_ALLOWED_ORIGIN") or "").rstrip("/") or None,
            allowed_hosts=_names("FOURD_ALLOWED_HOSTS"),
            trusted_proxies=_networks("FOURD_TRUSTED_PROXIES"),
            max_upload_bytes=_integer("FOURD_MAX_UPLOAD_MB", 5 * 1024) * _MIB,
            build_rate_per_minute=_integer("FOURD_BUILD_RATE_PER_MINUTE", 5),
            chat_rate_per_minute=_integer("FOURD_CHAT_RATE_PER_MINUTE", 20),
            pdf_allow_remote=_flag("FOURD_PDF_ALLOW_REMOTE"),
            ollama_url=_text("OLLAMA_URL") or cls.ollama_url,
            openai_api_key=_text("OPENAI_API_KEY"),
            anthropic_api_key=_text("ANTHROPIC_API_KEY"),
            gemini_api_key=_text("GEMINI_API_KEY"),
            expose_agents=_flag("FOURD_EXPOSE_AGENTS"),
            quick_target=_text("FOURD_QUICK_TARGET"),
            quick_output=_text("FOURD_QUICK_OUTPUT"),
        )
        values.update(overrides)
        return cls(**values)

    @property
    def allowed_origin_host(self) -> str | None:
        if not self.allowed_origin:
            return None
        return (urlsplit(self.allowed_origin).hostname or "").lower() or None

    def host_is_allowed(self, hostname: str) -> bool:
        """Is ``hostname`` (the Host header without its port) one this server answers to?

        A DNS-rebinding page reaches the server under the attacker's own domain
        name, so only names known to be ours are accepted. IP literals are
        always accepted: rebinding cannot make a browser send one.
        """
        name = hostname.strip().lower().rstrip(".")
        if not name:
            return False
        if name == "localhost" or name.endswith(".localhost"):
            return True
        try:
            ipaddress.ip_address(name)
            return True
        except ValueError:
            pass
        if name == self.bind_address.strip().lower():
            return True
        return name in self.allowed_hosts or name == self.allowed_origin_host

    def proxy_settings(self) -> list[str]:
        """Names of the settings that say this server is served through a proxy
        or under a name other machines use."""
        names = []
        if self.allowed_origin and not is_loopback(self.allowed_origin_host or ""):
            names.append("FOURD_ALLOWED_ORIGIN")
        if any(not is_loopback(host) and not host.endswith(".localhost") for host in self.allowed_hosts):
            names.append("FOURD_ALLOWED_HOSTS")
        if self.trusted_proxies:
            names.append("FOURD_TRUSTED_PROXIES")
        return names

    def startup_report(self) -> tuple[str, str]:
        """``(level, message)`` for the auth configuration: ``ok``, ``warn`` or ``refuse``.

        With no API key every endpoint is open, which is acceptable only when
        nothing but this machine can connect.
        """
        if self.api_key is not None:
            return ("ok", "")
        if self.allow_insecure:
            return (
                "warn",
                "WARNING: FOURD_API_KEY is not set and the server is bound to "
                f"{self.bind_address or 'all interfaces'}. Anyone who can reach this address can "
                "read and write the workspace and run code through it. Continuing because "
                "FOURD_ALLOW_INSECURE is set.",
            )
        proxied = self.proxy_settings()
        if proxied:
            # A loopback bind or publish says nothing once a proxy forwards to it.
            return (
                "refuse",
                "REFUSING TO START: FOURD_API_KEY is not set, and "
                f"{', '.join(proxied)} configure{'s' if len(proxied) == 1 else ''} this server to be "
                "reached through a proxy or under a public name. Every route would be open to "
                "whoever can reach that proxy.\n"
                "  Fix one of:\n"
                "    - set FOURD_API_KEY to a long random secret (recommended), or\n"
                f"    - unset {', '.join(proxied)}, or\n"
                "    - set FOURD_ALLOW_INSECURE=1 to run unauthenticated anyway.",
            )
        if is_loopback(self.bind_address):
            return (
                "warn",
                "WARNING: FOURD_API_KEY is not set; the dashboard is UNAUTHENTICATED. "
                f"It is bound to loopback ({self.bind_address}) so only this machine can reach it.",
            )
        if self.publish_spec and is_loopback(published_host(self.publish_spec)):
            return (
                "warn",
                "WARNING: FOURD_API_KEY is not set; the dashboard is UNAUTHENTICATED. "
                f"Its port is published on loopback only ({self.publish_spec}).",
            )
        return (
            "refuse",
            "REFUSING TO START: FOURD_API_KEY is not set and the server would be reachable from "
            f"the network (bind {self.bind_address or 'all interfaces'}"
            + (f", published as {self.publish_spec}" if self.publish_spec else "")
            + "), exposing file access, compile and upload without authentication.\n"
            "  Fix one of:\n"
            "    - set FOURD_API_KEY to a long random secret (recommended), or\n"
            "    - bind or publish on 127.0.0.1 only, or\n"
            "    - set FOURD_ALLOW_INSECURE=1 to run unauthenticated anyway.",
        )
