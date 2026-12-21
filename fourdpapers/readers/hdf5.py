"""Schema-less `.hdf5` point clouds.

The file must hold a top-level `points` dataset of shape (N, 3). Every other
top-level numeric dataset shaped (N,) or (N, k) becomes a point field named
after it. Anything else is ignored: without a schema there is no telling what
a higher-rank or differently-sized array means, and guessing would put wrong
data on the mesh. `.h5` is not claimed: that suffix belongs to XDMF
companions and solver-specific layouts.
"""
from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np
import pyvista as pv

from ._dataset import Dataset, ReaderError
from ._guards import check_hdf5_cloud
from ._registry import Format, register


class PointCloudDataset(Dataset):
    def __init__(self, path: Path, cache_size: int | None) -> None:
        super().__init__(path, (0.0,), cache_size=cache_size)

    def _read(self, step: int) -> pv.DataSet:
        # A file can declare datasets far larger than the bytes it stores.
        check_hdf5_cloud(self.path)
        with h5py.File(self.path, "r") as handle:
            node = handle.get("points")
            if not isinstance(node, h5py.Dataset):
                raise ReaderError(f"{self.path}: no top-level 'points' dataset")
            points = np.asarray(node)
            if points.ndim != 2 or points.shape[1] != 3:
                raise ReaderError(f"{self.path}: 'points' must have shape (N, 3), got {points.shape}")
            if not np.issubdtype(points.dtype, np.number):
                raise ReaderError(f"{self.path}: 'points' must be numeric, got {points.dtype}")
            if len(points) == 0:
                raise ReaderError(f"{self.path}: 'points' is empty")
            if not np.isfinite(points).all():
                raise ReaderError(f"{self.path}: 'points' must be finite")
            fields = {
                name: np.asarray(item)
                for name, item in handle.items()
                if name != "points" and _is_point_field(item, len(points))
            }
        cloud = pv.PolyData(points.astype(float))
        for name, values in fields.items():
            cloud.point_data[name] = values
        return cloud


def _is_point_field(item: object, n_points: int) -> bool:
    return (
        isinstance(item, h5py.Dataset)
        and item.ndim in (1, 2)
        and item.shape[0] == n_points
        and np.issubdtype(item.dtype, np.number)
    )


register(Format(name="hdf5", suffixes=(".hdf5",), open=PointCloudDataset))
