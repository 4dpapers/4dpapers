"""Plausibility check for PLY files before VTK sees them.

vtkPLYReader trusts the file: a declared element count larger than the file
can hold, or a list whose length prefix runs past the end of the data, makes
it return uninitialised memory or die with a signal. The header is read here
first; for binary data the body is walked by the list lengths it actually
contains, so a lying length is found without allocating anything for it.
"""
from __future__ import annotations

import mmap
from pathlib import Path
from typing import BinaryIO, NamedTuple

from ._dataset import ReaderError

_SIZES = {
    "char": 1, "int8": 1, "uchar": 1, "uint8": 1,
    "short": 2, "int16": 2, "ushort": 2, "uint16": 2,
    "int": 4, "int32": 4, "uint": 4, "uint32": 4,
    "float": 4, "float32": 4, "double": 8, "float64": 8,
}  # fmt: skip
_COUNT_TYPES = {  # a list length is an integer; True where it is signed
    "char": True, "int8": True, "short": True, "int16": True, "int": True, "int32": True,
    "uchar": False, "uint8": False, "ushort": False, "uint16": False, "uint": False, "uint32": False,
}  # fmt: skip
_FORMATS = ("ascii", "binary_little_endian", "binary_big_endian")
_MAX_HEADER = 1 << 20


class _Property(NamedTuple):
    count_width: int  # bytes of a list's length prefix; 0 for a scalar
    count_signed: bool
    item_width: int  # a scalar's own size, or the size of one list item

    @property
    def minimum(self) -> int:
        """The fewest bytes the property can take: a list may be empty."""
        return self.count_width or self.item_width


class _Element(NamedTuple):
    name: str
    count: int
    properties: list[_Property]

    @property
    def minimum(self) -> int:
        return sum(p.minimum for p in self.properties)


def check_ply(path: Path) -> None:
    """Raise `ReaderError` unless the file can hold what its header declares."""
    with open(path, "rb") as stream:
        if stream.readline(_MAX_HEADER).strip() != b"ply":
            raise ReaderError(f"{path.name}: not a PLY file")
        encoding = None
        elements: list[_Element] = []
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
                    elements.append(_Element(tokens[1], int(tokens[2]), []))
                elif tokens[:1] == ["property"] and elements:
                    if tokens[1] == "list":
                        elements[-1].properties.append(
                            _Property(_SIZES[tokens[2]], _COUNT_TYPES[tokens[2]], _SIZES[tokens[3]])
                        )
                    else:
                        elements[-1].properties.append(_Property(0, False, _SIZES[tokens[1]]))
            except (IndexError, ValueError, KeyError) as exc:
                raise ReaderError(f"{path.name}: malformed PLY header line {line!r}") from exc
        if encoding not in _FORMATS:
            raise ReaderError(f"{path.name}: unknown PLY format {encoding!r}")
        if any(element.count < 0 for element in elements):
            raise ReaderError(f"{path.name}: PLY header declares a negative element count")
        if not any(element.name == "vertex" and element.count > 0 for element in elements):
            raise ReaderError(f"{path.name}: PLY file declares no vertices")

        if encoding == "ascii":
            # One element per line.
            needed, unit = sum(element.count for element in elements), "lines"
            available = sum(1 for line in stream if line.strip())
        else:
            needed, unit = sum(element.count * element.minimum for element in elements), "bytes"
            available = path.stat().st_size - stream.tell()
        if needed > available:
            raise ReaderError(
                f"{path.name}: PLY header declares {needed} {unit} of data, file has {available}"
            )
        if encoding != "ascii":
            _walk_binary(path, stream, elements, "little" if encoding == "binary_little_endian" else "big")


def _walk_binary(path: Path, stream: BinaryIO, elements: list[_Element], byteorder: str) -> None:
    """Step over every record of the body, trusting each list length only as far as the file goes."""
    try:
        data = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ)
    except ValueError:  # an empty file; the header check above has refused it already
        return
    with data:
        position = stream.tell()
        for element in elements:
            position = _skip(data, position, element, byteorder, path)


def _skip(data: mmap.mmap, position: int, element: _Element, byteorder: str, path: Path) -> int:
    """The offset just after `element`'s records, which start at `position`."""
    props = element.properties
    if not props or element.count == 0:
        return position
    lists = [p for p in props if p.count_width]
    if not lists:
        end = position + element.count * element.minimum
        if end > len(data):
            raise _past_the_end(path, element, element.count - 1)
        return end
    if len(lists) == 1:
        end = _skip_uniform(data, position, element, byteorder)
        if end is not None:
            return end
    size = len(data)
    for record in range(element.count):
        for prop in props:
            if prop.count_width:
                if position + prop.count_width > size:
                    raise _past_the_end(path, element, record)
                length = int.from_bytes(data[position : position + prop.count_width], byteorder, signed=prop.count_signed)
                if length < 0:
                    raise ReaderError(f"{path.name}: PLY element {element.name!r} record {record} has a negative list length")
                position += prop.count_width + length * prop.item_width
            else:
                position += prop.item_width
            if position > size:
                raise _past_the_end(path, element, record)
    return position


def _skip_uniform(data: mmap.mmap, position: int, element: _Element, byteorder: str) -> int | None:
    """The end of an element with one list per record when every list has the length of the first, else None.

    Meshes of triangles only (or quads only) are the common case, and every
    record then has the same size: one slice per byte of the length prefix
    tells whether all prefixes agree, without a Python loop over the records.
    """
    props = element.properties
    index = next(i for i, p in enumerate(props) if p.count_width)
    prop = props[index]
    before = sum(p.item_width for p in props[:index])
    after = sum(p.item_width for p in props[index + 1 :])
    first = position + before
    if first + prop.count_width > len(data):
        return None
    length = int.from_bytes(data[first : first + prop.count_width], byteorder, signed=prop.count_signed)
    if length < 0:
        return None
    record = before + prop.count_width + length * prop.item_width + after
    end = position + element.count * record
    if end > len(data):
        return None
    for byte in range(prop.count_width):
        column = data[first + byte : end : record]
        if column.count(column[:1]) != element.count:
            return None
    return end


def _past_the_end(path: Path, element: _Element, record: int) -> ReaderError:
    return ReaderError(
        f"{path.name}: PLY element {element.name!r} record {record} runs past the end of the file "
        "(a list is longer than the data that follows)"
    )
