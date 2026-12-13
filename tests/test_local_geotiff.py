"""Local terrain provider: tiny offline GeoTIFFs, no geographic downloads."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin

from acr_map_generator.core import manifest
from acr_map_generator.core.area import Area
from acr_map_generator.core.registry import get, select
from acr_map_generator.core.stage import LocalGeoTiffConfig, TerrainConfig, _local_geotiff_options
from acr_map_generator.pipeline import _corridor_params, _fetch, _vista_params
from acr_map_generator.process import corridor, vista
from acr_map_generator.process.corridor import _local_source_fingerprint

CRS = "EPSG:4083"


def write_tif(path: Path, data, *, x=500_000, y=3_200_000, res=10, crs=CRS, nodata=-9999):
    data = np.asarray(data, dtype=np.float32)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=data.shape[1],
        height=data.shape[0],
        count=1,
        dtype="float32",
        crs=crs,
        transform=from_origin(x, y, res, res),
        nodata=nodata,
    ) as dst:
        dst.write(data, 1)
    return path


def area(*, files=(), directory=None, root=None, paths=(), recursive=False, fingerprint="metadata", crs=CRS):
    root_path = Path(root).resolve() if root is not None else None

    def resolve(path):
        path = Path(path)
        if path.is_absolute():
            return path.resolve()
        return (root_path / path).resolve() if root_path is not None else path.resolve()

    return Area(
        "lp_ss1",
        "La Palma test",
        -17.95,
        28.5,
        -17.8,
        28.7,
        crs,
        10,
        sources={"terrain": "local_geotiff"},
        provider_options={
            "local_geotiff": {
                "files": [resolve(path) for path in files],
                "directory": resolve(directory) if directory is not None else None,
                "root": root_path,
                "paths": [resolve(path) for path in paths],
                "recursive": recursive,
                "pattern": "*.tif",
                "fingerprint": fingerprint,
                "vertical_reference": "unknown",
                "units": "m",
            }
        },
    )


def selected(a):
    return select("terrain", a)


def test_reads_one_local_geotiff_and_writes_float32(tmp_path):
    src = write_tif(tmp_path / "terrain.tif", [[10, 11], [12, 13]])
    a = area(files=[src])
    out = selected(a).fetch_bbox((500_000, 3_199_980, 500_020, 3_200_000), 10, tmp_path / "out.tif", CRS)
    with rasterio.open(out) as ds:
        assert ds.dtypes == ("float32",)
        np.testing.assert_allclose(ds.read(1), [[10, 11], [12, 13]])
        assert ds.crs.to_string() == CRS
    assert selected(a).provenance(a, (500_000, 3_199_980, 500_020, 3_200_000))["effective_resolution_m"] == 10


def test_unknown_or_non_metre_elevation_units_are_not_silently_used(tmp_path):
    src = write_tif(tmp_path / "terrain.tif", [[10, 11], [12, 13]])
    bbox = (500_000, 3_199_980, 500_020, 3_200_000)
    a = area(files=[src])
    a.provider_options["local_geotiff"]["units"] = "unknown"
    with pytest.raises(ValueError, match="expects metres and does not convert units"):
        selected(a).fetch_bbox(bbox, 10, tmp_path / "unknown.tif", CRS)
    a.provider_options["local_geotiff"]["units"] = "ft"
    with pytest.raises(ValueError, match="declares units 'ft'"):
        selected(a).fetch_bbox(bbox, 10, tmp_path / "feet.tif", CRS)


def test_root_relative_and_absolute_paths_handle_spaces_without_touching_sources(tmp_path):
    library = tmp_path / "external PNOA library"
    nested = library / "derived products" / "La Palma tiles"
    nested.mkdir(parents=True)
    src = write_tif(nested / "tile one.tiff", [[20, 21], [22, 23]])
    before = src.read_bytes()
    bbox = (500_000, 3_199_980, 500_020, 3_200_000)

    rooted = selected(area(root=library, paths=[Path("derived products")], recursive=True))
    out = rooted.fetch_bbox(bbox, 10, tmp_path / "output with spaces.tif", CRS)
    assert out.parent == tmp_path
    with rasterio.open(out) as ds:
        np.testing.assert_allclose(ds.read(1), [[20, 21], [22, 23]])
    assert src.read_bytes() == before

    absolute = selected(area(paths=[src]))
    out2 = absolute.fetch_bbox(bbox, 10, tmp_path / "absolute path result.tif", CRS)
    assert out2.is_file() and src.read_bytes() == before


def test_mosaics_adjacent_tiles_in_stable_spatial_order(tmp_path):
    right = write_tif(tmp_path / "b.tif", [[3, 4], [7, 8]], x=500_020)
    left = write_tif(tmp_path / "a.tif", [[1, 2], [5, 6]])
    out = selected(area(files=[right, left])).fetch_bbox(
        (500_000, 3_199_980, 500_040, 3_200_000), 10, tmp_path / "mosaic.tif", CRS
    )
    with rasterio.open(out) as ds:
        np.testing.assert_allclose(ds.read(1), [[1, 2, 3, 4], [5, 6, 7, 8]])


def test_overlap_uses_first_valid_pixel_by_casefolded_path(tmp_path):
    write_tif(tmp_path / "a.tif", [[1, -9999], [3, 4]])
    write_tif(tmp_path / "b.tif", [[8, 9], [10, 11]])
    out = selected(area(directory=tmp_path)).fetch_bbox(
        (500_000, 3_199_980, 500_020, 3_200_000), 10, tmp_path / "overlap.tif", CRS
    )
    with rasterio.open(out) as ds:
        np.testing.assert_allclose(ds.read(1), [[1, 9], [3, 4]])


def test_only_intersecting_tiles_are_selected(tmp_path):
    inside = write_tif(tmp_path / "inside.tif", [[7, 7], [7, 7]])
    write_tif(tmp_path / "far.tif", [[99, 99], [99, 99]], x=600_000)
    a = area(directory=tmp_path)
    matches = selected(a)._intersections(a, (500_000, 3_199_980, 500_020, 3_200_000))
    assert [m["path"] for m in matches] == [inside]


def test_reprojects_to_epsg_4083_and_preserves_constant_elevation(tmp_path):
    src = write_tif(tmp_path / "geographic.tif", np.full((20, 20), 125.5), x=-17.9, y=28.7, res=0.001, crs="EPSG:4326")
    cx, cy = Transformer.from_crs("EPSG:4326", CRS, always_xy=True).transform(-17.89, 28.69)
    out = selected(area(files=[src])).fetch_bbox(
        (cx - 50, cy - 50, cx + 50, cy + 50), 10, tmp_path / "projected.tif", CRS
    )
    with rasterio.open(out) as ds:
        assert ds.crs.to_string() == CRS
        values = ds.read(1)
        assert values.size and np.allclose(values, 125.5, atol=1e-3)


def test_nodata_in_a_source_is_filled_by_an_overlapping_tile(tmp_path):
    write_tif(tmp_path / "a.tif", [[1, -9999], [3, 4]])
    write_tif(tmp_path / "b.tif", [[8, 9], [10, 11]])
    out = selected(area(directory=tmp_path)).fetch_bbox(
        (500_000, 3_199_980, 500_020, 3_200_000), 10, tmp_path / "filled.tif", CRS
    )
    with rasterio.open(out) as ds:
        assert not np.ma.getmaskarray(ds.read(1, masked=True)).any()
        assert ds.read(1)[0, 1] == 9


def test_nodata_gap_fails_without_emitting_a_fake_complete_raster(tmp_path):
    src = write_tif(tmp_path / "gap.tif", [[1, -9999], [3, 4]])
    out = tmp_path / "gap_out.tif"
    with pytest.raises(RuntimeError, match="incomplete NoData coverage.*No elevations were invented"):
        selected(area(files=[src])).fetch_bbox((500_000, 3_199_980, 500_020, 3_200_000), 10, out, CRS)
    assert not out.exists()


def test_missing_invalid_and_nonintersecting_sources_have_descriptive_errors(tmp_path):
    missing = tmp_path / "missing.tif"
    with pytest.raises(FileNotFoundError, match="do not exist"):
        selected(area(files=[missing])).fetch_bbox((0, 0, 20, 20), 10, tmp_path / "x.tif", CRS)

    bad = tmp_path / "bad.tif"
    bad.write_text("not a raster", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid local terrain GeoTIFF"):
        selected(area(files=[bad])).fetch_bbox((0, 0, 20, 20), 10, tmp_path / "x.tif", CRS)

    no_crs = write_tif(tmp_path / "no_crs.tif", [[1, 1], [1, 1]], crs=None)
    with pytest.raises(ValueError, match="missing CRS"):
        selected(area(files=[no_crs])).fetch_bbox((500_000, 3_199_980, 500_020, 3_200_000), 10, tmp_path / "x.tif", CRS)

    far = write_tif(tmp_path / "far.tif", [[1, 1], [1, 1]], x=600_000)
    with pytest.raises(RuntimeError, match="has no coverage"):
        selected(area(files=[far])).fetch_bbox((500_000, 3_199_980, 500_020, 3_200_000), 10, tmp_path / "x.tif", CRS)
    with pytest.raises(ValueError, match="invalid requested terrain CRS"):
        selected(area(files=[far])).fetch_bbox((0, 0, 20, 20), 10, tmp_path / "x.tif", "EPSG:999999")


def test_provider_is_explicit_and_never_automatically_selected(tmp_path):
    src = write_tif(tmp_path / "terrain.tif", [[1, 1], [1, 1]])
    a = area(files=[src])
    assert selected(a).info.id == "local_geotiff"
    unpinned = Area(
        a.name, a.title, a.west, a.south, a.east, a.north, a.crs, a.resolution, provider_options=a.provider_options
    )
    assert not get("terrain", "local_geotiff").covers(unpinned)


def test_configuration_validates_paths_and_allows_explicit_epsg_4083(tmp_path):
    config = TerrainConfig.model_validate(
        {"crs": "EPSG:4083", "sources": {"terrain": "local_geotiff"}, "local_geotiff": {"directory": "D:/MDT/LaPalma"}}
    )
    assert config.crs == CRS and config.local_geotiff is not None
    with pytest.raises(ValueError, match=r"requires \[terrain.local_geotiff\]"):
        TerrainConfig.model_validate({"sources": {"terrain": "local_geotiff"}})
    with pytest.raises(ValueError, match="set paths, directory or files"):
        LocalGeoTiffConfig.model_validate({})
    resolved = _local_geotiff_options(
        LocalGeoTiffConfig.model_validate({"root": "../shared data", "paths": ["derived/MDT"], "recursive": True}),
        tmp_path,
    )
    assert resolved["root"] == (tmp_path / "../shared data").resolve()
    assert resolved["paths"] == [resolved["root"] / "derived" / "MDT"]
    assert resolved["recursive"] is True
    resolved = _local_geotiff_options(LocalGeoTiffConfig.model_validate({"directory": "../mdt"}), tmp_path)
    assert resolved["directory"] == (tmp_path / "../mdt").resolve()

    example = tomllib.loads(
        '[terrain]\ncrs = "EPSG:4083"\n[terrain.sources]\nterrain = "local_geotiff"\n'
        '[terrain.local_geotiff]\nroot = "D:/PNOA shared data"\npaths = ["derived/MDT La Palma"]\n'
        'recursive = true\nunits = "m"\n'
    )
    stage_terrain = TerrainConfig.model_validate(example["terrain"])
    assert stage_terrain.crs == CRS and stage_terrain.sources["terrain"] == "local_geotiff"
    assert stage_terrain.local_geotiff.recursive


def test_metadata_and_content_fingerprints_invalidate_all_terrain_caches(tmp_path):
    src = write_tif(tmp_path / "terrain.tif", [[1, 1], [1, 1]])
    a = area(files=[src])
    provider = selected(a)
    source_key_before = _local_source_fingerprint(provider, a)
    before = provider.params(a)
    before_corridor = _corridor_params(SimpleNamespace(area=a))
    before_vista = _vista_params(SimpleNamespace(area=a))

    write_tif(src, [[2, 2], [2, 2]])
    os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 2_000_000_000))
    after = provider.params(a)
    assert source_key_before != _local_source_fingerprint(selected(a), a)
    assert before != after
    assert before_corridor != _corridor_params(SimpleNamespace(area=a))
    assert before_vista != _vista_params(SimpleNamespace(area=a))

    content_area = area(files=[src], fingerprint="sha256")
    content_provider = selected(content_area)
    content_before = content_provider.params(content_area)
    stat = src.stat()
    write_tif(src, [[3, 3], [3, 3]])
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    content_after = content_provider.params(content_area)
    assert content_before["files"][0]["size"] == content_after["files"][0]["size"]
    assert content_before["files"][0]["mtime_ns"] == content_after["files"][0]["mtime_ns"]
    assert content_before["files"][0]["sha256"] != content_after["files"][0]["sha256"]

    added = write_tif(tmp_path / "added.tif", [[4, 4], [4, 4]])
    a.provider_options["local_geotiff"]["files"].append(added)
    assert after != selected(a).params(a)
    a.provider_options["local_geotiff"]["files"].remove(added)
    assert after == selected(a).params(a)


def test_changed_local_source_forces_corridor_tiles_to_be_refetched(tmp_path, monkeypatch):
    src = write_tif(tmp_path / "terrain.tif", [[1, 1], [1, 1]])
    a = area(files=[src])
    a = Area(
        a.name,
        a.title,
        a.west,
        a.south,
        a.east,
        a.north,
        a.crs,
        a.resolution,
        sources=a.sources,
        provider_options=a.provider_options,
        root=tmp_path,
    )
    monkeypatch.setattr(corridor.manifest, "layer_path", lambda *_: tmp_path / "reach.geojson")
    monkeypatch.setattr(corridor.manifest, "record", lambda *args, **kwargs: None)
    monkeypatch.setattr(corridor, "read_line", lambda *_: np.array([[0, 0], [1, 1]], dtype=float))
    monkeypatch.setattr(corridor, "route_tiles", lambda *_: [(0, 0)])
    monkeypatch.setattr("acr_map_generator.process.junctions.side_road_lines", lambda _: [])
    monkeypatch.setattr(corridor, "tile_fits", lambda path, *_: path.exists())
    monkeypatch.setattr("acr_map_generator.sources.terrain.local_geotiff.LocalGeoTiff.provenance", lambda *args: {})
    fetches = []

    def fake_fetch_bbox(self, bbox, res, out, crs, quiet=True):
        fetches.append(out)
        out.touch()
        return out

    monkeypatch.setattr("acr_map_generator.sources.terrain.local_geotiff.LocalGeoTiff.fetch_bbox", fake_fetch_bbox)
    stage = SimpleNamespace(area=a, name="lp_ss1")
    corridor.fetch_corridor(stage)
    corridor.fetch_corridor(stage)
    assert len(fetches) == 1  # matching source fingerprint reuses the already fetched tile

    before = src.stat()
    write_tif(src, [[2, 2], [2, 2]])
    os.utime(src, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))
    corridor.fetch_corridor(stage)
    assert len(fetches) == 2  # the geometry still fits, but changed inputs invalidate the tile cache


def test_synthetic_terrain_corridor_and_vista_flow(tmp_path, monkeypatch):
    lon, lat = -17.9, 28.65
    cx, cy = Transformer.from_crs("EPSG:4326", CRS, always_xy=True).transform(lon, lat)
    library = tmp_path / "shared PNOA library"
    source_dir = library / "derived MDT"
    source_dir.mkdir(parents=True)
    src = write_tif(source_dir / "local elevation.tif", np.full((200, 200), 180.0), x=cx - 500, y=cy + 500, res=5)
    original = src.read_bytes()
    a = Area(
        "lp_ss1",
        "Hola El Paso synthetic",
        lon - 0.001,
        lat - 0.001,
        lon + 0.001,
        lat + 0.001,
        CRS,
        10,
        sources={"terrain": "local_geotiff"},
        provider_options={
            "local_geotiff": {
                "root": library,
                "paths": [library / "derived MDT"],
                "recursive": True,
                "pattern": "*.tif",
                "files": [],
                "directory": None,
                "fingerprint": "metadata",
                "vertical_reference": "unknown",
                "units": "m",
                "source": "Synthetic test DTM",
                "product_date": "2026-01",
                "product_coverage": "test extent",
                "licence": "test only",
                "attribution": "synthetic data",
            }
        },
        root=tmp_path / "build",
    )
    stage = SimpleNamespace(area=a, name="lp_ss1")
    route = np.array([[cx - 50, cy], [cx + 50, cy]], dtype=float)
    route_path = tmp_path / "reach.geojson"
    monkeypatch.setattr(manifest, "layer_path", lambda *_: route_path)
    monkeypatch.setattr(corridor, "read_line", lambda *_: route)
    monkeypatch.setattr(vista, "read_line", lambda *_: route)
    monkeypatch.setattr("acr_map_generator.process.junctions.side_road_lines", lambda _: [])

    base = _fetch("terrain")(stage)
    fine_index = corridor.fetch_corridor(stage)
    far = vista.fetch_vista(stage, margin=20, res=10)

    with rasterio.open(base) as ds:
        assert ds.crs.to_string() == CRS and ds.dtypes == ("float32",)
        assert np.allclose(ds.read(1), 180.0)
    fine = json.loads(fine_index.read_text(encoding="utf-8"))
    assert fine["tiles"] and fine["source_fingerprint"]
    assert far.is_file()
    layers = manifest.load(a)["layers"]
    assert {"terrain", "terrain_fine", "terrain_vista"} <= set(layers)
    assert all(layer["sources"][0]["path"] == str(src) for layer in layers.values() if "sources" in layer)
    assert layers["terrain"]["source_metadata"]["source"] == "Synthetic test DTM"
    assert src.read_bytes() == original
