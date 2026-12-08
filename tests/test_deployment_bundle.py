"""The container bundle: compose defaults, the image's contents, and the entrypoint run for real."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

from dashboard.settings import Settings, is_loopback, published_host
from fourdpapers.project import Project

ROOT = Path(__file__).parent.parent
ENTRYPOINT = ROOT / "docker-entrypoint.sh"


def _compose(name: str) -> dict:
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


def _default(expression: str) -> str:
    """The value of a compose ``${VAR:-default}`` expression when VAR is unset."""
    match = re.fullmatch(r"\$\{\w+:-(.*)\}", expression)
    assert match, f"not a ${{VAR:-default}} expression: {expression}"
    return match.group(1)


def _env_assignments(name: str) -> dict[str, str]:
    assignments = {}
    for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            assignments[key] = value
    return assignments


# Compose


def test_quick_start_publishes_on_loopback_only():
    service = _compose("docker-compose.yml")["services"]["4dpapers"]
    assert len(service["ports"]) == 1
    assert is_loopback(published_host(_default(service["ports"][0])))


def test_compose_tells_the_server_the_same_publish_spec_it_uses():
    service = _compose("docker-compose.yml")["services"]["4dpapers"]
    environment = dict(item.split("=", 1) for item in service["environment"])
    assert environment["FOURD_PUBLISH"] == service["ports"][0]


def test_quick_start_env_starts_keyless_only_because_of_the_loopback_publish():
    """cp .env.example .env && docker compose up, as the server will see it."""
    env = _env_assignments(".env.example")
    assert env["FOURD_API_KEY"] == ""
    assert "FOURD_ALLOW_INSECURE" not in env
    assert "FOURD_APP_PUBLISH" not in env

    service = _compose("docker-compose.yml")["services"]["4dpapers"]
    in_container = Settings(
        project=Project("/workspace"), bind_address="0.0.0.0", publish_spec=_default(service["ports"][0])
    )
    assert in_container.startup_report()[0] == "warn"
    exposed = Settings(project=Project("/workspace"), bind_address="0.0.0.0", publish_spec="0.0.0.0:5006:5006")
    assert exposed.startup_report()[0] == "refuse"


def test_compose_healthcheck_follows_the_configured_port():
    service = _compose("docker-compose.yml")["services"]["4dpapers"]
    kind, command = service["healthcheck"]["test"]
    assert kind == "CMD-SHELL"
    assert "$${PORT:-5006}" in command and "/api/health" in command


def test_production_bundle_fronts_the_app_with_caddy():
    prod = _compose("docker-compose.prod.yml")["services"]
    assert prod["caddy"]["depends_on"] == ["4dpapers"]
    assert "./deploy/Caddyfile:/etc/caddy/Caddyfile:ro" in prod["caddy"]["volumes"]
    assert "reverse_proxy 4dpapers:5006" in (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")

    env = _env_assignments(".env.production.example")
    assert is_loopback(published_host(env["FOURD_APP_PUBLISH"]))
    assert env["FOURD_API_KEY"] and env["FOURD_DROP_PRIVILEGES"] == "1"
    assert env["FOURD_ALLOWED_ORIGIN"] == f"https://{env['APP_DOMAIN']}"
    assert env["FOURD_TRUSTED_PROXIES"]


# Image contents


def _dockerfile_copies() -> dict[str, str]:
    copies = {}
    for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "COPY":
            copies[parts[1]] = parts[2]
    return copies


def test_image_contains_every_package_the_project_installs():
    """``pip install -e /app`` fails, or imports break at run time, if a package directory is not copied."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    include = project["tool"]["setuptools"]["packages"]["find"]["include"]
    # What setuptools' find_packages(include=...) discovers: every directory
    # with an __init__.py under the included top-level names.
    tops = [pattern.rstrip("*") for pattern in include]
    packages = [
        init.parent.relative_to(ROOT).as_posix().replace("/", ".")
        for top in tops
        for init in sorted((ROOT / top).rglob("__init__.py"))
    ]
    assert {"fourdpapers", "fourdpapers.figures", "fourdpapers.readers", "fourdpapers.publish", "dashboard"} <= set(packages)
    copies = _dockerfile_copies()
    for package in packages:
        source = package.split(".")[0]
        assert source in copies, f"Dockerfile does not COPY {source}/ (package {package})"
        assert copies[source] == f"/app/{source}"
    # The library finds the Quarto extension beside its own source tree.
    assert copies.get("_extensions") == "/app/_extensions"


def test_image_contains_the_files_the_server_reads_at_run_time():
    copies = _dockerfile_copies()
    defaults = Settings(project=Project("/workspace"))
    for path in (defaults.agents_file, defaults.static_dir, ROOT / "VERSION", ROOT / "serve.py",
                 ROOT / "_quarto-apphtml.yml", ROOT / "_quarto-paperview.yml",
                 ROOT / "development" / "quick-export" / "backend_handlers.py"):
        assert path.exists(), path
        relative = path.relative_to(ROOT).as_posix()
        assert any(relative == source or relative.startswith(source + "/") for source in copies), relative


def test_quarto_version_is_pinned():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    version = re.search(r"^ARG QUARTO_VERSION=(\d+\.\d+\.\d+)$", text, re.MULTILINE)
    assert version, "Dockerfile must pin QUARTO_VERSION"
    assert "download/latest" not in text
    assert "v${QUARTO_VERSION}/quarto-${QUARTO_VERSION}-linux-${ARCH}.deb" in text


def test_image_healthcheck_follows_the_configured_port():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    healthcheck = text[text.index("HEALTHCHECK"):text.index("ENTRYPOINT")]
    assert "${PORT:-5006}" in healthcheck and "localhost:5006" not in healthcheck


# The entrypoint, executed


@pytest.fixture
def container(tmp_path):
    """Run docker-entrypoint.sh against fake /app and /workspace trees.

    ``python`` on PATH is a stub that records how the server would be started.
    """
    if shutil.which("bash") is None:
        pytest.skip("bash not available")
    app = tmp_path / "app"
    (app / "_extensions" / "4dpaper").mkdir(parents=True)
    (app / "_extensions" / "4dpaper" / "_extension.yml").write_text("title: 4dpaper\n")
    (app / "_quarto-apphtml.yml").write_text("# app profile\n")
    (app / "_quarto-paperview.yml").write_text("# paper profile\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "python"
    stub.write_text(
        "#!/bin/bash\n"
        'echo "ARGS=$*"\necho "CWD=$PWD"\n'
        'echo "PROJECT_ROOT=$PROJECT_ROOT"\necho "BIND=$FOURD_BIND_ADDRESS"\necho "PORT=$PORT"\n'
    )
    stub.chmod(0o755)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    def run(**env):
        result = subprocess.run(
            ["bash", str(ENTRYPOINT)],
            env={
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "HOME": str(tmp_path / "home"),
                "FOURD_APP_ROOT": str(app),
                "PROJECT_ROOT": str(workspace),
                **env,
            },
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return result

    return app, workspace, run


def test_entrypoint_has_valid_syntax():
    result = subprocess.run(["bash", "-n", str(ENTRYPOINT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_entrypoint_initialises_an_empty_workspace_and_starts_the_server(container):
    app, workspace, run = container
    result = run()
    assert (workspace / "main.qmd").is_file()
    assert (workspace / "sections" / "01_introduction.qmd").is_file()
    assert (workspace / "state" / "figures").is_dir() and (workspace / "_output").is_dir()
    assert (workspace / "_extensions").is_symlink()
    assert (workspace / "_extensions" / "4dpaper" / "_extension.yml").is_file()
    assert (workspace / "_quarto-paperview.yml").resolve() == (app / "_quarto-paperview.yml").resolve()

    project = yaml.safe_load((workspace / "_quarto.yml").read_text())["project"]
    assert project["output-dir"] == "_output"
    assert project["pre-render"] == ["_extensions/4dpaper/4dpaper.py"]
    # The server signs the finished artifact; a signing hook here would sign twice.
    assert not any("sign" in hook for hook in project["post-render"])

    assert "ARGS=serve.py --port 5006" in result.stdout
    assert f"CWD={app.resolve()}" in result.stdout or f"CWD={app}" in result.stdout
    assert f"PROJECT_ROOT={workspace}" in result.stdout
    assert "BIND=0.0.0.0" in result.stdout


def test_entrypoint_honours_project_root_port_and_bind_overrides(container):
    _, workspace, run = container
    result = run(PORT="7001", FOURD_BIND_ADDRESS="127.0.0.1")
    assert "ARGS=serve.py --port 7001" in result.stdout
    assert "PORT=7001" in result.stdout and "BIND=127.0.0.1" in result.stdout


def test_entrypoint_is_idempotent(container):
    _, workspace, run = container
    run()
    (workspace / "main.qmd").write_text("# my paper\n")
    run()
    assert (workspace / "main.qmd").read_text() == "# my paper\n"
    assert not (workspace / "_extensions" / "_extensions").exists()
    assert (workspace / "_extensions").is_symlink()


def test_entrypoint_does_not_nest_links_inside_the_users_own_directories(container):
    app, workspace, run = container
    (workspace / "_extensions" / "other-ext").mkdir(parents=True)
    (workspace / "_extensions" / "other-ext" / "_extension.yml").write_text("title: other\n")
    (workspace / "paper.qmd").write_text("# existing\n")
    run()
    assert not (workspace / "_extensions" / "_extensions").exists()
    assert (workspace / "_extensions" / "other-ext" / "_extension.yml").read_text() == "title: other\n"
    assert (workspace / "_extensions" / "4dpaper").is_symlink()
    assert (workspace / "_extensions" / "4dpaper" / "_extension.yml").read_text() == "title: 4dpaper\n"
    assert not (workspace / "main.qmd").exists(), "an existing project must not get a starter paper"


def test_entrypoint_keeps_the_users_own_files_and_caches(container):
    _, workspace, run = container
    (workspace / "paper.qmd").write_text("# existing\n")
    (workspace / "_quarto.yml").write_text("project:\n  output-dir: _output\n")
    (workspace / "_quarto-paperview.yml").write_text("# my own profile\n")
    (workspace / ".quarto" / "cache").mkdir(parents=True)
    (workspace / ".quarto" / "cache" / "kept").write_text("x")
    (workspace / "_freeze" / "paper").mkdir(parents=True)
    (workspace / "_freeze" / "paper" / "result.json").write_text("{}")

    result = run()

    assert (workspace / "_quarto.yml").read_text() == "project:\n  output-dir: _output\n"
    assert (workspace / "_quarto-paperview.yml").read_text() == "# my own profile\n"
    assert not (workspace / "_quarto-paperview.yml").is_symlink()
    assert "_quarto-paperview.yml exists" in result.stderr
    assert (workspace / ".quarto" / "cache" / "kept").exists()
    assert (workspace / "_freeze" / "paper" / "result.json").exists()


def test_entrypoint_replaces_a_dangling_extension_link(container):
    """Example workspaces ship ``_extensions -> ../../_extensions``, dangling once mounted."""
    _, workspace, run = container
    (workspace / "paper.qmd").write_text("# existing\n")
    os.symlink("../../nowhere", workspace / "_extensions")
    run()
    assert (workspace / "_extensions" / "4dpaper" / "_extension.yml").is_file()
