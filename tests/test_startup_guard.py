"""Settings from the environment, and the guard that refuses an exposed, keyless server."""
from __future__ import annotations

import ipaddress

import pytest

from dashboard.settings import Settings, is_loopback, published_host
from fourdpapers.project import Project

_ENV_NAMES = (
    "PROJECT_ROOT", "QUARTO_PROJECT_DIR", "PORT", "FOURD_BIND_ADDRESS", "FOURD_API_KEY",
    "FOURD_ALLOW_INSECURE", "FOURD_PUBLISH", "FOURD_ALLOWED_ORIGIN", "FOURD_ALLOWED_HOSTS",
    "FOURD_TRUSTED_PROXIES", "FOURD_MAX_UPLOAD_MB", "FOURD_BUILD_RATE_PER_MINUTE",
    "FOURD_CHAT_RATE_PER_MINUTE", "FOURD_PDF_ALLOW_REMOTE", "OLLAMA_URL", "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "FOURD_EXPOSE_AGENTS", "FOURD_QUICK_TARGET",
    "FOURD_QUICK_OUTPUT",
)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return monkeypatch


def settings(**kwargs) -> Settings:
    return Settings(project=Project("/nonexistent"), **kwargs)


def test_defaults_are_loopback_keyless_and_start(clean_env, tmp_path):
    cfg = Settings.from_env()
    assert cfg.bind_address == "127.0.0.1"
    assert cfg.port == 5006
    assert cfg.api_key is None
    assert cfg.allowed_origin is None
    assert cfg.project.root == tmp_path.resolve()
    assert cfg.max_upload_bytes == 5 * 1024**3
    assert cfg.startup_report()[0] == "warn"


def test_every_variable_is_read(clean_env, tmp_path):
    values = {
        "PROJECT_ROOT": str(tmp_path), "PORT": "8123", "FOURD_BIND_ADDRESS": "0.0.0.0",
        "FOURD_API_KEY": " s3cret ", "FOURD_ALLOW_INSECURE": "yes",
        "FOURD_PUBLISH": "127.0.0.1:5006:5006",
        "FOURD_ALLOWED_ORIGIN": "https://paper.example.com/",
        "FOURD_ALLOWED_HOSTS": "Lab.Example, ws.local",
        "FOURD_TRUSTED_PROXIES": "172.16.0.0/12, 10.1.2.3",
        "FOURD_MAX_UPLOAD_MB": "64", "FOURD_BUILD_RATE_PER_MINUTE": "9",
        "FOURD_CHAT_RATE_PER_MINUTE": "7", "FOURD_PDF_ALLOW_REMOTE": "1",
        "OLLAMA_URL": "http://ollama:11434/api/chat", "OPENAI_API_KEY": "o", "ANTHROPIC_API_KEY": "a",
        "GEMINI_API_KEY": "g", "FOURD_EXPOSE_AGENTS": "1",
        "FOURD_QUICK_TARGET": "/workspace/source/x.vtu", "FOURD_QUICK_OUTPUT": "/quick-output",
    }
    for name, value in values.items():
        clean_env.setenv(name, value)
    cfg = Settings.from_env()
    assert cfg.project.root == tmp_path.resolve()
    assert (cfg.port, cfg.bind_address, cfg.api_key) == (8123, "0.0.0.0", "s3cret")
    assert cfg.allow_insecure is True and cfg.publish_spec == "127.0.0.1:5006:5006"
    assert cfg.allowed_origin == "https://paper.example.com"
    assert cfg.allowed_hosts == {"lab.example", "ws.local"}
    assert cfg.trusted_proxies == (ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("10.1.2.3/32"))
    assert cfg.max_upload_bytes == 64 * 1024 * 1024
    assert (cfg.build_rate_per_minute, cfg.chat_rate_per_minute) == (9, 7)
    assert cfg.pdf_allow_remote is True and cfg.expose_agents is True
    assert cfg.ollama_url == "http://ollama:11434/api/chat"
    assert (cfg.openai_api_key, cfg.anthropic_api_key, cfg.gemini_api_key) == ("o", "a", "g")
    assert (cfg.quick_target, cfg.quick_output) == ("/workspace/source/x.vtu", "/quick-output")


@pytest.mark.parametrize("name,value", [
    ("PORT", "http"), ("FOURD_MAX_UPLOAD_MB", "-1"), ("FOURD_MAX_UPLOAD_MB", "0"),
    ("FOURD_TRUSTED_PROXIES", "not-an-ip"),
])
def test_invalid_values_are_reported_by_name(clean_env, name, value):
    clean_env.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        Settings.from_env()


def test_a_key_is_always_enough():
    for bind in ("0.0.0.0", "", "127.0.0.1", "192.168.1.5"):
        assert settings(api_key="s3cret", bind_address=bind).startup_report() == ("ok", "")


@pytest.mark.parametrize("bind", ["127.0.0.1", "localhost", "::1", "127.0.0.53"])
def test_keyless_on_loopback_warns(bind):
    level, message = settings(bind_address=bind).startup_report()
    assert level == "warn" and "UNAUTHENTICATED" in message


@pytest.mark.parametrize("bind", ["0.0.0.0", "", "::", "192.168.1.5", "example.com"])
def test_keyless_on_the_network_is_refused(bind):
    level, message = settings(bind_address=bind).startup_report()
    assert level == "refuse"
    assert "FOURD_API_KEY" in message


@pytest.mark.parametrize("spec", ["127.0.0.1:5006:5006", "localhost:8080:5006", "[::1]:5006:5006"])
def test_keyless_container_with_a_loopback_publish_warns(spec):
    """docker compose up with no configuration."""
    level, message = settings(bind_address="0.0.0.0", publish_spec=spec).startup_report()
    assert level == "warn" and spec in message


@pytest.mark.parametrize("spec", ["5006:5006", "0.0.0.0:5006:5006", "192.168.1.5:5006:5006", "5006", "[::]:5006:5006"])
def test_keyless_container_published_to_the_network_is_refused(spec):
    assert settings(bind_address="0.0.0.0", publish_spec=spec).startup_report()[0] == "refuse"


def test_explicit_insecure_override_warns_loudly():
    level, message = settings(bind_address="0.0.0.0", allow_insecure=True).startup_report()
    assert level == "warn" and "run code" in message


def test_published_host_and_is_loopback():
    assert published_host("127.0.0.1:5006:5006") == "127.0.0.1"
    assert published_host("5006:5006") == ""
    assert published_host("[::1]:5006:5006") == "::1"
    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1")
    assert not is_loopback("") and not is_loopback("8.8.8.8") and not is_loopback("0.0.0.0")
