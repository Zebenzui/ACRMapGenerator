"""The canopy height made from a classified point cloud (sources/canopy/from_pointcloud.py)."""

from __future__ import annotations

import numpy as np
import rasterio

from acr_map_generator.core.copc import Points
from acr_map_generator.core.registry import SourceInfo
from acr_map_generator.sources.canopy import from_pointcloud as fp


class FakeCloud:
    """A point cloud provider with one file: ground at 100 m everywhere, a 12 m crown over x 10-14, a point of noise
    40 m up, a power line 20 m up and a bridge deck 8 m up (class 17)."""

    info = SourceInfo(id="fake_pc", kind="pointcloud", title="Fake", coverage="", licence="L", attribution="A",
                      density=25.0, classes=(2, 3, 4, 5, 6))  # fmt: skip

    def tiles(self, bbox, cache):
        return [{"name": "t", "url": "fake://t"}]

    def read_near(self, url, pts, band, cache):
        xs, ys = np.meshgrid(np.arange(0.25, 40, 0.5), np.arange(0.25, 40, 0.5))
        gx, gy = xs.ravel(), ys.ravel()
        under = (gx >= 11) & (gx < 13)  # no ground points under the crown's middle: filled from beside
        gx, gy = gx[~under], gy[~under]
        tx, ty = np.meshgrid(np.arange(10.25, 14, 0.5), np.arange(0.25, 40, 0.5))
        x = np.concatenate([gx, tx.ravel(), [30.5], [20.5], [25.5]])
        y = np.concatenate([gy, ty.ravel(), [30.5], [20.5], [5.5]])
        z = np.concatenate([np.full(len(gx), 100.0), np.full(tx.size, 112.0), [140.0], [120.0], [108.0]])
        cls = np.concatenate([np.full(len(gx), 2), np.full(tx.size, 5), [7], [14], [17]]).astype(np.uint8)
        return Points(x, y, z, np.zeros(len(x), np.uint16), cls, np.ones(len(x), bool)), {}


def test_canopy_is_highest_vegetation_above_ground(tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "_pointcloud", lambda area: FakeCloud())
    monkeypatch.setattr("acr_map_generator.core.stage.pointcloud_cache", lambda area: tmp_path)

    class Area:
        crs = "EPSG:25831"

    near = np.array([[0.0, 20.0], [40.0, 20.0]])
    (f,) = fp.PointcloudCanopy().fetch_tiles(Area(), [(0, 0)], near, 30.0, 1.0, 40.0, 0.0, tmp_path)
    with rasterio.open(f) as r:
        h = r.read(1)
    # row 0 is the top (y 39-40); columns are x metres
    assert np.allclose(h[20, 2], 0.0)  # open ground
    assert np.allclose(h[20, 11], 12.0) and np.allclose(h[20, 12], 12.0)  # the crown, ground filled from beside
    assert h[9, 30] < 1.0  # the noise point (y 30.5) is not a tree
    assert h[19, 20] < 1.0  # nor the power line (y 20.5)
    assert h[34, 25] < 1.0  # nor the bridge deck (y 5.5)
    assert np.isnan(h).sum() == 0


def test_a_canopy_model_goes_first():
    from acr_map_generator.core import registry

    assert [p.info.id for p in registry.providers("canopy")][-1] == "pointcloud_chm"


def test_the_users_own_files_are_its_state(monkeypatch):
    cloud = FakeCloud()
    monkeypatch.setattr(fp, "_pointcloud", lambda area: cloud)
    assert fp.PointcloudCanopy().state(object()) is None  # the app downloads them: the step's params stay as they are
    cloud.state = lambda area: ["a.laz"]
    assert fp.PointcloudCanopy().state(object()) == ["a.laz"]
    monkeypatch.setattr(fp, "_pointcloud", lambda area: None)
    assert fp.PointcloudCanopy().state(object()) is None


def test_needs_ground_and_vegetation_classes(monkeypatch):
    bare = FakeCloud()
    bare.info = SourceInfo(id="b", kind="pointcloud", title="B", coverage="", licence="", attribution="",
                           classes=(2, 6))  # fmt: skip
    monkeypatch.setattr(fp.registry, "select", lambda kind, area: bare)
    assert fp._pointcloud(object()) is None
    monkeypatch.setattr(fp.registry, "select", lambda kind, area: FakeCloud())
    assert fp._pointcloud(object()) is not None
