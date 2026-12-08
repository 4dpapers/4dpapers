"""Surface preparation, decimation and scene assembly for PyVista renders."""
from __future__ import annotations

import hashlib
import math
import os
import sys
from pathlib import Path

import numpy as np

DECIMATE_TARGET_FACES = 150_000

# Point array carried by a decimated surface: for each of its points, the index
# of the same point in the surface it was decimated from. Per-point values of
# any timestep are read through it, so a frame never needs to be re-decimated
# or interpolated.
SURFACE_POINT_IDS = "__4dp_surface_point_ids"
# Field array beside it: the point count of that source surface. The ids are
# only valid for a step whose surface has exactly this many points.
SOURCE_POINT_COUNT = "__4dp_source_point_count"

_DISK_CACHE_MAX_BYTES = 256 * 1024 * 1024
_DISK_CACHE_SUFFIX = ".vtp"

_DECIMATION_OFF = ("0", "none", "off", "false", "no")


def rdp_simplify_xy(
    xs: list,
    ys: list,
    epsilon_fraction: float = 0.001,
) -> tuple[list, list]:
    """Simplify an `(x, y)` polyline with iterative Ramer-Douglas-Peucker.

    Both axes are normalised to [0, 1] first, so `epsilon_fraction` is a
    fraction of the plotted extent. Non-numeric input is returned unchanged.
    """
    try:
        x = np.asarray(xs, dtype=float)
        y = np.asarray(ys, dtype=float)
    except (TypeError, ValueError):
        return xs, ys

    n = len(x)
    if x.ndim != 1 or y.ndim != 1 or n != len(y) or n < 3:
        return xs, ys
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        # A gap (NaN) splits the line in Plotly; simplifying across it would join it.
        return xs, ys

    x_rng = x.max() - x.min()
    y_rng = y.max() - y.min()
    xn = (x - x.min()) / x_rng if x_rng > 0 else np.zeros(n)
    yn = (y - y.min()) / y_rng if y_rng > 0 else np.zeros(n)

    keep = np.zeros(n, dtype=bool)
    keep[0] = True
    keep[-1] = True

    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start < 2:
            continue
        dx = xn[end] - xn[start]
        dy = yn[end] - yn[start]
        norm = math.hypot(dx, dy)
        px = xn[start + 1:end] - xn[start]
        py = yn[start + 1:end] - yn[start]
        if norm == 0:
            dists = np.hypot(px, py)
        else:
            dists = np.abs(dx * py - dy * px) / norm
        max_local = int(np.argmax(dists))
        if dists[max_local] > epsilon_fraction:
            mid = start + 1 + max_local
            keep[mid] = True
            stack.append((start, mid))
            stack.append((mid, end))

    idx = np.where(keep)[0]
    return x[idx].tolist(), y[idx].tolist()


def has_polygon_cells(surface) -> bool:
    """True if the mesh has triangle/polygon cells, not just lines or points."""
    try:
        return int(surface.GetNumberOfPolys()) > 0 or int(surface.GetNumberOfStrips()) > 0
    except AttributeError:
        return False


def prepare_surface(mesh):
    """A renderable surface for any dataset.

    PolyData is returned as it is: running a surface filter on a line-only
    mesh (a Purkinje network) would drop the lines and keep only vertices.
    Everything else is reduced to its boundary surface.
    """
    if mesh is None:
        return None
    if mesh.GetClassName() == "vtkPolyData":
        return mesh
    return mesh.extract_surface(algorithm="dataset_surface")


def add_surface(
    pl,
    surface,
    *,
    field: str = "",
    values=None,
    clim=None,
    cmap: str = "coolwarm",
    show_colorbar: bool = True,
    scalar_bar_args: dict | None = None,
    line_width: float = 2.0,
    opacity: float = 1.0,
):
    """Add `surface` to a plotter coloured by per-point `values`.

    The actor is built from a copy that carries only `values`, named `field`:
    the scene (and so the exported HTML) then holds exactly the array that is
    displayed, and PyVista cannot add derived arrays to the cached dataset.
    Without `values` the geometry is drawn in neutral grey.
    """
    display = surface.copy(deep=False)
    display.clear_data()
    kwargs: dict = {"opacity": opacity}
    if values is not None:
        display.point_data[field] = np.ascontiguousarray(values, dtype=np.float32)
        kwargs.update(
            scalars=field,
            cmap=cmap,
            show_scalar_bar=bool(show_colorbar),
            scalar_bar_args=dict(scalar_bar_args or {}) if show_colorbar else {},
        )
        if clim is not None:
            kwargs["clim"] = [float(clim[0]), float(clim[1])]
    else:
        kwargs.update(color="#aaaaaa", show_scalar_bar=False)
        if opacity >= 1.0:
            kwargs["opacity"] = 0.9

    if has_polygon_cells(display):
        return pl.add_mesh(display, smooth_shading=True, **kwargs)
    # Lines are invisible at their native one-pixel width.
    return pl.add_mesh(display, line_width=line_width, render_lines_as_tubes=True, **kwargs)


# ── Decimation ────────────────────────────────────────────────────────────────


def _decimate_quadric(surface, target_faces: int):
    import pyvista as pv
    import vtk

    bounds = surface.bounds
    dx = bounds[1] - bounds[0]
    dy = bounds[3] - bounds[2]
    dz = bounds[5] - bounds[4]
    max_dim = max(dx, dy, dz)

    n = max(10, min(int(math.sqrt(target_faces / 3.0)), 256))
    nx = max(10, int(n * (dx / max_dim))) if max_dim > 0 else 10
    ny = max(10, int(n * (dy / max_dim))) if max_dim > 0 else 10
    nz = max(10, int(n * (dz / max_dim))) if max_dim > 0 else 10

    cluster = vtk.vtkQuadricClustering()
    cluster.SetInputData(surface)
    cluster.SetUseInputPoints(True)
    cluster.SetNumberOfXDivisions(nx)
    cluster.SetNumberOfYDivisions(ny)
    cluster.SetNumberOfZDivisions(nz)
    cluster.Update()
    return pv.wrap(cluster.GetOutput())


def _reduce_faces(triangles, ratio: float, label: str):
    """Remove `ratio` of the triangles; falls back to clustering if decimate_pro fails."""
    try:
        return triangles.decimate_pro(
            ratio,
            feature_angle=15.0,
            splitting=True,
            boundary_vertex_deletion=False,
            preserve_topology=False,
        )
    except Exception as exc:
        print(
            f"{label}: decimate_pro failed ({exc}) — falling back to vtkQuadricClustering.",
            file=sys.stderr,
        )
    return _decimate_quadric(triangles, int(triangles.n_cells * (1.0 - ratio)))


def parse_decimate_spec(decimate_spec: str | None) -> tuple[str, float | None]:
    """Normalise a `decimate` attribute to ("off" | "auto" | "ratio", ratio)."""
    spec = (decimate_spec or "auto").strip().lower()
    if spec in _DECIMATION_OFF:
        return "off", None
    if spec == "auto":
        return "auto", None
    try:
        ratio = float(spec)
    except ValueError:
        return "auto", None
    if ratio <= 0.0:
        return "off", None
    return "ratio", min(ratio, 0.99)


def _geometry_key(surface, mode: str, ratio: float | None) -> str:
    h = hashlib.sha256()
    h.update(f"{mode}:{ratio}:{DECIMATE_TARGET_FACES}".encode())
    h.update(np.ascontiguousarray(surface.points).tobytes())
    h.update(np.ascontiguousarray(surface.faces).tobytes())
    return h.hexdigest()[:32]


def _prune_disk_cache(cache_dir: Path) -> None:
    """Keep the decimation cache under its size cap, dropping the least recently used."""
    entries = []
    for path in cache_dir.iterdir():
        if not path.is_file():
            continue
        if path.suffix != _DISK_CACHE_SUFFIX:
            # Written by an older cache layout; nothing reads these any more.
            path.unlink(missing_ok=True)
            continue
        stat = path.stat()
        entries.append((stat.st_mtime, stat.st_size, path))
    total = sum(size for _, size, _ in entries)
    for _, size, path in sorted(entries):
        if total <= _DISK_CACHE_MAX_BYTES:
            break
        path.unlink(missing_ok=True)
        total -= size


def _valid_point_ids(result, surface) -> np.ndarray | None:
    """The decimated mesh's source-point indices, if they really map onto `surface`."""
    if SURFACE_POINT_IDS not in result.point_data:
        return None
    raw = np.asarray(result.point_data[SURFACE_POINT_IDS])
    ids = raw.astype(np.int64)
    if (
        ids.size != result.n_points
        or ids.size == 0
        or not np.array_equal(raw, ids)
        or ids.min() < 0
        or ids.max() >= surface.n_points
        or not np.allclose(np.asarray(surface.points)[ids], np.asarray(result.points))
    ):
        return None
    return ids


def _load_cached_geometry(cache_file: Path, surface):
    import pyvista as pv

    try:
        cached = pv.read(cache_file)
    except Exception:
        cache_file.unlink(missing_ok=True)
        return None
    if _valid_point_ids(cached, surface) is None:
        cache_file.unlink(missing_ok=True)
        return None
    os.utime(cache_file)
    cached.field_data[SOURCE_POINT_COUNT] = [int(surface.n_points)]
    return cached


def decimate_surface(surface, decimate_spec: str | None, *, label: str = "", cache_dir: Path | None = None):
    """Apply a `decimate` shortcode setting to a surface.

    Returns `surface` itself when nothing is removed. A decimated result is
    geometry only, plus `SURFACE_POINT_IDS`; read values through that mapping.
    Only real decimation results are cached on disk, keyed on geometry, so a
    time series over one mesh shares a single cache entry.
    """
    if surface is None:
        return None
    mode, ratio = parse_decimate_spec(decimate_spec)
    if mode == "off" or not has_polygon_cells(surface):
        return surface

    if mode == "auto" and int(surface.n_cells) <= DECIMATE_TARGET_FACES:
        return surface
    # Decimation works on triangles, so that is the unit faces are counted in.
    triangles = surface if surface.is_all_triangles else surface.triangulate()
    n_before = int(triangles.n_cells)
    if mode == "auto":
        ratio = 1.0 - DECIMATE_TARGET_FACES / n_before
    ratio = max(0.0, min(float(ratio), 0.99))

    cache_file = None
    if cache_dir is not None:
        cache_file = Path(cache_dir) / f"{_geometry_key(surface, mode, ratio)}{_DISK_CACHE_SUFFIX}"
        if cache_file.exists():
            cached = _load_cached_geometry(cache_file, surface)
            if cached is not None:
                return cached

    source = triangles.copy(deep=False)
    source.clear_data()
    source.point_data[SURFACE_POINT_IDS] = np.arange(surface.n_points, dtype=np.int64)
    result = _reduce_faces(source, ratio, label)

    n_after = int(result.n_cells)
    if n_after >= n_before or n_after == 0:
        return surface
    if _valid_point_ids(result, surface) is None:
        print(
            f"WARNING: {label}: decimation lost the mapping to the original points "
            "— rendering the full-resolution surface instead.",
            file=sys.stderr,
        )
        return surface
    for name in list(result.point_data.keys()):
        if name != SURFACE_POINT_IDS:
            del result.point_data[name]
    result.cell_data.clear()
    result.field_data[SOURCE_POINT_COUNT] = [int(surface.n_points)]

    pct = 100.0 * (1.0 - n_after / n_before)
    print(f"{label}: decimated {n_before:,} → {n_after:,} triangles ({pct:.1f}% reduction)", file=sys.stderr)

    if cache_file is not None:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            result.save(cache_file)
            _prune_disk_cache(cache_file.parent)
        except OSError as exc:
            print(f"{label}: could not write decimation cache ({exc}).", file=sys.stderr)
    return result
