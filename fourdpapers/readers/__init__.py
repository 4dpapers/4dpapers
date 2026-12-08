"""Read simulation results as a mesh per time step.

    with open_dataset("case.foam") as ds:
        ds.time_steps            # (0.0, 0.1, ...)
        ds.mesh(3)               # pyvista dataset for step 3
        ds.fields()              # Fields(point=(...), cell=(...))
        ds.field_range("Vm")     # (min, max) over all steps

Each public module in this package is one format family and registers itself
on import; adding a format means adding a module here, nothing else.
"""
from importlib import import_module
from pkgutil import iter_modules

from ._dataset import DEFAULT_CACHE_SIZE, Dataset, Fields, ReaderError, UnsupportedFormat
from ._registry import Format, open_dataset, register, supported_suffixes

for _module in iter_modules(__path__):
    if not _module.name.startswith("_"):
        import_module(f"{__name__}.{_module.name}")

__all__ = [
    "DEFAULT_CACHE_SIZE",
    "Dataset",
    "Fields",
    "Format",
    "ReaderError",
    "UnsupportedFormat",
    "open_dataset",
    "register",
    "supported_suffixes",
]
