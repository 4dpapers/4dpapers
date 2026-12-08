"""The dashboard server: one application factory and the process entry point."""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import os
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import tornado.httpserver
import tornado.web

from dashboard import (
    ai_plugin,
    compile_plugin,
    figure_plugin,
    file_plugin,
    shortcuts_plugin,
    upload_plugin,
    verify_plugin,
)
from dashboard.http import (
    ApiError,
    ApiHandler,
    DenyHandler,
    Gate,
    IndexHandler,
    PublicAssetHandler,
    RateLimiter,
    WorkspaceFileHandler,
)
from dashboard.settings import Settings
from fourdpapers.publish import publish

_QUICK_EXPORT_MODULE = Path("development") / "quick-export" / "backend_handlers.py"
_HTTP_METHODS = ("GET", "HEAD", "POST", "DELETE", "PUT", "PATCH")


@dataclass
class Services:
    """Per-application state and the collaborators handlers call out to."""

    builds: compile_plugin.Builds
    build_limiter: RateLimiter
    chat_limiter: RateLimiter
    personas: list[dict[str, str]]
    publish: Callable = publish
    render_preview: Callable = field(default=upload_plugin._run_preview_subprocess)


class NotFoundHandler(ApiHandler):
    requires_auth = False

    def after_gate(self) -> None:
        raise ApiError(404, "Not found")


def load_quick_routes(settings: Settings) -> list:
    """Routes of the Quick Export development mode, present only when
    FOURD_QUICK_TARGET is set."""
    if not settings.quick_target:
        return []
    module_path = settings.app_root / _QUICK_EXPORT_MODULE
    if not module_path.is_file():
        raise RuntimeError(
            "FOURD_QUICK_TARGET is set but this installation does not contain the "
            "Quick Export development module"
        )
    spec = importlib.util.spec_from_file_location("fourd_quick_export", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load the Quick Export development module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return list(module.ROUTES)


def routes(settings: Settings) -> list:
    project = settings.project
    static = str(settings.static_dir)
    return [
        (r"/", IndexHandler, {"path": static}),
        (r"/assets/(.*)", PublicAssetHandler, {"path": static}),
        *file_plugin.ROUTES,
        *figure_plugin.ROUTES,
        *compile_plugin.ROUTES,
        *upload_plugin.ROUTES,
        *ai_plugin.ROUTES,
        *shortcuts_plugin.ROUTES,
        *verify_plugin.ROUTES,
        (r"/state/figures/(.*)", WorkspaceFileHandler, {"path": str(project.figures_dir)}),
        (r"/state/(.*)", DenyHandler),
        (r"/output/(.*)", WorkspaceFileHandler, {"path": str(project.output_dir)}),
        *load_quick_routes(settings),
    ]


def route_table(settings: Settings) -> list[tuple[str, str, str]]:
    """``(method, path pattern, "key" | "public")`` for every route: the API surface."""
    table = []
    for pattern, handler, *_ in routes(settings):
        for method in _HTTP_METHODS:
            implemented = getattr(handler, method.lower())
            if implemented is getattr(tornado.web.RequestHandler, method.lower()):
                continue
            auth = "key" if getattr(handler, "requires_auth", False) else "public"
            table.append((method, pattern, auth))
    return table


def make_app(
    settings: Settings,
    *,
    publish: Callable = publish,
    render_preview: Callable = upload_plugin._run_preview_subprocess,
) -> tornado.web.Application:
    """Build the application for ``settings``.

    ``publish`` and ``render_preview`` are the two slow collaborators (Quarto
    and the PyVista preview subprocess); tests substitute them.
    """
    # The server owns these directories; health and static routes expect them.
    settings.project.output_dir.mkdir(parents=True, exist_ok=True)
    settings.project.figures_dir.mkdir(parents=True, exist_ok=True)

    table = routes(settings)
    for _, handler, *_ in table:
        if not issubclass(handler, Gate):
            raise TypeError(f"{handler.__name__} must derive from dashboard.http.Gate")
        if handler.prepare is not Gate.prepare:
            raise TypeError(
                f"{handler.__name__} overrides prepare(), which is where the gate runs; "
                "put per-request setup in after_gate()"
            )

    services = Services(
        builds=compile_plugin.Builds(),
        build_limiter=RateLimiter(settings.build_rate_per_minute),
        chat_limiter=RateLimiter(settings.chat_rate_per_minute),
        personas=ai_plugin.load_personas(settings.agents_file),
        publish=publish,
        render_preview=render_preview,
    )
    return tornado.web.Application(
        table,
        fourd=settings,
        services=services,
        default_handler_class=NotFoundHandler,
    )


async def serve(settings: Settings) -> None:
    app = make_app(settings)
    upload_plugin.sweep_stale_uploads(
        upload_plugin.upload_root(settings.project), settings.upload_staging_max_age_s
    )
    server = tornado.httpserver.HTTPServer(app)
    server.listen(settings.port, address=settings.bind_address)
    shown_host = settings.bind_address if settings.bind_address not in ("", "0.0.0.0", "::") else "localhost"
    print(f"Listening on http://{shown_host}:{settings.port} (bind {settings.bind_address or 'all interfaces'})")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    await stop.wait()
    server.stop()
    await server.close_all_connections()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="4Dpapers dashboard server")
    parser.add_argument("--port", type=int, default=None, help="port (default: $PORT or 5006)")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help="paper workspace (default: $PROJECT_ROOT or the current directory)",
    )
    args = parser.parse_args(argv)

    if args.workspace is not None:
        # Exported, not just stored: Quarto hooks started by a render read it.
        os.environ["PROJECT_ROOT"] = str(args.workspace.resolve())
    try:
        overrides = {"port": args.port} if args.port is not None else {}
        settings = Settings.from_env(**overrides)
    except ValueError as exc:
        print(f"Invalid configuration: {exc}", file=sys.stderr)
        return 2
    if not settings.project.root.is_dir():
        print(f"Workspace does not exist: {settings.project.root}", file=sys.stderr)
        return 2

    level, message = settings.startup_report()
    if message:
        print(message, file=sys.stderr)
    if level == "refuse":
        return 1

    print(f"4Dpapers {settings.version}")
    print(f"Workspace: {settings.project.root}")
    if settings.quick_target:
        print("Quick Export mode: enabled")
    try:
        asyncio.run(serve(settings))
    except OSError as exc:
        print(f"Could not listen on {settings.bind_address}:{settings.port}: {exc}", file=sys.stderr)
        return 1
    return 0
