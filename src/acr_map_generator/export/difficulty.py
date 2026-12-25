"""A stage's difficulty in the game's menu (DT_TracksVariants.DifficultyLevel, 1-10), estimated from its Stage IR (#415).

The game sets it per track, by hand; there is no formula to copy. This one is fitted on the game's own stages, from what
their pacenotes say (the four tarmac tracks both ways, least squares; Hafren South, gravel, held out):

    raw = 1.8 + 0.55 * min(tight per km, 5) + 0.37 * min(corners per km, 14)
          + 2.5 * snow share + 0.5 * [a surface change] + 0.5 * [median road width < 4 m]
    level = clamp(round half up(raw), 1, 10)

- tight: the calls of severity 1 and 2, hairpins, open hairpins and squares; corners: every corner call. Per km of the
  timed length.
- On the nine stages with pacenotes it gives seven exact and all nine within one step (tests/test_difficulty.py); the
  two misses are Munster's two ways, which the game sets one apart (uphill 6, downhill 5) with the same corners.
  Leaving one track out gives about one step: an estimate, ±1.
- The snow, surface change and width terms rest on no snow or gravel pacenotes yet (Sweden is 9 on every stage, Elatia
  with its tarmac 4 against Loutraki's 3, no road of the game is under 4 m): marked "inferred" in the IR.
- Length plays no part: the game gives a track's short and long stages the same value.

The location's value (DT_TracksLocations.DifficultyLevelData) is the mean of its stages rounded half up, with its band
(Easy 1-3, Medium 4-7, Hard 8-10, DT_TracksDifficultiesRanges): this gives all six of the game's locations. The builder
works it out (MenuInfo.cs); location_level here is the same rule, for the app's preview."""

from __future__ import annotations

import math
import re
import statistics

BASE = 1.8
TIGHT_WEIGHT, TIGHT_CAP = 0.55, 5.0  # per km
CORNER_WEIGHT, CORNER_CAP = 0.37, 14.0  # per km
SNOW_WEIGHT = 2.5  # inferred
CHANGE_WEIGHT = 0.5  # inferred
NARROW_WEIGHT, NARROW_M = 0.5, 4.0  # inferred
TIGHT = frozenset({"1", "2", "hairpin", "open_hairpin", "square"})
BANDS = (("Easy", 1, 3), ("Medium", 4, 7), ("Hard", 8, 10))  # DT_TracksDifficultiesRanges


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def band(level: int) -> str:
    """The menu's band of a level (Easy, Medium, Hard)."""
    return next(name for name, lo, hi in BANDS if lo <= level <= hi)


def level_of(tight_per_km: float, corners_per_km: float, snow_share: float, changes: int, width_m: float | None) -> int:
    raw = (
        BASE
        + TIGHT_WEIGHT * min(tight_per_km, TIGHT_CAP)
        + CORNER_WEIGHT * min(corners_per_km, CORNER_CAP)
        + SNOW_WEIGHT * snow_share
        + CHANGE_WEIGHT * (changes > 0)
        + NARROW_WEIGHT * (width_m is not None and width_m < NARROW_M)
    )
    return max(1, min(10, round_half_up(raw)))


def kind_of(surface: str) -> str:
    """The kind of an ACR physical material name, as the builder reads it (MenuSurfaces.KindOf, gen-ir-spec.ps1)."""
    if re.search(r"(?i)asphalt|tarmac|concrete|cobble|paved", surface):
        return "Tarmac"
    if re.search(r"(?i)snow|ice", surface):
        return "Snow"
    return "Gravel"


def of(ir: dict) -> dict | None:
    """The stage's difficulty from its Stage IR (pacenotes, gates, timing, surface_mix, surface_segments, length_m):
    {level, band, tight_per_km, corners_per_km, snow_share, changes, width_m, inferred}; None without pacenotes or a
    length."""
    length_km = float(ir.get("length_m") or 0) / 1000
    tokens = (ir.get("pacenotes") or {}).get("tokens")
    if length_km <= 0 or tokens is None:
        return None
    corners = [t for t in tokens if t.get("kind") == "corner"]
    tight = sum(1 for t in corners if str(t.get("severity")) in TIGHT)
    mix = ir.get("surface_mix") or {}
    snow = float(mix.get("Snow") or 0) / 100
    kinds = [
        kind_of(str(s.get("surface") or ""))
        for s in ir.get("surface_segments") or []
        if float(s.get("to_start_m", 0)) > float(s.get("from_start_m", 0))  # within the timed length
    ]
    changes = sum(1 for a, b in zip(kinds, kinds[1:], strict=False) if a != b)
    width = None
    try:
        timing = ir["timing"]
        g0 = next(int(t["gate"]) for t in timing if t["type"] == "start")
        g1 = next(int(t["gate"]) for t in timing if t["type"] == "finish")
        widths = [float(g["width"]) for g in ir["gates"][g0 : g1 + 1] if g.get("width") is not None]
        width = statistics.median(widths) if widths else None
    except (KeyError, StopIteration, TypeError, ValueError):
        pass
    tpk, cpk = tight / length_km, len(corners) / length_km
    level = level_of(tpk, cpk, snow, changes, width)
    return {
        "level": level,
        "band": band(level),
        "tight_per_km": round(tpk, 2),
        "corners_per_km": round(cpk, 2),
        "snow_share": round(snow, 3),
        "changes": changes,
        "width_m": round(width, 2) if width is not None else None,
        "inferred": ["snow_share", "changes", "width_m"],  # terms no snow or gravel pacenotes set yet
    }


def location_level(levels: list[int]) -> int | None:
    """The location's value: the mean of its stages' levels rounded half up (MenuInfo.cs); None without any."""
    return round_half_up(sum(levels) / len(levels)) if levels else None
