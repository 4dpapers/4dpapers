"""Plausibility check for PLY files before VTK sees them.

vtkPLYReader trusts the header: a declared element count larger than the
file can hold makes it return uninitialised memory or segfault.
"""
from __future__ import annotations

from pathlib import Path

from ._dataset import ReaderError

_SIZES = {
    "char": 1, "int8": 1, "uchar": 1, "uint8": 1,
    "short": 2, "int16": 2, "ushort": 2, "uint16": 2,
    "int": 4, "int32": 4, "uint": 4, "uint32": 4,
    "float": 4, "float32": 4, "double": 8, "float64": 8,
}  # fmt: skip
_FORMATS = ("ascii", "binary_little_endian", "binary_big_endian")
_MAX_HEADER = 1 << 20


def check_ply(path: Path) -> None:
    """Raise `ReaderError` unless the file can hold what its header declares."""
    with open(path, "rb") as stream:
        if stream.readline(_MAX_HEADER).strip() != b"ply":
            raise ReaderError(f"{path.name}: not a PLY file")
        encoding = None
        elements: list[tuple[str, int, int]] = []  # name, count, minimum bytes per element
        while True:
            line = stream.readline(_MAX_HEADER)
            if not line or stream.tell() > _MAX_HEADER:
                raise ReaderError(f"{path.name}: PLY header has no end_header")
            tokens = line.decode("ascii", errors="replace").split()
            if tokens == ["end_header"]:
                break
            try:
                if tokens[:1] == ["format"]:
                    encoding = tokens[1]
                elif tokens[:1] == ["element"]:
                    elements.append((tokens[1], int(tokens[2]), 0))
                elif tokens[:1] == ["property"] and elements:
                    # A list is at least its length prefix; a scalar is its own size.
                    width = _SIZES[tokens[2] if tokens[1] == "list" else tokens[1]]
                    name, count, size = elements[-1]
                    elements[-1] = (name, count, size + width)
            except (IndexError, ValueError, KeyError) as exc:
                raise ReaderError(f"{path.name}: malformed PLY header line {line!r}") from exc
        if encoding not in _FORMATS:
            raise ReaderError(f"{path.name}: unknown PLY format {encoding!r}")
        if any(count < 0 for _, count, _ in elements):
            raise ReaderError(f"{path.name}: PLY header declares a negative element count")
        if not any(name == "vertex" and count > 0 for name, count, _ in elements):
            raise ReaderError(f"{path.name}: PLY file declares no vertices")

        if encoding == "ascii":
            # One element per line.
            needed, unit = sum(count for _, count, _ in elements), "lines"
            available = sum(1 for line in stream if line.strip())
        else:
            needed, unit = sum(count * size for _, count, size in elements), "bytes"
            available = path.stat().st_size - stream.tell()
        if needed > available:
            raise ReaderError(
                f"{path.name}: PLY header declares {needed} {unit} of data, file has {available}"
            )
