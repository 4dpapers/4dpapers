#!/usr/bin/env python3
"""Render preview artifacts for one uploaded case.

Invoked as a subprocess by dashboard/upload_plugin.py on figure upload, so the
figure-generation code runs in the same execution mode it is proven in (a
fresh process, like the Quarto pre-render hook) rather than inside the
dashboard's live Tornado event loop.

On success the final stdout line is a JSON status object:
    {"status": "ok", "field": "<field>", "fields": ["a", "b", ...]}
Any exception prints to stderr and exits non-zero. The normal upload path
creates HTML and PNG; Quick Export passes ``--html-only`` because its temporary
workspace only needs the interactive figure.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from fourdpaper.lib.render import generate_html_figure, generate_png_figure
from fourdpaper.lib.view import close_sessions, open_session, resolve_time_index, resolve_view
from fourdpapers.project import current_project


def _select_field(field_arg: str, fields: list[str]) -> str:
    """Explicit --field wins; else first available field; else empty."""
    if field_arg:
        return field_arg
    if fields:
        return fields[0]
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, help="Path to the data source file")
    parser.add_argument("--fig-id", required=True, help="Figure identifier")
    parser.add_argument("--decimate", default="auto", help="auto|none|<float-ratio>")
    parser.add_argument("--field", default="", help="Scalar field override")
    parser.add_argument(
        "--html-only",
        action="store_true",
        help="Generate the interactive HTML figure without a PNG companion",
    )
    args = parser.parse_args(argv)

    # Absolute path required: SimulationData's decomposed-case staging
    # symlinks the raw path string, so a relative --case produces dangling
    # symlinks in the temp staging dirs.
    case = Path(args.case).resolve()
    session = open_session(case)
    # Fields are read at the step that is rendered, not step 0: solver cases
    # often carry setup-only fields (conductivity, fibres, …) at time 0 and
    # the solved fields in later steps.
    fields = session.field_names_at(resolve_time_index("mid", session.n_steps))
    field = _select_field(args.field, fields)

    output_dir = current_project().figures_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    view = resolve_view(
        case, field=field, fields=fields, time_spec="mid",
        decimate=args.decimate, label=args.fig_id,
    )
    generate_html_figure(view, output_dir / f"{args.fig_id}.html", fig_id=args.fig_id)
    if not args.html_only:
        generate_png_figure(view, output_dir / f"{args.fig_id}.png", fig_id=args.fig_id)

    # Released before exit so interpreter shutdown does not trace back through VTK destructors.
    del view, session
    close_sessions()
    print(json.dumps({"status": "ok", "field": field, "fields": fields}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)
