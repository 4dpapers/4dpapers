"""Time series stored as one mesh file per step.

Three index flavours share one lazy dataset: a ParaView `.series` JSON file,
a ParaView `.pvd` collection, and a bare directory of numbered mesh files.
"""
from __future__ import annotations

import json
import math
import reprlib
from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree

import pyvista as pv

from ._dataset import Dataset, ReaderError, check_connectivity
from ._paths import confined, natural_key
from ._registry import Format, register
from .static import mesh_suffix, read_mesh_file

Frame = tuple[float, tuple[Path, ...]]


class FileSeries(Dataset):
    """`frames` holds, per step, its time and the files that make up its mesh."""

    def __init__(self, path: Path, frames: Sequence[Frame], cache_size: int | None) -> None:
        missing = [str(f) for _, files in frames for f in files if not f.is_file()]
        if missing:
            raise ReaderError(f"{path}: referenced file not found: {missing[0]}")
        super().__init__(path, [time for time, _ in frames], cache_size=cache_size)
        self._files = [files for _, files in frames]

    def _read(self, step: int) -> pv.DataSet | pv.MultiBlock | None:
        files = self._files[step]
        parts = [read_mesh_file(file) for file in files]
        if len(parts) == 1:
            return parts[0]
        for file, part in zip(files, parts):
            check_connectivity(part, file)
        return pv.MultiBlock(parts)  # joined by `Dataset`, which decides for every step at once


def _time(value: object, index: Path) -> float:
    # reprlib: the index is untrusted, and repr() of a deeply nested value overflows the stack.
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ReaderError(f"{index}: time must be a number, got {reprlib.repr(value)}")
    try:
        time = float(value)
    except (ValueError, OverflowError):  # OverflowError: an integer beyond float range
        raise ReaderError(f"{index}: time must be a number, got {reprlib.repr(value)}") from None
    if not math.isfinite(time):
        raise ReaderError(f"{index}: time must be finite, got {reprlib.repr(value)}")
    return time


def open_series(path: Path, cache_size: int | None) -> FileSeries:
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError, RecursionError) as exc:  # RecursionError: deeply nested JSON
        raise ReaderError(f"{path}: not a valid .series index: {exc}") from exc
    entries = index.get("files") if isinstance(index, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ReaderError(f'{path}: a .series index needs a non-empty "files" list')
    frames: list[Frame] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or "time" not in entry:
            raise ReaderError(f'{path}: every entry needs a "name" string and a "time": {reprlib.repr(entry)}')
        frames.append((_time(entry["time"], path), (confined(path.parent, entry["name"], index=path),)))
    frames.sort(key=lambda frame: frame[0])
    return FileSeries(path, frames, cache_size)


def open_pvd(path: Path, cache_size: int | None) -> FileSeries:
    try:
        root = ElementTree.parse(path).getroot()
    except (ElementTree.ParseError, OSError) as exc:
        raise ReaderError(f"{path}: not a valid PVD file: {exc}") from exc
    steps: dict[float, list[tuple[int, Path]]] = {}
    for dataset in root.iterfind("./{*}Collection/{*}DataSet"):  # {*}: with or without a default namespace
        if "file" not in dataset.attrib:
            raise ReaderError(f"{path}: a DataSet has no file attribute")
        try:
            part = int(dataset.get("part", "0"))
        except ValueError:
            raise ReaderError(f"{path}: part must be an integer, got {dataset.get('part')!r}") from None
        time = _time(dataset.get("timestep", "0"), path)
        steps.setdefault(time, []).append((part, confined(path.parent, dataset.attrib["file"], index=path)))
    if not steps:
        raise ReaderError(f"{path}: PVD collection lists no datasets")
    frames = [
        (time, tuple(file for _, file in sorted(steps[time], key=lambda entry: entry[0])))
        for time in sorted(steps)
    ]
    return FileSeries(path, frames, cache_size)


def open_directory(path: Path, cache_size: int | None) -> FileSeries:
    """Every mesh file in the directory is one step, in natural name order."""
    by_suffix: dict[str, list[Path]] = {}
    for entry in path.iterdir():
        # Dotfiles are never frames: macOS leaves `._name.vtu` forks beside copied files.
        suffix = mesh_suffix(entry) if not entry.name.startswith(".") and entry.is_file() else None
        if suffix is not None:
            by_suffix.setdefault(suffix, []).append(entry)
    if not by_suffix:
        raise ReaderError(f"{path}: directory contains no mesh files")
    if len(by_suffix) > 1:
        raise ReaderError(
            f"{path}: directory mixes {', '.join(sorted(by_suffix))} files; "
            "open a .series or .pvd index, or a directory holding one kind"
        )
    (files,) = by_suffix.values()
    frames = [(float(i), (file,)) for i, file in enumerate(sorted(files, key=natural_key))]
    return FileSeries(path, frames, cache_size)


register(Format(name="series", suffixes=(".series",), open=open_series))
register(Format(name="pvd", suffixes=(".pvd",), open=open_pvd))
register(Format(name="directory", claims=Path.is_dir, open=open_directory))
