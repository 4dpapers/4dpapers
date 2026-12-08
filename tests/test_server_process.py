"""The real process: ``python serve.py`` against a temporary workspace."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

_REPO = Path(__file__).parent.parent
_STRIPPED = (
    "FOURD_API_KEY", "FOURD_ALLOW_INSECURE", "FOURD_BIND_ADDRESS", "FOURD_PUBLISH",
    "FOURD_ALLOWED_ORIGIN", "FOURD_ALLOWED_HOSTS", "FOURD_QUICK_TARGET", "PROJECT_ROOT",
    "QUARTO_PROJECT_DIR", "PORT",
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _environment(**extra: str) -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name not in _STRIPPED}
    env.update(extra)
    return env


def _fetch(url: str, **kwargs):
    request = urllib.request.Request(url, **kwargs)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


@pytest.fixture
def server(tmp_path):
    """Start ``serve.py`` the way the README says, from an unrelated directory."""
    workspace = tmp_path / "paper"
    workspace.mkdir()
    (workspace / "main.qmd").write_text("# hi\n", encoding="utf-8")
    port = _free_port()
    process = subprocess.Popen(
        [sys.executable, str(_REPO / "serve.py"), "--port", str(port), "--workspace", str(workspace)],
        cwd=tmp_path,
        env=_environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while True:
        if process.poll() is not None:
            pytest.fail(f"server exited early ({process.returncode}):\n{process.stdout.read()}")
        try:
            _fetch(base + "/api/health")
            break
        except OSError:
            if time.monotonic() > deadline:
                process.kill()
                pytest.fail("server did not start listening")
            time.sleep(0.1)
    yield base, workspace, process, port
    if process.poll() is None:
        process.kill()
        process.wait(timeout=10)


def test_default_start_works_and_is_loopback_only(server):
    base, workspace, process, port = server

    status, body = _fetch(base + "/api/health")
    health = json.loads(body)
    assert health["state_dir"] == {"exists": True, "writable": True}
    assert health["output_dir"] == {"exists": True, "writable": True}
    assert status == (200 if health["quarto"]["available"] else 503)

    status, body = _fetch(base + "/")
    assert status == 200 and b"<html" in body.lower()
    status, body = _fetch(base + "/api/files")
    assert status == 200 and "main.qmd" in [entry["path"] for entry in json.loads(body)["files"]]

    # Not reachable through any other interface of this machine.
    address = _lan_address()
    if address is not None:
        with socket.socket() as probe:
            probe.settimeout(1)
            assert probe.connect_ex((address, port)) != 0, f"server is listening on {address}"


def _lan_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            address = sock.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


def test_cross_origin_write_is_refused_by_the_running_process(server):
    base, workspace, _, _ = server
    payload = json.dumps({"path": "pwned.qmd", "content": "x"}).encode()
    status, _ = _fetch(base + "/api/file", data=payload, method="POST", headers={
        "Content-Type": "application/json", "Origin": "http://evil.example",
    })
    assert status == 403
    status, _ = _fetch(base + "/api/file", data=payload, method="POST", headers={
        "Content-Type": "application/json",
    })
    assert status == 200 and (workspace / "pwned.qmd").exists()


def test_sigterm_stops_the_server_cleanly(server):
    _, _, process, _ = server
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=10) == 0


def test_keyless_start_on_all_interfaces_is_refused(tmp_path):
    result = subprocess.run(
        [sys.executable, str(_REPO / "serve.py"), "--port", str(_free_port()), "--workspace", str(tmp_path)],
        cwd=tmp_path,
        env=_environment(FOURD_BIND_ADDRESS="0.0.0.0"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "REFUSING TO START" in result.stderr


def test_missing_workspace_and_bad_configuration_exit_with_a_message(tmp_path):
    missing = subprocess.run(
        [sys.executable, str(_REPO / "serve.py"), "--workspace", str(tmp_path / "nope")],
        cwd=tmp_path, env=_environment(), capture_output=True, text=True, timeout=60,
    )
    assert missing.returncode == 2 and "Workspace does not exist" in missing.stderr
    bad = subprocess.run(
        [sys.executable, str(_REPO / "serve.py"), "--workspace", str(tmp_path)],
        cwd=tmp_path, env=_environment(FOURD_MAX_UPLOAD_MB="lots"), capture_output=True, text=True, timeout=60,
    )
    assert bad.returncode == 2 and "FOURD_MAX_UPLOAD_MB" in bad.stderr


def test_port_in_use_is_reported_without_a_traceback(server, tmp_path):
    _, workspace, _, port = server
    second = subprocess.run(
        [sys.executable, str(_REPO / "serve.py"), "--port", str(port), "--workspace", str(workspace)],
        cwd=tmp_path, env=_environment(), capture_output=True, text=True, timeout=60,
    )
    assert second.returncode == 1
    assert "Could not listen on 127.0.0.1" in second.stderr
    assert "Traceback" not in second.stderr
