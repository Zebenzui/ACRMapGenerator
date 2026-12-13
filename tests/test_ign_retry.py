"""IGN requests try again after a timeout or a dropped connection, not only after an error answer."""

from __future__ import annotations

from io import BytesIO

import numpy as np
import pytest
import rasterio
import requests

from acr_map_generator.sources.imagery import ign_bdortho
from acr_map_generator.sources.terrain import ign_lidarhd


class _Resp:
    def __init__(self, content: bytes, ctype: str = "image/geotiff", status: int = 200):
        self.content, self.status_code, self.ok = content, status, status == 200
        self.headers = {"content-type": ctype}
        self.text = ""


def _geotiff() -> bytes:
    buf = BytesIO()
    with rasterio.open(buf, "w", driver="GTiff", width=2, height=2, count=1, dtype="float32") as dst:
        dst.write(np.full((1, 2, 2), 7.0, dtype=np.float32))
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)


def _flaky(monkeypatch, module, answer):
    calls = []

    def get(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ReadTimeout("slow")
        if len(calls) == 2:
            raise requests.ConnectionError("dropped")
        return answer

    monkeypatch.setattr(module.requests, "get", get)
    return calls


def test_wms_tile_retries_after_timeout(monkeypatch):
    calls = _flaky(monkeypatch, ign_lidarhd, _Resp(_geotiff()))
    tile = ign_lidarhd._get_tile(0, 0, 1, 1, 2, 2)
    assert len(calls) == 3 and float(tile[0, 0]) == 7.0


def test_wms_tile_gives_up_after_four_timeouts(monkeypatch):
    def get(*a, **k):
        raise requests.ReadTimeout("slow")

    monkeypatch.setattr(ign_lidarhd.requests, "get", get)
    with pytest.raises(RuntimeError, match="after 4 tries"):
        ign_lidarhd._get_tile(0, 0, 1, 1, 2, 2)


def test_bdortho_retries_after_timeout(monkeypatch):
    calls = _flaky(monkeypatch, ign_bdortho, _Resp(b"jpeg", "image/jpeg"))
    assert ign_bdortho.IgnBdOrtho().fetch_jpeg((0, 0, 1, 1), 2) == b"jpeg"
    assert len(calls) == 3


def test_copc_reader_retries_after_timeout(monkeypatch, tmp_path):
    from acr_map_generator.core import copc

    calls = _flaky(monkeypatch, copc, _Resp(b"chunk", "application/octet-stream"))
    assert copc.Reader().get("https://example.invalid/a.copc.laz", tmp_path, store=False) == b"chunk"
    assert len(calls) == 3
