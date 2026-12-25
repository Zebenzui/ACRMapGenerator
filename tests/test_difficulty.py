"""The menu's difficulty estimated from a Stage IR (export/difficulty.py, #415)."""

import pytest

from acr_map_generator.export import difficulty as D

# the game's stages with pacenotes: tight and corner calls per km of the timed length, the road's width (m) and the
# game's DifficultyLevel (DT_TracksVariants); all tarmac, but Hafren South (gravel), held out of the fit
GAME = [
    ("Bollene F", 4.40, 13.02, 7.1, 9),
    ("Bollene R", 4.84, 12.80, 7.1, 9),
    ("Munster F", 1.07, 7.67, 4.3, 6),
    ("Munster R", 1.07, 8.74, 4.3, 5),
    ("Saverne F", 0.77, 7.80, 4.3, 5),
    ("Saverne R", 1.32, 7.36, 4.3, 5),
    ("Sisteron F", 3.05, 11.83, 5.5, 8),
    ("Sisteron R", 2.98, 11.53, 5.5, 8),
    ("Hafren South F", 2.29, 11.67, 4.5, 7),
]


def test_the_game_stages_seven_exact_and_all_within_one():
    got = [(D.level_of(t, c, 0.0, 0, w), game) for _, t, c, w, game in GAME]
    assert sum(a == b for a, b in got) == 7
    assert all(abs(a - b) <= 1 for a, b in got)


def test_caps_clamp_and_rounding():
    assert D.level_of(50, 100, 1.0, 3, 3.0) == 10  # capped terms, snow, change, narrow: 10 at most
    assert D.level_of(0, 0, 0, 0, None) == 2  # 1.8 rounds to 2
    assert D.round_half_up(2.5) == 3 and D.round_half_up(3.49) == 3
    assert D.level_of(0, 4, 0, 0, 6.0) == 3  # an open road: Easy
    assert [D.band(n) for n in (1, 3, 4, 7, 8, 10)] == ["Easy", "Easy", "Medium", "Medium", "Hard", "Hard"]


def _ir(calls, length_m=2000.0, widths=(5.0,) * 5, segments=None, mix=None):
    return {
        "length_m": length_m,
        "pacenotes": {"tokens": [{"kind": "corner", "severity": s} for s in calls] + [{"kind": "distance"}]},
        "gates": [{"distance": i * 10.0, "width": w} for i, w in enumerate(widths)],
        "timing": [{"type": "start", "gate": 0}, {"type": "finish", "gate": len(widths) - 1}],
        "surface_segments": segments or [],
        "surface_mix": mix or {"Gravel": 100},
    }


def test_of_counts_the_calls_per_km_and_reads_the_road():
    d = D.of(_ir(["2", "hairpin", "4", "5", "square", "flat"]))
    assert d["tight_per_km"] == 1.5 and d["corners_per_km"] == 3.0  # 3 tight and 6 corners on 2 km
    assert d["width_m"] == 5.0 and d["changes"] == 0 and d["snow_share"] == 0
    assert d["level"] == D.level_of(1.5, 3.0, 0, 0, 5.0) and d["band"] == D.band(d["level"])
    assert d["inferred"] == ["snow_share", "changes", "width_m"]


def test_of_counts_surface_changes_by_kind_within_the_timed_length():
    segs = [
        {"surface": "Asphalt", "from_start_m": 0, "to_start_m": 500},
        {"surface": "Concrete", "from_start_m": 500, "to_start_m": 900},  # tarmac too: no change
        {"surface": "GravelFine", "from_start_m": 900, "to_start_m": 2000},
        {"surface": "Asphalt", "from_start_m": 2000, "to_start_m": 2000},  # after the finish
    ]
    assert D.of(_ir([], segments=segs))["changes"] == 1
    assert D.of(_ir([], widths=(3.0, 3.5, 3.9)))["width_m"] == 3.5
    assert D.of(_ir([], mix={"Snow": 60, "Gravel": 40}))["snow_share"] == 0.6


@pytest.mark.parametrize("ir", [{"length_m": 0, "pacenotes": {"tokens": []}}, {"length_m": 1000}])
def test_no_estimate_without_pacenotes_or_a_length(ir):
    assert D.of(ir) is None
