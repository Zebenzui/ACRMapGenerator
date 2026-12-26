"""The replay's cameras for the app's map and 3D view (5 · Cameras): where the last build's Stage IR has them, or, with
others set by hand since, where the next build will place them (export/replay_cameras.py, the same code)."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from ..core.replay import HIGHEST, LOWEST, ReplayConfig
from ..export import replay_cameras as rc
from . import view_cache

LINE_M = 4.0  # m between the points of the line the app gets, about

_lock = threading.Lock()  # one at a time: the page asks from several threads, and the first reads the whole scene
# the last stage shown (its Stage IR, as built then; its road's line for the page): some 200 MB, so that a change takes a
# tenth of a second, not ten
_last: tuple[tuple, rc.Placer, dict] | None = None
_drives: dict[str, tuple[rc.Placer, dict]] = {}  # its variants' (by name), while it is the one shown


def _placer(path: Path) -> tuple[str, rc.Placer, dict]:
    """The Stage IR at `path`, kept while it is the one shown and not built again: which build (a stamp), its cameras and
    its road's line."""
    global _last
    key = (path, path.stat().st_mtime_ns)
    if _last is None or _last[0] != key:
        _last = None  # the one before goes first
        _drives.clear()
        p = rc.Placer(path.parent)
        _last = key, p, _line(p)
    return str(key[1]), _last[1], _last[2]


def _line(p: rc.Placer) -> dict:
    m = np.linspace(0, p.road.length, max(2, round(p.road.length / LINE_M) + 1))
    line = p.road.at(m)[:, :3]
    return {"m": m.round(2).tolist(), "lonlat": p.lonlat(line[:, [0, 2]]), "xyz": line.round(2).tolist()}


def _drive(full: rc.Placer, file: str, name: str) -> tuple[rc.Placer, dict]:
    """A variant's cameras (rc.VariantPlacer) and its road's line, kept with the full stage's."""
    if name not in _drives:
        vp = rc.VariantPlacer(full, file)
        _drives[name] = vp, _line(vp)
    return _drives[name]


def replay_view(st, hand: ReplayConfig | None = None, line: bool = True, drive: str | None = None) -> dict:
    """The cameras of a stage with those set by hand (`hand`; the stage file's without): {built, ir (which build),
    length_m, start_m, finish_m, line {m, lonlat, xyz} (not with line=False: the page has it from that build), cameras
    [{from_m, to_m, at_m, side, at [lon, lat], position, over_road, seen, fixed}], by_hand ([replay] as it is), gaps,
    coverage, left_out, in_build: the last build placed its cameras with these same ones}. Distances are the Stage IR's,
    xyz its coordinates. drive: one of the stage's [[variants]] (by name): its cameras along its own road (its stage.json
    beside the full stage's; "drive_built": False before Build made it), its own set by hand (core.replay.hand_of);
    distances along its road, as it is driven."""
    from ..core.replay import hand_of
    from .map_views import drive_file

    path = next((p for p in view_cache.ir_paths(st) if p.exists()), None)
    if path is None:
        return {"built": False}
    hand = hand_of(st.config, drive) if hand is None else hand
    with _lock:  # (the converters are the Stage IR's too)
        ir, p, road_line = _placer(path)
        if drive:
            dp = drive_file(path, p.ir, drive)
            if dp is None:
                return {"built": True, "drive": drive, "drive_built": False, "by_hand": hand.model_dump(mode="json")}
            p, road_line = _drive(p, str(dp.relative_to(path.parent)), drive)
        out = p.placed(hand)
        cams = out["cameras"]
        pos = np.array([c["position"] for c in cams]).reshape(-1, 3)
        ats = p.lonlat(pos[:, [0, 2]])
    road = p.road
    y = road.at(np.array([c["at_m"] for c in cams]))[:, 1]
    till = [c["from_m"] for c in cams[1:]] + [road.length]
    timing = {t["type"]: t["distance"] for t in p.ir.get("timing", []) if t["type"] in ("start", "finish")}
    return {
        "built": True,
        **({"drive": drive, "drive_built": True} if drive else {}),
        "ir": ir,
        "length_m": road.length,
        "start_m": timing.get("start", 0.0),
        "finish_m": timing.get("finish", road.length),
        **({"line": road_line} if line else {}),
        "cameras": [
            c | {"to_m": b, "at": at, "over_road": round(float(h), 2)}
            for c, b, at, h in zip(cams, till, ats, pos[:, 1] - y, strict=True)
        ],
        "by_hand": hand.model_dump(mode="json"),
        "in_build": rc.built_hand(p.folder) == hand.model_dump(mode="json"),
        **{k: out[k] for k in ("gaps", "coverage", "left_out")},
    }


def copied(st, name: str) -> ReplayConfig:
    """The cameras a new variant `name` starts with (#537): the full stage's, those its last build placed (its file, not
    placed again; only when it was built with those set by hand now: others round other ones, or one turned off since,
    are not taken) and those set by hand now, and its places turned off, the ones beside the variant's road (its start
    to its stop, as it is built), all set by hand: from then on its own. None to copy (nothing built or set, or none
    beside): none set, the build places them all along its road."""
    from pyproj import Transformer

    from ..export.rally import Track
    from ..export.stage_ir import _read_road, _section
    from ..export.variants import place_variant

    v = next((v for v in st.config.variants if v.name == name), None)
    if v is None:
        return ReplayConfig()
    path = next((p for p in view_cache.ir_paths(st) if p.exists()), None)
    cams = []
    if path is not None and rc.built_hand(path.parent) == st.config.replay.model_dump(mode="json"):
        with _lock:
            _, p, _ = _placer(path)
            built = [c for c in rc.built_cameras(p.folder) if c.get("fixed") is None]
            if built:
                pos = np.array([c["position"] for c in built]).reshape(-1, 3)
                y = p.road.at(np.array([c["at_m"] for c in built]))[:, 1]
                h = np.clip(pos[:, 1] - y, LOWEST, HIGHEST).round(2)
                cams = list(zip(p.lonlat(pos[:, [0, 2]]), h.tolist(), strict=True))
    cams += [(tuple(c.at), c.over_road) for c in st.config.replay.cameras]
    off = [tuple(q) for q in st.config.replay.off]
    if not cams and not off:
        return ReplayConfig()
    road = _read_road(st)
    d = place_variant(st, road, _section(st, road, None, None), v)
    track = Track(d.road.cl, (d.road.hl, d.road.hr), d.road.cf, None)  # (where they lie only: no ground)
    to = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)

    def beside(points: list) -> np.ndarray:
        if not points:
            return np.zeros(0, bool)
        xy = np.column_stack(to.transform(*np.array(points, float).T))
        m, _, edge = track.locate(xy)
        return (m >= d.sec.s0) & (m <= d.sec.s1) & (edge < rc.BAND_M)

    keep_c, keep_o = beside([at for at, _ in cams]), beside(off)
    return ReplayConfig(
        cameras=[{"at": tuple(at), "over_road": h} for (at, h), k in zip(cams, keep_c) if k],
        off=[p for p, k in zip(off, keep_o) if k],
    )
