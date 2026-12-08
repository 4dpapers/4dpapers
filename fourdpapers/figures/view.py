"""What a figure shows: the timestep on screen and the colour range.

Every renderer (interactive HTML, static PNG/PDF, video, panel cells,
multi-source scenes) takes both from `resolve_view` / `resolve_multi_view`,
so the outputs of one figure cannot disagree about either.
"""
from __future__ import annotations

import sys
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path

import numpy as np

from fourdpapers.project import current_project
from fourdpapers.readers import ReaderError, open_dataset

from .mesh import (
    SOURCE_POINT_COUNT,
    SURFACE_POINT_IDS,
    decimate_surface,
    parse_decimate_spec,
    prepare_surface,
)

_MAX_OPEN_SESSIONS = 4
_MAX_CACHED_SURFACES = 8
_MAX_CACHED_REFERENCES = 4

# Frame caps for the timeline embedded in an interactive figure, by the number
# of values per frame. Very large inline payloads can fail a cold render
# before Quarto reaches the document.
_FRAME_BUDGETS = ((120_000, 5), (80_000, 8), (40_000, 12), (0, 20))


def resolve_time_index(time_spec, n_steps: int) -> int:
    """The step a `time` attribute selects: first | mid | last | <index>."""
    if n_steps <= 0:
        return 0
    spec = str(time_spec if time_spec is not None else "").strip().lower()
    if spec == "first":
        return 0
    if spec == "last":
        return n_steps - 1
    try:
        return max(0, min(int(spec), n_steps - 1))
    except ValueError:
        return n_steps // 2


def as_point_scalar(array) -> np.ndarray:
    """One float32 value per point; vector fields are reduced to their magnitude."""
    arr = np.asarray(array)
    if arr.ndim > 1:
        arr = arr.reshape(arr.shape[0], -1)
        arr = arr[:, 0] if arr.shape[1] == 1 else np.linalg.norm(arr.astype(np.float64), axis=1)
    return np.ascontiguousarray(arr, dtype=np.float32)


def finite_range(values) -> tuple[float, float] | None:
    """(min, max) over the finite entries, or None when there are none."""
    arr = np.asarray(values)
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return None
    return float(finite.min()), float(finite.max())


class PointFields:
    """Per-point scalar values of one surface, as every renderer displays them.

    Cell data is averaged onto points (vtk.js colours by point data), at most
    once per surface.
    """

    def __init__(self, surface) -> None:
        self.surface = surface
        self._from_cells = None
        self._values: dict[str, np.ndarray | None] = {}

    def has(self, field: str) -> bool:
        return bool(field) and (field in self.surface.point_data or field in self.surface.cell_data)

    def get(self, field: str) -> np.ndarray | None:
        if not self.has(field):
            return None
        if field not in self._values:
            if field in self.surface.point_data:
                raw = self.surface.point_data[field]
            else:
                if self._from_cells is None:
                    self._from_cells = self.surface.cell_data_to_point_data(pass_cell_data=False)
                raw = self._from_cells.point_data[field]
            self._values[field] = as_point_scalar(raw)
        return self._values[field]


def values_on_reference(reference, fields: PointFields, field: str) -> np.ndarray | None:
    """`field` of a timestep surface, at the points of the displayed `reference` surface."""
    values = fields.get(field)
    if values is None:
        return None
    if SURFACE_POINT_IDS in reference.point_data:
        # The ids index the surface the reference was decimated from. They mean
        # nothing on a step whose surface has another number of points.
        counts = reference.field_data[SOURCE_POINT_COUNT] if SOURCE_POINT_COUNT in reference.field_data else ()
        if len(counts) == 1 and int(counts[0]) == values.size:
            return values[np.asarray(reference.point_data[SURFACE_POINT_IDS]).astype(np.int64)]
    elif values.size == reference.n_points:
        return values
    # The mesh changed topology between timesteps: each reference point takes
    # the value of the nearest point of this step's surface.
    import pyvista as pv

    cloud = pv.PolyData(np.asarray(fields.surface.points))
    cloud.point_data["v"] = values
    probe = pv.PolyData(np.asarray(reference.points))
    nearest = probe.interpolate(cloud, n_points=1, strategy="closest_point", sharpness=1.0)
    return as_point_scalar(nearest.point_data["v"])


def positions_on_reference(reference, surface) -> np.ndarray | None:
    """The points of `reference` (the surface a figure displays) as they are in
    `surface`, the same mesh at another step."""
    points = np.asarray(surface.points)
    if SURFACE_POINT_IDS in reference.point_data:
        counts = reference.field_data[SOURCE_POINT_COUNT] if SOURCE_POINT_COUNT in reference.field_data else ()
        if len(counts) == 1 and int(counts[0]) == len(points):
            return points[np.asarray(reference.point_data[SURFACE_POINT_IDS]).astype(np.int64)]
        return None
    return points if len(points) == reference.n_points else None


def geometry_moves(session, steps, step: int) -> bool:
    """True when the mesh at any of `steps` has the points of the mesh at `step`, moved."""
    try:
        shown = session.dataset.mesh(step)
    except (IndexError, ReaderError):
        return False
    base = np.asarray(shown.points)
    bounds = shown.bounds
    tolerance = 1e-9 * max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4], 1e-30)
    for other in steps:
        if other == step:
            continue
        try:
            mesh = session.dataset.mesh(other)
        except (IndexError, ReaderError):
            continue
        if mesh.n_points == len(base) and np.abs(np.asarray(mesh.points) - base).max() > tolerance:
            return True
    return False


class _LRU:
    def __init__(self, maxsize: int) -> None:
        self._maxsize = maxsize
        self._items: OrderedDict = OrderedDict()

    def get(self, key, build):
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        value = build()
        self._items[key] = value
        while len(self._items) > self._maxsize:
            _, dropped = self._items.popitem(last=False)
            if isinstance(dropped, Session):
                dropped.close()
        return value

    def clear(self) -> None:
        self._items.clear()


class Session:
    """One open data source plus what has been derived from it.

    Meshes are read on demand through the reader's bounded cache. Derived
    surfaces are keyed by timestep index and bounded too; per-step colour
    ranges are small and kept for the life of the session.
    """

    def __init__(self, src_path: Path) -> None:
        self.src = Path(src_path)
        self.dataset = open_dataset(self.src)
        self._surfaces = _LRU(_MAX_CACHED_SURFACES)
        self._references = _LRU(_MAX_CACHED_REFERENCES)
        self._ranges: dict[tuple[int, str], tuple[float, float] | None] = {}

    def close(self) -> None:
        self.dataset.close()

    @property
    def n_steps(self) -> int:
        return self.dataset.n_steps

    @property
    def time_steps(self) -> list[float]:
        return list(self.dataset.time_steps)

    def time_label(self, step: int) -> str:
        times = self.time_steps
        return f"{times[step]:.4g}" if step < len(times) else str(step)

    def nearest_step(self, time_value: float) -> int:
        times = self.time_steps
        if not times:
            return 0
        return min(range(len(times)), key=lambda i: abs(times[i] - time_value))

    def fields_at(self, step: int) -> PointFields | None:
        """The renderable surface of one timestep, or None when there is no such step."""

        def build():
            try:
                mesh = self.dataset.mesh(step)
            except IndexError:
                return None
            return PointFields(prepare_surface(mesh))

        return self._surfaces.get(step, build)

    def field_names_at(self, step: int) -> list[str]:
        if not 0 <= step < self.n_steps:
            return []
        names = self.dataset.fields(step)
        return sorted({*names.point, *names.cell})

    def has_field(self, step: int, field: str) -> bool:
        return bool(field) and field in self.field_names_at(step)

    def field_range(self, step: int, field: str) -> tuple[float, float] | None:
        """The reader's range of `field` at `step` (the whole mesh, not only the
        surface drawn); None when the step lacks the field or it has no finite value."""
        key = (step, field)
        if key not in self._ranges:
            try:
                # Through the cache, so the fields of one step cost one read.
                self.dataset.mesh(step)
                self._ranges[key] = self.dataset.field_range(field, [step])
            except (KeyError, IndexError, ReaderError):
                self._ranges[key] = None
        return self._ranges[key]

    def reference(self, step: int, decimate: str, label: str = ""):
        """The surface actually displayed for `step`: decimated per the shortcode setting."""
        mode, ratio = parse_decimate_spec(decimate)

        def build():
            fields = self.fields_at(step)
            if fields is None:
                return None
            return decimate_surface(
                fields.surface,
                decimate,
                label=label,
                cache_dir=_decimation_cache_dir(),
            )

        return self._references.get((step, mode, ratio), build)


_USE_PROJECT_CACHE = object()
_cache_override: list = [_USE_PROJECT_CACHE]


def _decimation_cache_dir() -> Path | None:
    if _cache_override[0] is _USE_PROJECT_CACHE:
        return current_project().cache_dir / "decimation"
    return _cache_override[0]


@contextmanager
def decimation_cache(directory: Path | None):
    """Keep decimated surfaces in `directory` instead of the current project's
    `.cache/decimation`; `None` keeps none on disk (a render outside any project)."""
    previous = _cache_override[0]
    _cache_override[0] = directory
    try:
        yield
    finally:
        _cache_override[0] = previous


_sessions = _LRU(_MAX_OPEN_SESSIONS)


def open_session(src_path: Path) -> Session:
    """The session for a data source, reused within the process while the file is unchanged."""
    path = Path(src_path).resolve()
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    return _sessions.get((str(path), stamp), lambda: Session(path))


def close_sessions() -> None:
    for session in list(_sessions._items.values()):
        session.close()
    _sessions.clear()


def _frame_budget(values_per_frame: int) -> int:
    for threshold, frames in _FRAME_BUDGETS:
        if values_per_frame >= threshold:
            return frames
    return _FRAME_BUDGETS[-1][1]


def cap_frames(steps: list[int], values_per_frame: int) -> list[int]:
    """Thin `steps` evenly to the frame budget, keeping the first and last."""
    max_frames = _frame_budget(values_per_frame)
    if len(steps) <= max_frames:
        return list(steps)
    last = len(steps) - 1
    picks = [steps[round(i * last / (max_frames - 1))] for i in range(max_frames)]
    return list(dict.fromkeys(picks))


def candidate_steps(session: Session, fields: tuple[str, ...], stride: int) -> list[int]:
    """Every `stride`-th step and the final one, without the steps that lack a
    requested field (solvers often write setup-only fields at step 0)."""
    n = session.n_steps
    if n <= 0:
        return []
    candidates = list(range(0, n, max(1, int(stride))))
    if candidates[-1] != n - 1:
        candidates.append(n - 1)
    wanted = [f for f in fields if f]
    if wanted:
        complete = [step for step in candidates if all(session.has_field(step, f) for f in wanted)]
        candidates = complete or candidates
    return candidates


def timeline_steps(
    session: Session,
    fields: tuple[str, ...],
    stride: int,
    shown_step: int,
    values_per_frame: int | None,
) -> tuple[int, ...]:
    """The steps a figure can move through.

    The candidate steps thinned to the frame budget, and always `shown_step`:
    the step a figure opens on must be one it can display.
    `values_per_frame=None` disables the frame budget.
    """
    if session.n_steps <= 1:
        return ()
    candidates = candidate_steps(session, fields, stride)
    if values_per_frame is not None:
        candidates = cap_frames(candidates, values_per_frame)
    return tuple(sorted(set(candidates) | {shown_step}))


@dataclass(frozen=True, eq=False)
class FigureView:
    """The resolved content of one figure source."""

    session: Session
    field: str
    fields: tuple[str, ...]
    step: int
    steps: tuple[int, ...]
    ranges: dict[str, tuple[float, float]]
    reference: object = dataclass_field(repr=False)
    # True when the mesh's points move between the steps of the timeline.
    moving: bool = False

    @property
    def frame(self) -> int:
        """Index of the shown step within the timeline (0 without one)."""
        return self.steps.index(self.step) if self.steps else 0

    @property
    def has_timeline(self) -> bool:
        """True when there is more than one step and a field to animate through them."""
        return len(self.steps) > 1 and bool(self.ranges)

    def clim(self, field: str | None = None) -> list[float] | None:
        rng = self.ranges.get(self.field if field is None else field)
        return None if rng is None else [rng[0], rng[1]]

    def values(self, field: str | None = None, step: int | None = None) -> np.ndarray | None:
        """Per-point values on the displayed surface; None when the field is absent."""
        if self.reference is None:
            return None
        at_step = self.session.fields_at(self.step if step is None else step)
        if at_step is None:
            return None
        return values_on_reference(self.reference, at_step, self.field if field is None else field)

    def positions(self, step: int) -> np.ndarray | None:
        """Where the displayed surface's points are at `step`; None when that
        step's surface is not the same mesh (another number of points)."""
        if self.reference is None:
            return None
        at_step = self.session.fields_at(step)
        if at_step is None:
            return None
        return positions_on_reference(self.reference, at_step.surface)

    def describe(self) -> dict:
        """A JSON-serialisable summary (written next to the figure)."""
        return {
            "source": str(self.session.src),
            "field": self.field,
            "fields": list(self.fields),
            "step": self.step,
            "time": self.session.time_label(self.step),
            "steps": list(self.steps),
            "ranges": {name: list(rng) for name, rng in self.ranges.items()},
        }


# A bound this close to zero, relative to the span, is rounding noise in the
# data (-1.96e-15 for a potential at rest) and would print as such on a colour bar.
_NOISE = 1e-9


def _without_rounding_noise(lo: float, hi: float) -> tuple[float, float]:
    span = hi - lo
    if span > 0:
        lo = 0.0 if abs(lo) < span * _NOISE else lo
        hi = 0.0 if abs(hi) < span * _NOISE else hi
    return lo, hi


def _values_per_frame(reference) -> int:
    if reference is None:
        return 0
    return max(int(reference.n_points), int(reference.n_cells))


def _resolve(
    session: Session,
    *,
    field: str,
    fields: tuple[str, ...],
    step: int,
    stride: int,
    decimate: str,
    label: str,
    frame_budget: bool,
    extra_values_per_frame: int = 0,
    steps: tuple[int, ...] | None = None,
    fallback_field: str = "",
) -> FigureView:
    reference = session.reference(step, decimate, label)
    if reference is None:
        raise RuntimeError(f"no mesh at step {step} in {session.src}")

    if field and not session.has_field(step, field):
        available = ", ".join(session.field_names_at(step)) or "none"
        if fallback_field and fallback_field != field and session.has_field(step, fallback_field):
            print(
                f"WARNING: {label}: field '{field}' is not in {session.src.name} at step {step} "
                f"(available: {available}) — showing '{fallback_field}' instead.",
                file=sys.stderr,
            )
            field = fallback_field
        else:
            print(
                f"WARNING: {label}: field '{field}' is not in {session.src.name} at step {step} "
                f"(available: {available}) — rendering geometry only.",
                file=sys.stderr,
            )

    switchable = tuple(dict.fromkeys(f for f in ((field,) + tuple(fields)) if f))
    moving = geometry_moves(session, candidate_steps(session, switchable, stride), step)
    if steps is None:
        # A moving mesh embeds three coordinates per point in every frame too.
        per_frame = _values_per_frame(reference) * (4 if moving else 1)
        budget = per_frame + extra_values_per_frame if frame_budget else None
        steps = timeline_steps(session, switchable, stride, step, budget)

    # A field has one colour scale per source: over every candidate step, not
    # over the frames this figure happens to embed. Figures of the same data
    # (the frames of a time series, the cells of a panel) then read alike.
    ranges: dict[str, tuple[float, float]] = {}
    for name in switchable:
        lo, hi = float("inf"), float("-inf")
        for at in sorted({*candidate_steps(session, (), stride), *steps, step}):
            rng = session.field_range(at, name)
            if rng is not None:
                lo, hi = min(lo, rng[0]), max(hi, rng[1])
        if lo <= hi:
            ranges[name] = _without_rounding_noise(lo, hi)

    return FigureView(
        session=session, field=field, fields=switchable, step=step,
        steps=tuple(steps), ranges=ranges, reference=reference, moving=moving,
    )


def resolve_view(
    src_path: Path,
    *,
    field: str = "",
    fields: tuple[str, ...] | list[str] = (),
    time_spec: str = "mid",
    stride: int = 1,
    decimate: str = "auto",
    label: str = "figure",
    frame_budget: bool = True,
    fallback_field: str = "",
) -> FigureView:
    """Resolve what a single-source figure shows.

    The colour range of each field is the reader's (`Dataset.field_range`)
    over every `stride`-th step of the source, so colours mean the same thing
    at every frame, in the static export, and in every figure of that source.
    NaNs are ignored and vector fields are measured by magnitude.

    `fallback_field` is shown, with a warning, when `field` is not in the data
    (a selection saved from the browser that no longer fits it).
    """
    session = open_session(src_path)
    if session.n_steps == 0:
        raise RuntimeError(
            f"{src_path} has no timesteps (for a solver case: has it been run, and do the time "
            "directories exist?)"
        )
    step = resolve_time_index(time_spec, session.n_steps)
    return _resolve(
        session, field=field, fields=tuple(fields), step=step, stride=stride,
        decimate=decimate, label=label, frame_budget=frame_budget, fallback_field=fallback_field,
    )


@dataclass(frozen=True, eq=False)
class MultiView:
    """A scene of several sources: the first drives time, the rest follow it."""

    primary: FigureView
    overlays: tuple[FigureView | None, ...]
    # For each overlay, its own step at every step of the primary timeline.
    overlay_steps: tuple[tuple[int, ...], ...]

    def describe(self) -> dict:
        summary = self.primary.describe()
        summary["overlays"] = [None if o is None else o.describe() for o in self.overlays]
        return summary


def resolve_multi_view(
    sources: list[dict],
    *,
    time_spec: str = "mid",
    stride: int = 1,
    label: str = "figure",
) -> MultiView:
    """Resolve a multi-source scene. `sources` are dicts with src, field, fields, decimate."""
    if not sources:
        raise ValueError("a multi-source figure needs at least one source")
    sessions = [open_session(s["src"]) for s in sources]
    first = sessions[0]
    if first.n_steps == 0:
        raise RuntimeError(f"{sources[0]['src']} has no timesteps")
    step = resolve_time_index(time_spec, first.n_steps)
    shown_time = first.time_steps[step] if step < len(first.time_steps) else 0.0

    overlay_shown = []
    overlay_refs = []
    for source, session in zip(sources[1:], sessions[1:]):
        if session.n_steps == 0:
            raise RuntimeError(f"{source['src']} has no timesteps")
        at = session.nearest_step(shown_time)
        overlay_shown.append(at)
        overlay_refs.append(session.reference(at, source.get("decimate", "auto"), label))

    primary = _resolve(
        first,
        field=sources[0].get("field", ""),
        fields=tuple(sources[0].get("fields") or ()),
        step=step, stride=stride,
        decimate=sources[0].get("decimate", "auto"),
        label=label, frame_budget=True,
        extra_values_per_frame=sum(_values_per_frame(ref) for ref in overlay_refs),
    )

    overlays: list[FigureView | None] = []
    overlay_steps: list[tuple[int, ...]] = []
    primary_times = first.time_steps
    for source, session, at, ref in zip(sources[1:], sessions[1:], overlay_shown, overlay_refs):
        if ref is None:
            print(f"WARNING: {label}: {source['src']} has no mesh at step {at} — source skipped.", file=sys.stderr)
            overlays.append(None)
            overlay_steps.append(())
            continue
        following = tuple(
            session.nearest_step(primary_times[s] if s < len(primary_times) else 0.0)
            for s in primary.steps
        )
        overlays.append(_resolve(
            session, field=source.get("field", ""), fields=(), step=at, stride=1,
            decimate=source.get("decimate", "auto"), label=label, frame_budget=False,
            steps=tuple(sorted(set(following) | {at})),
        ))
        overlay_steps.append(following)
    return MultiView(primary=primary, overlays=tuple(overlays), overlay_steps=tuple(overlay_steps))
