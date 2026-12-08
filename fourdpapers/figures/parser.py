"""Shortcode parsing for the pre-render hook.

`iter_shortcodes` is the one tokenizer: it finds `{{< name key="value" >}}`
the way Quarto reads it. `parse_document` builds a typed spec for every 4d-*
figure on top of it and reports problems with file and line.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field as dataclass_field

from fourdpapers.project import FIG_ID_PATTERN, is_valid_fig_id

# The shortcodes this hook generates files for.
GENERATED_KINDS = (
    "4d-image", "4d-multi-image", "4d-panel", "4d-timeseries",
    "4d-video", "4d-graph", "4d-graph-panel",
)
# Embeds existing image files; nothing to generate.
LUA_ONLY_KINDS = ("4d-subimages",)
# Named in older papers; there has never been a generator for it.
UNSUPPORTED_KINDS = ("4d-pvsm",)

_TIME_WORDS = ("first", "mid", "last")
_FALSE_WORDS = ("false", "0", "no", "off")


# ── Tokenizer ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Shortcode:
    name: str
    attrs: dict[str, str]
    line: int
    positional: tuple[str, ...] = ()

    def __iter__(self):
        return iter((self.name, self.attrs, self.line))


_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_ESCAPED_SHORTCODE = re.compile(r"\{\{\{<.*?>\}\}\}", re.DOTALL)
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
_SHORTCODE = re.compile(r"\{\{<\s*([^\s>]+)(.*?)>\}\}", re.DOTALL)
_ARGUMENT = re.compile(
    r"""
      (?P<key>[^\s="']+)\s*=\s*(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<bare>[^\s"']\S*)?)
    | "(?P<pos_dq>[^"]*)"
    | '(?P<pos_sq>[^']*)'
    | (?P<pos_bare>\S+)
    """,
    re.VERBOSE,
)


def _fence_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    offset = 0
    fence = None  # (character, length, start offset)
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if fence is None:
            opened = _FENCE_OPEN.match(body)
            # A backtick fence cannot have backticks in its info string.
            if opened and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
                fence = (opened.group(1)[0], len(opened.group(1)), offset)
        else:
            char, length, start = fence
            if re.match(rf"^ {{0,3}}{re.escape(char)}{{{length},}}\s*$", body):
                spans.append((start, offset + len(line)))
                fence = None
        offset += len(line)
    if fence is not None:
        spans.append((fence[2], len(text)))
    return spans


def _code_and_comment_spans(text: str) -> list[tuple[int, int]]:
    """Inline code spans and HTML comments, whichever opens first winning: a
    `<!--` written as code opens no comment, and a backtick inside a comment
    opens no code span."""
    spans = []
    opener = re.compile(r"`+|<!--")
    position = 0
    while True:
        found = opener.search(text, position)
        if found is None:
            return spans
        if found.group(0) == "<!--":
            end = text.find("-->", found.end())
            if end < 0:
                position = found.end()
                continue
            spans.append((found.start(), end + 3))
            position = end + 3
            continue
        # A code span cannot cross a paragraph break; a stray backtick must not
        # swallow the rest of the document.
        paragraph_end = _PARAGRAPH_BREAK.search(text, found.end())
        limit = paragraph_end.start() if paragraph_end else len(text)
        closer = re.compile(rf"(?<!`)`{{{len(found.group(0))}}}(?!`)").search(text, found.end(), limit)
        if closer:
            spans.append((found.start(), closer.end()))
            position = closer.end()
        else:
            position = found.end()


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    """Replace spans with spaces, keeping newlines so line numbers stay true."""
    parts = []
    pos = 0
    for start, end in sorted(spans):
        start = max(start, pos)
        if end <= start:
            continue
        parts.append(text[pos:start])
        parts.append(re.sub(r"[^\n]", " ", text[start:end]))
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


def _tokenize_arguments(raw: str) -> tuple[dict[str, str], tuple[str, ...]]:
    attrs: dict[str, str] = {}
    positional = []
    for match in _ARGUMENT.finditer(raw):
        if match.group("key") is not None:
            value = next(
                (match.group(g) for g in ("dq", "sq", "bare") if match.group(g) is not None), ""
            )
            attrs[match.group("key")] = value
        else:
            positional.append(
                next(match.group(g) for g in ("pos_dq", "pos_sq", "pos_bare") if match.group(g) is not None)
            )
    return attrs, tuple(positional)


def iter_shortcodes(text: str) -> Iterator[Shortcode]:
    """Yield every shortcode in a document, in order, as `(name, attrs, line)`.

    Matches Quarto's reading of arguments: values may be double-quoted,
    single-quoted or bare, and a repeated key keeps its last value.

    Shortcodes in fenced code blocks, inline code, HTML comments and
    `{{{< escaped >}}}` form are not yielded. Quarto still calls the handler
    in the first three contexts, but it passes the quotes through as part of
    the values, so such a figure could never be matched to a generated file.
    """
    masked = _blank(text, _fence_spans(text))
    masked = _blank(masked, [m.span() for m in _ESCAPED_SHORTCODE.finditer(masked)])
    masked = _blank(masked, _code_and_comment_spans(masked))
    for match in _SHORTCODE.finditer(masked):
        attrs, positional = _tokenize_arguments(match.group(2))
        yield Shortcode(
            name=match.group(1),
            attrs=attrs,
            line=masked.count("\n", 0, match.start()) + 1,
            positional=positional,
        )


# ── Typed specs ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ImageSpec:
    id: str
    src: str
    origin: str
    field: str = ""
    fields: tuple[str, ...] = ()
    time: str = "mid"
    style: str = ""
    decimate: str = "auto"
    stride: int = 1
    kind: str = "4d-image"


@dataclass(frozen=True)
class VideoSpec:
    id: str
    src: str
    origin: str
    field: str = ""
    time: str = "mid"
    fps: int = 10
    stride: int = 1
    kind: str = "4d-video"


@dataclass(frozen=True)
class SubFigureSpec:
    id: str
    src: str
    field: str = ""
    fields: tuple[str, ...] = ()
    time: str = "mid"
    style: str = ""
    decimate: str = "auto"
    stride: int = 1


@dataclass(frozen=True)
class PanelSpec:
    id: str
    origin: str
    subfigures: tuple[SubFigureSpec, ...]
    layout: str = "1x1"
    height: str = "800px"
    camera_mode: str = "independent"
    kind: str = "4d-panel"


@dataclass(frozen=True)
class TimeseriesSpec:
    id: str
    src: str
    origin: str
    field: str = ""
    steps: int = 4
    times: str = ""
    height: str = "400px"
    style: str = ""
    decimate: str = "auto"
    kind: str = "4d-timeseries"


@dataclass(frozen=True)
class GraphSpec:
    id: str
    src: str
    origin: str
    kind: str = "4d-graph"


@dataclass(frozen=True)
class GraphPanelSpec:
    id: str
    origin: str
    subfigures: tuple[GraphSpec, ...]
    kind: str = "4d-graph-panel"


@dataclass(frozen=True)
class MultiImageSource:
    src: str
    field: str = ""
    fields: tuple[str, ...] = ()
    cmap: str = ""
    decimate: str = "auto"
    line_width: float = 2.0
    colorbar: bool = True
    opacity: float = 1.0


@dataclass(frozen=True)
class MultiImageSpec:
    id: str
    origin: str
    sources: tuple[MultiImageSource, ...]
    time: str = "mid"
    stride: int = 1
    style: str = ""
    kind: str = "4d-multi-image"


@dataclass
class Document:
    """The figures one .qmd file asks for, and what was wrong with the asking."""

    images: list[ImageSpec] = dataclass_field(default_factory=list)
    videos: list[VideoSpec] = dataclass_field(default_factory=list)
    panels: list[PanelSpec] = dataclass_field(default_factory=list)
    timeseries: list[TimeseriesSpec] = dataclass_field(default_factory=list)
    graphs: list[GraphSpec] = dataclass_field(default_factory=list)
    graph_panels: list[GraphPanelSpec] = dataclass_field(default_factory=list)
    multi_images: list[MultiImageSpec] = dataclass_field(default_factory=list)
    includes: list[str] = dataclass_field(default_factory=list)
    warnings: list[str] = dataclass_field(default_factory=list)

    def figures(self) -> list:
        return [
            *self.images, *self.videos, *self.panels, *self.timeseries,
            *self.graphs, *self.graph_panels, *self.multi_images,
        ]


_COMMON = {"id", "caption", "height"}
_KNOWN = {
    "4d-image": _COMMON | {"src", "field", "fields", "time", "style", "decimate", "stride"},
    "4d-video": _COMMON | {"src", "field", "time", "fps", "stride"},
    "4d-panel": _COMMON | {"layout", "camera", "style", "decimate", "stride"},
    "4d-timeseries": _COMMON | {"src", "field", "steps", "times", "style", "decimate"},
    "4d-graph": _COMMON | {"src"},
    "4d-graph-panel": _COMMON | {"layout", "ncols", "gap"},
    "4d-multi-image": _COMMON | {"time", "stride", "style"},
}
_KNOWN_NUMBERED = {
    "4d-panel": {"src", "id", "field", "fields", "time", "style", "decimate", "stride"},
    "4d-graph-panel": {"src", "id", "cap", "alt"},
    "4d-multi-image": {"src", "field", "fields", "cmap", "decimate", "line_width", "colorbar", "opacity"},
}
_NUMBERED_KEY = re.compile(r"^([A-Za-z_]+?)(\d+)$")


class _Builder:
    """Reads one shortcode's attributes, collecting warnings as it goes."""

    def __init__(self, shortcode: Shortcode, source: str, warnings: list[str]) -> None:
        self.kind = shortcode.name
        self.attrs = shortcode.attrs
        self.origin = f"{source}:{shortcode.line}"
        self._warnings = warnings
        self._check_names(shortcode)

    def warn(self, message: str) -> None:
        self._warnings.append(f"{self.origin}: {self.kind}: {message}")

    def _check_names(self, shortcode: Shortcode) -> None:
        known = _KNOWN[self.kind]
        numbered = _KNOWN_NUMBERED.get(self.kind, set())
        unknown = []
        for key in shortcode.attrs:
            if key in known:
                continue
            match = _NUMBERED_KEY.match(key)
            if match and match.group(1) in numbered:
                continue
            unknown.append(key)
        if unknown:
            self.warn(
                f"unknown attribute(s) {', '.join(sorted(unknown))} ignored "
                f"(known: {', '.join(sorted(known | {n + 'N' for n in numbered}))})"
            )
        if shortcode.positional:
            self.warn(f"unnamed argument(s) {', '.join(shortcode.positional)} ignored; use key=\"value\"")

    def text(self, key: str, default: str = "") -> str:
        return self.attrs.get(key, default)

    def required(self, *keys: str) -> bool:
        missing = [key for key in keys if not self.attrs.get(key)]
        if missing:
            self.warn(f"missing required attribute(s) {', '.join(missing)} — figure skipped")
            return False
        return True

    def fig_id(self, key: str = "id") -> str | None:
        value = self.attrs.get(key, "")
        if not is_valid_fig_id(value):
            self.warn(f'{key}="{value}" is not a valid figure id ({FIG_ID_PATTERN}) — figure skipped')
            return None
        return value

    def integer(self, key: str, default: int, minimum: int = 1) -> int:
        raw = self.attrs.get(key)
        if raw is None or raw == "":
            return default
        try:
            value = int(raw)
        except ValueError:
            self.warn(f'{key}="{raw}" is not an integer — using {default}')
            return default
        if value < minimum:
            self.warn(f'{key}="{raw}" is below {minimum} — using {minimum}')
            return minimum
        return value

    def number(self, key: str, default: float) -> float:
        raw = self.attrs.get(key)
        if raw is None or raw == "":
            return default
        try:
            return float(raw)
        except ValueError:
            self.warn(f'{key}="{raw}" is not a number — using {default}')
            return default

    def time(self, key: str = "time", default: str = "mid") -> str:
        raw = self.attrs.get(key, default).strip().lower() or default
        if raw in _TIME_WORDS or raw.lstrip("-").isdigit():
            return raw
        self.warn(f'{key}="{raw}" is not first, mid, last or a step index — using "{default}"')
        return default

    def names(self, key: str) -> tuple[str, ...]:
        return tuple(name.strip() for name in self.attrs.get(key, "").split(",") if name.strip())

    def count(self, prefix: str = "src") -> int:
        n = 0
        while self.attrs.get(f"{prefix}{n + 1}"):
            n += 1
        return n


def _image(b: _Builder) -> ImageSpec | None:
    if not b.required("id", "src") or b.fig_id() is None:
        return None
    return ImageSpec(
        id=b.text("id"), src=b.text("src"), origin=b.origin,
        field=b.text("field"), fields=b.names("fields"), time=b.time(),
        style=b.text("style"), decimate=b.text("decimate", "auto"), stride=b.integer("stride", 1),
    )


def _video(b: _Builder) -> VideoSpec | None:
    if not b.required("id", "src") or b.fig_id() is None:
        return None
    return VideoSpec(
        id=b.text("id"), src=b.text("src"), origin=b.origin, field=b.text("field"),
        time=b.time(), fps=b.integer("fps", 10), stride=b.integer("stride", 1),
    )


def _panel(b: _Builder) -> PanelSpec | None:
    if not b.required("id") or b.fig_id() is None:
        return None
    count = b.count()
    if count == 0:
        b.warn("no sub-figures (src1, src2, …) — figure skipped")
        return None
    subfigures = []
    for n in range(1, count + 1):
        if not b.attrs.get(f"id{n}"):
            b.warn(f"id{n} is missing — sub-figure {n} skipped (the Lua filter embeds sub-figures by id)")
            continue
        if b.fig_id(f"id{n}") is None:
            continue
        subfigures.append(SubFigureSpec(
            id=b.text(f"id{n}"), src=b.text(f"src{n}"),
            field=b.text(f"field{n}"), fields=b.names(f"fields{n}"), time=b.time(f"time{n}"),
            style=b.text(f"style{n}", b.text("style")),
            decimate=b.text(f"decimate{n}", b.text("decimate", "auto")),
            stride=b.integer(f"stride{n}", b.integer("stride", 1)),
        ))
    if not subfigures:
        return None
    camera = b.text("camera", "independent")
    if camera not in ("independent", "sync"):
        b.warn(f'camera="{camera}" is not independent or sync — using "independent"')
        camera = "independent"
    return PanelSpec(
        id=b.text("id"), origin=b.origin, subfigures=tuple(subfigures),
        layout=b.text("layout", "1x1"), height=b.text("height", "800px"), camera_mode=camera,
    )


def _timeseries(b: _Builder) -> TimeseriesSpec | None:
    if not b.required("id", "src") or b.fig_id() is None:
        return None
    return TimeseriesSpec(
        id=b.text("id"), src=b.text("src"), origin=b.origin, field=b.text("field"),
        steps=b.integer("steps", 4), times=b.text("times"), height=b.text("height", "400px"),
        style=b.text("style"), decimate=b.text("decimate", "auto"),
    )


def _graph(b: _Builder) -> GraphSpec | None:
    if not b.required("id", "src") or b.fig_id() is None:
        return None
    return GraphSpec(id=b.text("id"), src=b.text("src"), origin=b.origin)


def _graph_panel(b: _Builder) -> GraphPanelSpec | None:
    if not b.required("id") or b.fig_id() is None:
        return None
    count = b.count()
    if count == 0:
        b.warn("no sub-figures (src1, src2, …) — figure skipped")
        return None
    subfigures = []
    for n in range(1, count + 1):
        if not b.attrs.get(f"id{n}"):
            b.warn(f"id{n} is missing — sub-figure {n} skipped (the Lua filter embeds sub-figures by id)")
            continue
        if b.fig_id(f"id{n}") is None:
            continue
        subfigures.append(GraphSpec(id=b.text(f"id{n}"), src=b.text(f"src{n}"), origin=b.origin))
    if not subfigures:
        return None
    return GraphPanelSpec(id=b.text("id"), origin=b.origin, subfigures=tuple(subfigures))


def _multi_image(b: _Builder) -> MultiImageSpec | None:
    if not b.required("id", "src1") or b.fig_id() is None:
        return None
    sources = []
    for n in range(1, b.count() + 1):
        # Only the first source shows a colour bar unless asked.
        colorbar_default = "true" if n == 1 else "false"
        sources.append(MultiImageSource(
            src=b.text(f"src{n}"), field=b.text(f"field{n}"), fields=b.names(f"fields{n}"),
            cmap=b.text(f"cmap{n}"), decimate=b.text(f"decimate{n}", "auto"),
            line_width=b.number(f"line_width{n}", 2.0),
            colorbar=b.text(f"colorbar{n}", colorbar_default).strip().lower() not in _FALSE_WORDS,
            opacity=b.number(f"opacity{n}", 1.0),
        ))
    return MultiImageSpec(
        id=b.text("id"), origin=b.origin, sources=tuple(sources),
        time=b.time(), stride=b.integer("stride", 1), style=b.text("style"),
    )


_BUILDERS = {
    "4d-image": (_image, "images"),
    "4d-video": (_video, "videos"),
    "4d-panel": (_panel, "panels"),
    "4d-timeseries": (_timeseries, "timeseries"),
    "4d-graph": (_graph, "graphs"),
    "4d-graph-panel": (_graph_panel, "graph_panels"),
    "4d-multi-image": (_multi_image, "multi_images"),
}


def parse_document(text: str, source: str = "<text>") -> Document:
    """Build the figure specs of one .qmd file. `source` names it in warnings."""
    doc = Document()
    for shortcode in iter_shortcodes(text):
        name = shortcode.name
        if name == "include":
            if shortcode.positional:
                doc.includes.append(shortcode.positional[0])
        elif name in _BUILDERS:
            build, bucket = _BUILDERS[name]
            spec = build(_Builder(shortcode, source, doc.warnings))
            if spec is not None:
                getattr(doc, bucket).append(spec)
        elif name in UNSUPPORTED_KINDS:
            doc.warnings.append(
                f"{source}:{shortcode.line}: {name}: no figure generator exists for this shortcode "
                "— nothing will be rendered for it"
            )
        elif name.startswith("4d-") and name not in LUA_ONLY_KINDS:
            doc.warnings.append(
                f"{source}:{shortcode.line}: unknown shortcode {name} "
                f"(known: {', '.join(GENERATED_KINDS + LUA_ONLY_KINDS + UNSUPPORTED_KINDS)})"
            )
    return doc
