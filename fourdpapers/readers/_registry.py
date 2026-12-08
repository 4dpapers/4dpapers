"""The one place a path is matched to a format."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ._dataset import DEFAULT_CACHE_SIZE, Dataset, UnsupportedFormat

Opener = Callable[[Path, "int | None"], Dataset]


@dataclass(frozen=True)
class Format:
    """A way to open datasets.

    A file is claimed by the format with the longest suffix matching its
    lower-cased name. `claims` is for inputs a suffix cannot identify
    (directories); it is only consulted when no suffix matches.
    """

    name: str
    open: Opener
    suffixes: tuple[str, ...] = ()
    claims: Callable[[Path], bool] | None = None


_FORMATS: list[Format] = []


def register(fmt: Format) -> Format:
    taken = {s: f.name for f in _FORMATS for s in f.suffixes}
    for suffix in fmt.suffixes:
        if suffix != suffix.lower() or not suffix.startswith("."):
            raise ValueError(f"suffix must be lower-case and start with a dot: {suffix!r}")
        if suffix in taken:
            raise ValueError(f"suffix {suffix!r} is already registered by {taken[suffix]!r}")
    _FORMATS.append(fmt)
    return fmt


def supported_suffixes() -> tuple[str, ...]:
    return tuple(sorted(s for f in _FORMATS for s in f.suffixes))


def _detect(path: Path) -> Format:
    name = path.name.lower()
    if path.is_file():
        matches = [(s, f) for f in _FORMATS for s in f.suffixes if name.endswith(s)]
        if matches:
            return max(matches, key=lambda match: len(match[0]))[1]
    for fmt in _FORMATS:
        if fmt.claims is not None and fmt.claims(path):
            return fmt
    raise UnsupportedFormat(
        f"Unsupported format: {path.name!r}. Supported: "
        f"{', '.join(supported_suffixes())}, or a directory of mesh files."
    )


def open_dataset(path: str | Path, *, cache_size: int | None = DEFAULT_CACHE_SIZE) -> Dataset:
    """Open the dataset at `path`, whatever its format.

    Opening is cheap: it checks that the path exists, picks the format and
    validates index files, but reads no mesh. Payload problems surface as
    `ReaderError` from `Dataset.mesh`.

    Raises `FileNotFoundError` for a missing path, `UnsupportedFormat` when
    no format claims it, `ReaderError` for a broken index or case.
    """
    path = Path(path).expanduser().absolute()
    if not path.exists():
        raise FileNotFoundError(f"No such file or directory: {path}")
    return _detect(path).open(path, cache_size)
