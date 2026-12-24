"""The canopy step where the server of the canopy height model fails: made from the point cloud, if there is one."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from acr_map_generator import pipeline
from acr_map_generator.core import manifest, registry
from acr_map_generator.core.area import Area
from acr_map_generator.core.registry import SourceInfo
from acr_map_generator.process import canopy, junctions
from acr_map_generator.sources.canopy import from_pointcloud as fp

X, Y = 570_000.0, 240_000.0


def write(out, bbox, value):
    n = int(bbox[2] - bbox[0])
    with rasterio.open(out, "w", driver="GTiff", width=n, height=n, count=1, dtype="float32", crs="EPSG:2180",
                       transform=from_origin(bbox[0], bbox[3], 1, 1)) as dst:  # fmt: skip
        dst.write(np.full((n, n), value, np.float32), 1)


class Model:
    info = SourceInfo(id="model", kind="canopy", title="Model", coverage="", licence="M", attribution="M")

    def __init__(self, down):
        self.down, self.asked = down, 0

    def covers(self, area):
        return True

    def fetch_bbox(self, bbox, res, out, crs, quiet=True):
        self.asked += 1
        if self.down:
            raise RuntimeError("no answer")
        write(out, bbox, 5)


@pytest.fixture
def stage(tmp_path, monkeypatch):
    area = Area("p", "p", 19.95, 49.95, 19.99, 49.99, "EPSG:2180", 1.0, root=tmp_path)
    monkeypatch.setattr(manifest, "layer_path", lambda a, kind: "line")
    monkeypatch.setattr(canopy, "read_line", lambda f: np.array([[X, Y, 0], [X + 600, Y, 0]]))
    monkeypatch.setattr(junctions, "side_road_lines", lambda st, layer=None: [])
    return SimpleNamespace(area=area, name="p")


def use(monkeypatch, model, cloud):
    monkeypatch.setattr(registry, "select", lambda kind, area, provider_id=None: model)
    pc = SimpleNamespace(
        info=SourceInfo(id="pc", kind="pointcloud", title="PC", coverage="", licence="L", attribution="A")
    )
    monkeypatch.setattr(fp, "_pointcloud", lambda area: pc if cloud else None)

    def tiles(self, area, keys, near, band, res, tile, overlap, out_dir):
        for k in keys:
            write(out_dir / f"tile_{k[0]}_{k[1]}.tif", canopy._box(*k), 9)

    monkeypatch.setattr(fp.PointcloudCanopy, "fetch_tiles", tiles)


def values(index):
    out = set()
    for t in json.loads(index.read_text())["tiles"]:
        with rasterio.open(index.parent / t["file"]) as src:
            out |= set(np.unique(src.read(1)))
    return out


def test_the_model_where_it_answers(stage, monkeypatch):
    use(monkeypatch, Model(down=False), cloud=True)
    assert values(canopy.fetch_canopy(stage)) == {5}
    layer = manifest.load(stage.area)["layers"]["canopy"]
    assert layer["provider"] == "model" and "fallback_from" not in layer


def test_the_point_cloud_where_the_server_fails(stage, monkeypatch, capsys):
    model = Model(down=True)
    use(monkeypatch, model, cloud=True)
    assert values(canopy.fetch_canopy(stage)) == {9}
    layer = manifest.load(stage.area)["layers"]["canopy"]
    assert (layer["provider"], layer["fallback_from"]) == ("pointcloud_chm", "model")
    assert (layer["licence"], layer["attribution"]) == ("L", "A")
    assert "model failed (no answer)" in capsys.readouterr().out
    assert pipeline.source_changed(stage, "canopy", "canopy") is None  # the slow server is not waited for each build
    model.down = False  # fetched again: none of the point cloud's tiles is taken for the model's
    assert values(canopy.fetch_canopy(stage)) == {5}


def test_without_a_point_cloud_the_failure_is_told(stage, monkeypatch):
    use(monkeypatch, Model(down=True), cloud=False)
    with pytest.raises(RuntimeError, match="no answer"):
        canopy.fetch_canopy(stage)
