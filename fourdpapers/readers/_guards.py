"""Checks run on a file before VTK or h5py trusts what it declares.

Each guard reads a header or a bounded part of the file and raises
`ReaderError` when the file claims more than it holds, or contradicts itself
in a way the native reader does not survive: a point count the bytes cannot
back, a time section that lists fewer times than it announces, a dataset with
no stored data behind its shape. A file the reader can load must never be
refused, so every limit is the smallest one that is certain: at least one byte
per ASCII number, the narrowest width a type is ever written with.
"""
from __future__ import annotations

import math
import mmap
import re
from dataclasses import dataclass, field
from pathlib import Path

import h5py

from ._dataset import ReaderError

# ── legacy .vtk ────────────────────────────────────────────────────────────

# Bytes per value in a BINARY file. Where platforms disagree (`long` is 4 or 8
# bytes) the narrower width is used, so a file is only refused when it is
# short even by that measure.
_VTK_WIDTH = {
    "char": 1, "signed_char": 1, "unsigned_char": 1, "vtktypeint8": 1, "vtktypeuint8": 1,
    "short": 2, "unsigned_short": 2, "vtktypeint16": 2, "vtktypeuint16": 2,
    "int": 4, "unsigned_int": 4, "long": 4, "unsigned_long": 4, "vtkidtype": 4,
    "vtktypeint32": 4, "vtktypeuint32": 4, "float": 4, "vtktypefloat32": 4,
    "double": 8, "vtktypefloat64": 8, "vtktypeint64": 8, "vtktypeuint64": 8,
}  # fmt: skip
_VTK_CELL_ARRAYS = frozenset({"CELLS", "VERTICES", "LINES", "POLYGONS", "TRIANGLE_STRIPS"})
_VTK_COORDINATES = frozenset({"X_COORDINATES", "Y_COORDINATES", "Z_COORDINATES"})
_VTK_NO_PAYLOAD = frozenset({"DATASET", "DIMENSIONS", "ORIGIN", "SPACING", "ASPECT_RATIO"})
_VTK_LINE = 512  # the longest keyword line looked at
_KEYWORD_LINE = re.compile(rb"\n[A-Za-z]")


def check_legacy_vtk(path: Path) -> None:
    """Raise `ReaderError` if a legacy `.vtk` file declares more points or cells than it has bytes for.

    The geometry sections are checked (POINTS, the cell arrays, CELL_TYPES,
    rectilinear coordinates), the data arrays after them are not. A file that
    does not look like legacy VTK is left for VTK to reject.
    """
    with open(path, "rb") as stream:
        try:
            data = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:  # an empty file
            return
    with data:
        lines = data[: 4 * _VTK_LINE].split(b"\n", 3)
        if len(lines) < 4 or not lines[0].lower().startswith(b"# vtk datafile"):
            return
        start = sum(len(line) + 1 for line in lines[:3])  # where the DATASET line begins
        mode = lines[2].strip().upper()
        if mode == b"BINARY":
            _walk_vtk_binary(data, start, path)
        elif mode == b"ASCII":
            _scan_vtk_ascii(data, start, path)


def _vtk_refusal(path: Path, keyword: str, what: str) -> ReaderError:
    return ReaderError(f"{path}: {keyword} declares {what}, more than the file holds")


def _vtk_line(data: mmap.mmap, position: int) -> tuple[list[bytes], int] | None:
    """The words of the line at `position` and the offset after it; None if there is no line there."""
    end = data.find(b"\n", position, position + _VTK_LINE)
    if end < 0:
        return None
    return data[position:end].split(), end + 1


def _vtk_count(word: bytes) -> int | None:
    try:
        return int(word)
    except ValueError:
        return None


def _width(type_word: bytes) -> int | None:
    return _VTK_WIDTH.get(type_word.decode("ascii", errors="replace").lower())


def _scan_vtk_ascii(data: mmap.mmap, start: int, path: Path) -> None:
    """Every ASCII number takes at least a byte, so a count above the bytes that remain cannot be true.

    Numbers never start a line with a letter, so only keyword lines (and the
    odd `nan`) match: the scan costs about as much as a search for newlines.
    """
    size = len(data)
    for match in _KEYWORD_LINE.finditer(data, start - 1):
        line = _vtk_line(data, match.start() + 1)
        if line is None or not line[0]:
            continue
        words, after = line
        keyword = words[0].upper().decode("ascii", errors="replace")
        count = _vtk_count(words[1]) if len(words) > 1 else None
        if keyword == "POINTS" and len(words) >= 3 and _width(words[2]) and count is not None:
            values = 3 * count
        elif keyword in _VTK_COORDINATES and len(words) >= 3 and _width(words[2]):
            values = count
        elif keyword in _VTK_CELL_ARRAYS and len(words) == 3:
            values = _vtk_count(words[2])
        elif keyword == "CELL_TYPES" and len(words) == 2:
            values = count
        else:
            continue
        if values is None:
            continue
        if values < 0:
            raise ReaderError(f"{path}: {keyword} declares a negative count")
        if values > size - after:
            raise _vtk_refusal(path, keyword, f"{values} values")


def _walk_vtk_binary(data: mmap.mmap, position: int, path: Path) -> None:
    """Step over the geometry sections by their sizes; stop at the first thing not recognised.

    A binary payload may hold any bytes, so keywords cannot be searched for:
    the size of each section says where the next one starts.
    """
    size = len(data)
    cells: tuple[int, int] | None = None  # offsets and connectivity of a version 5 section whose arrays follow

    def skip(keyword: str, values: int, width: int, start: int) -> int:
        if values < 0:
            raise ReaderError(f"{path}: {keyword} declares a negative count")
        if start + values * width > size:
            raise _vtk_refusal(path, keyword, f"{values * width} bytes")
        return start + values * width

    while True:
        while position < size and data[position] in b" \t\r\n":
            position += 1
        line = _vtk_line(data, position)
        if line is None or not line[0]:
            return
        words, after = line
        keyword = words[0].upper().decode("ascii", errors="replace")
        count = _vtk_count(words[1]) if len(words) > 1 else None
        if keyword in _VTK_NO_PAYLOAD:
            position = after
        elif keyword == "POINTS" and count is not None and len(words) >= 3 and (width := _width(words[2])):
            position = skip(keyword, 3 * count, width, after)
        elif keyword in _VTK_COORDINATES and count is not None and len(words) >= 3 and (width := _width(words[2])):
            position = skip(keyword, count, width, after)
        elif keyword == "CELL_TYPES" and count is not None:
            position = skip(keyword, count, 1, after)  # four bytes each as written; one is what is certain
        elif keyword in _VTK_CELL_ARRAYS and count is not None and len(words) == 3 and (total := _vtk_count(words[2])) is not None:
            following = _vtk_line(data, after)
            if following is not None and following[0][:1] and following[0][0].upper() == b"OFFSETS":
                cells, position = (count, total), after  # version 5: the arrays have lines of their own
            else:
                position = skip(keyword, total, 4, after)
        elif keyword in ("OFFSETS", "CONNECTIVITY") and cells is not None and len(words) >= 2 and (width := _width(words[1])):
            position = skip(keyword, cells[1] if keyword == "CONNECTIVITY" else cells[0], width, after)
        else:
            return


# ── EnSight Gold .case ─────────────────────────────────────────────────────

_ENSIGHT_LIMIT = 64 << 20
_ENSIGHT_SECTION = re.compile(r"[A-Z][A-Z ]*")  # FORMAT, GEOMETRY, VARIABLE, TIME, FILE ...
_ENSIGHT_VARIABLE = re.compile(r"(?:scalar|vector|tensor symm|tensor asym) per [a-z ]+:(.*)")
_INTEGER = re.compile(r"[+-]?\d+")


@dataclass
class _TimeSet:
    number: int
    line: int
    steps: str | None = None
    steps_line: int = 0
    values: list[str] = field(default_factory=list)
    values_line: int = 0


def check_ensight_case(path: Path) -> None:
    """Raise `ReaderError` if a case file's TIME section is not what VTK's reader assumes.

    The reader sizes its time arrays by `number of steps` and reads that many
    `time values`: a count that is not a positive integer, fewer values than
    steps, or a variable naming a time set that no TIME section defines ends
    in a segmentation fault or a hang. A count below the number of values is
    fine, the reader keeps the first ones.
    """
    if path.stat().st_size > _ENSIGHT_LIMIT:
        raise ReaderError(f"{path}: a case file larger than {_ENSIGHT_LIMIT >> 20} MiB is not plausible")
    time_sets: list[_TimeSet] = []
    uses: list[tuple[int, int]] = []  # (line, time set) of every variable that names one
    in_time = saw_time = collecting = False
    for number, raw in enumerate(path.read_text(encoding="latin-1").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line and _ENSIGHT_SECTION.fullmatch(line):
            in_time = line == "TIME"
            saw_time, collecting = saw_time or in_time, False
        elif in_time:
            collecting = _read_time_line(line, number, time_sets, collecting, path)
        elif (match := _ENSIGHT_VARIABLE.fullmatch(line)) is not None:
            used = _variable_time_set(match.group(1).split())
            if used is not None:
                uses.append((number, used))
    for time_set in time_sets:
        _check_time_set(time_set, path)
    if saw_time:
        defined = {time_set.number for time_set in time_sets}
        for number, used in uses:
            if used not in defined:
                raise ReaderError(
                    f"{path}: line {number}: a variable uses time set {used}, which the TIME section does not define"
                )


def _read_time_line(line: str, number: int, time_sets: list[_TimeSet], collecting: bool, path: Path) -> bool:
    """Record one line of the TIME section; True while the lines that follow carry on the time values."""
    if line.startswith("time set:"):
        words = line.split(":", 1)[1].split()
        if not words or not _INTEGER.fullmatch(words[0]):
            raise ReaderError(f"{path}: line {number}: a time set needs a number")
        time_sets.append(_TimeSet(int(words[0]), number))
        return False
    if not time_sets:
        return False
    current = time_sets[-1]
    if line.startswith("number of steps:"):
        words = line.split(":", 1)[1].split()
        current.steps, current.steps_line = words[0] if words else "", number
        return False
    if line.startswith("time values:"):
        current.values, current.values_line = line.split(":", 1)[1].split(), number
        return True
    if collecting and ":" not in line:
        current.values.extend(line.split())
        return True
    return False


def _check_time_set(time_set: _TimeSet, path: Path) -> None:
    where = f"{path}: time set {time_set.number} (line {time_set.line})"
    if time_set.steps is None:
        raise ReaderError(f"{where} has no number of steps")
    if not _INTEGER.fullmatch(time_set.steps) or int(time_set.steps) < 1:
        raise ReaderError(
            f"{path}: line {time_set.steps_line}: number of steps must be a positive integer, got {time_set.steps!r}"
        )
    for value in time_set.values:
        try:
            float(value)
        except ValueError:
            raise ReaderError(f"{path}: line {time_set.values_line}: time values must be numbers, got {value!r}") from None
    steps = int(time_set.steps)
    if steps > len(time_set.values):
        raise ReaderError(
            f"{where}: number of steps is {steps} but only {len(time_set.values)} time values are listed"
        )


def _variable_time_set(words: list[str]) -> int | None:
    """The time set a variable line names (`[ts] [fs] description filename`), if it names one."""
    if len(words) >= 3 and _INTEGER.fullmatch(words[0]):
        number = int(words[0])
        return number if number >= 1 else None
    return None


# ── HDF5 point clouds ──────────────────────────────────────────────────────

# A dataset whose chunks were never written still reads back as fill values.
# Shape alone can therefore ask for gigabytes from a file of a kilobyte. What a
# dataset may expand to is bounded by what is stored for it: deflate cannot
# do better than about 1000 to 1, and a small allowance covers the fill.
_UNBACKED_ALLOWANCE = 64 << 20
_MAX_COMPRESSION = 1100


def check_hdf5_cloud(path: Path) -> None:
    """Raise `ReaderError` if `points`, or a dataset read alongside it, has far more data in its shape than in the file."""
    with h5py.File(path, "r") as handle:
        points = handle.get("points")
        if not isinstance(points, h5py.Dataset):
            return  # the reader reports a missing or misplaced `points` itself
        _check_backed(points, "points", path)
        rows = points.shape[0] if points.shape else None
        for name, item in handle.items():
            if name != "points" and isinstance(item, h5py.Dataset) and item.shape and item.shape[0] == rows:
                _check_backed(item, name, path)


def _check_backed(node: h5py.Dataset, name: str, path: Path) -> None:
    if node.is_virtual or node.external:  # the bytes live elsewhere
        return
    try:
        itemsize = node.dtype.itemsize
    except TypeError:  # a type h5py cannot map; the reader will refuse it
        return
    shape = node.shape or ()
    logical = math.prod(shape) * itemsize
    stored = node.id.get_storage_size()
    if logical > _UNBACKED_ALLOWANCE + _MAX_COMPRESSION * stored:
        raise ReaderError(
            f"{path}: dataset {name!r} has shape {shape} ({logical} bytes) but the file stores {stored} bytes for it"
        )
