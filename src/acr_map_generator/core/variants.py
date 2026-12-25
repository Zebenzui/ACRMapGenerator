"""The stage's other ways to drive it ([[variants]], core.stage.StageVariant): where their points fall on the road, the
checks, and the app's editing of them (1 · Route, under the stage). export/variants.py builds them, by the same rules."""

from __future__ import annotations

import tomllib
from collections.abc import Iterable
from itertools import chain, count

import numpy as np

from .curve import arc_length
from .placement import MAX_OFF_M, MIN_AFTER_STOP_M, MIN_RUN_UP_M, PlacementError, TimingPlan, place_points, project
from .section import RUN_UP, default_finish, kept_road

MIN_LENGTH = 200.0  # m from start to finish
STOP_ROOM = (
    140.0  # m after the finish that the stop zone needs without a stop of its own (Hafren South: 125 m after it)
)
MARGIN = 10.0  # m: the app's limits stay this far inside the build's, which measures the road anew
SAME_M = 100.0  # m: a variant with both ends this near another's, the other way round, is its reverse already
KEYS = ("name", "label", "reverse", "start", "splits", "finish", "stop")  # what the app changes; pacenotes: by hand


def named_points(v) -> dict:
    """The points a variant gives itself, {start, split 1.., finish, stop}, in order of driving."""
    named = {
        "start": v.start,
        **{f"split {i + 1}": p for i, p in enumerate(v.splits)},
        "finish": v.finish,
        "stop": v.stop,
    }
    return {n: p for n, p in named.items() if p is not None}


def as_driven(built: tuple[float, float], length: float, reverse: bool) -> tuple[float, float]:
    """A part of the route (m along it) in metres along the way a variant is driven."""
    return (length - built[1], length - built[0]) if reverse else built


def place(stage, v, cl_xy, s, main: TimingPlan, built: tuple[float, float]) -> dict[str, float]:
    """A variant's points as the build has them (filled), m along the road as it is driven (cl_xy, s: turned round for the
    other direction); main, built: the full stage's points and the road built, along the route. PlacementError: they are
    out of order, or the road built leaves no room for them."""
    given, length = named_points(v), float(s[-1])
    m = place_points(stage, [(p.lon, p.lat) for p in given.values()], cl_xy, s, what=f"variants.{v.name}")
    room = as_driven(built, length, v.reverse)
    at = filled(dict(zip(given, m)), main, length, room, v.reverse)
    if wrong := problem(at, room, v.reverse):
        raise PlacementError(f"{stage.name}: variant {v.name}: {wrong}")
    return at


def _ends(room: tuple[float, float], stop: bool, margin: float = 0.0) -> tuple[float, float]:
    """The earliest a start may be, and the latest the last point: the stop zone (stop), or the finish without one."""
    return room[0] + MIN_RUN_UP_M + margin, room[1] - (MIN_AFTER_STOP_M if stop else STOP_ROOM) - margin


def filled(at: dict[str, float], main: TimingPlan, length: float, room: tuple[float, float], reverse: bool) -> dict:
    """A variant's points {start, split 1.., finish, stop: m along the road as it is driven}, in order of driving, with what it
    does not say: the full stage's own points (main), or, driven the other way, the opposite ones, moved onto the road
    (room: the part of it built, the same way) when there is too little before the start or after the finish."""
    first, last = _ends(room, "stop" in at)
    at = dict(at)
    if "start" not in at:
        at["start"] = max(length - main.finish, first) if reverse else main.start
    if "finish" not in at:
        if reverse:
            at["finish"] = min(length - main.start, last)
            if "stop" in at:
                at["finish"] = min(at["finish"], at["stop"] - MIN_AFTER_STOP_M)
        else:
            at["finish"] = main.finish
            if "stop" not in at and main.stop is not None:
                at["stop"] = main.stop
    names = ["start", *(n for n in at if n.startswith("split")), "finish", *(["stop"] if "stop" in at else [])]
    return {n: at[n] for n in names}


def full_turned(ways: Iterable[tuple], main: TimingPlan, built: tuple[float, float], length: float):
    """The stage's reverse among its variants: the first driven the other way over (nearly) all of the full stage, or None.
    ways: each (the variant, its points as filled, or None when it cannot be placed); main, built: the full stage's points
    and the road built, along the route. The shorter reversed ones take its changed calls, as those driven the stage's way
    take the full stage's."""
    whole = filled({}, main, length, as_driven(built, length, True), True)
    for v, at in ways:
        if v.reverse and at and all(abs(at[n] - whole[n]) < SAME_M for n in ("start", "finish")):
            return v
    return None


def problem(at: dict[str, float], room: tuple[float, float], reverse: bool) -> str | None:
    """What keeps a variant with these points (filled) from being built, or None."""
    lo, hi = room
    start, finish, stop = at["start"], at["finish"], at.get("stop")
    order = list(at.items())
    if any(b[1] <= a[1] for a, b in zip(order, order[1:])):
        got = ", ".join(f"{n} {m:.0f} m" for n, m in order)
        way = "from the route's end" if reverse else "along the route"
        return f"timing points out of order {way} ({got})"
    if finish - start < MIN_LENGTH:
        return f"{finish - start:.0f} m from start to finish (at least {MIN_LENGTH:.0f})"
    if start - lo < MIN_RUN_UP_M - 1e-6:
        return f"only {max(start - lo, 0):.0f} m of the stage's road before its start (need {MIN_RUN_UP_M:.0f})"
    left = hi - (finish if stop is None else stop)
    need = STOP_ROOM if stop is None else MIN_AFTER_STOP_M
    if left < need - 1e-6:
        last = "finish" if stop is None else "stop"
        return f"only {max(left, 0):.0f} m of the stage's road after its {last} (need {need:.0f})"
    return None


def limits(at: dict[str, float], given, room: tuple[float, float]) -> dict[str, tuple[float, float]]:
    """How far each of a variant's points (filled; given: those it says itself) may go along the road as it is driven, the
    others where they are, for the build to take it (problem). With no place left between the others, as far as the road goes."""
    own_stop = "stop" in given  # else a finish that is moved has none (filled), and needs its room
    out = {}
    names = list(at)
    for i, n in enumerate(names):
        a, b = _ends(room, own_stop or n == "stop", MARGIN)
        whole = (a, max(a, b))
        if i:
            a = max(a, at[names[i - 1]] + MARGIN)
        if i + 1 < len(names) and (n != "finish" or own_stop):
            b = min(b, at[names[i + 1]] - MARGIN)
        if n == "start":
            b = min(b, at["finish"] - MIN_LENGTH - MARGIN)
        elif n == "finish":
            a = max(a, at["start"] + MIN_LENGTH + MARGIN)
        out[n] = (a, b) if a <= b else whole
    return out


def turned(at: dict[str, float], length: float, room: tuple[float, float]) -> tuple[float, list[float], float]:
    """The same part of the road driven the other way: its start, splits and finish along that way (a variant's points and
    room as it is driven), moved in where the road leaves too little before the new start or after the new finish. Its stop
    is not kept."""
    first, last = _ends(as_driven(room, length, True), False, MARGIN)
    start, finish = max(length - at["finish"], first), min(length - at["start"], last)
    splits = sorted(length - m for n, m in at.items() if n.startswith("split"))
    return start, splits if all(start < m < finish for m in splits) else [], finish  # (no splits: 1/3 and 2/3)


def set_text(
    text: str,
    variants: list[dict],
    reserved: Iterable[str] = (),
    rally: dict[str, list[dict] | None] | None = None,
    replay: dict | None = None,
) -> str:
    """Stage-file text with these [[variants]] ([]: none), checked as the build checks them. Each {name?, label, reverse,
    start, splits, finish, stop, turned_of?} (points {lat, lon}); one without a name gets one (turned_of: the name of the one
    it is the other direction of) that no other has and none of reserved (names calls changed by hand are kept under, in
    the pacenotes file: a new variant must not take a removed one's). A variant's calls changed by hand (pacenotes) and
    its own rally day items (rally, 3 · Props) stay with its name; a new one has neither; a named one the text no longer
    has (a removed one brought back by Undo) gets the pacenotes and the rally it is given, as view() gave them.
    rally: {name: its items, None: none placed} set for those variants (set_rally). Its own replay cameras (replay, 5 ·
    Cameras) stay with its name as its rally does; replay: {name: ReplayConfig, None: the full stage's} set for those
    (set_replay)."""
    from ..process.route_import import _point, _toml_str, replace_blocks
    from .rally import line
    from .replay import rows
    from .stage import MAX_VARIANTS, StageError, StageVariant

    old = tomllib.loads(text).get("variants") or []
    if len(variants) > MAX_VARIANTS:
        raise StageError(f"at most {MAX_VARIANTS} variants besides the full stage")
    calls = {v.get("name"): v.get("pacenotes") or [] for v in old}
    items = {v.get("name"): v.get("rally") for v in old}
    hands = {v.get("name"): v.get("replay") for v in old}
    taken = {v["name"] for v in variants if v.get("name")} | set(reserved) | {v.get("name") for v in old}
    block = ""

    def point(p) -> str:
        return _point(p.lat, p.lon, p.note)

    for given in variants:
        v = {k: given[k] for k in KEYS if given.get(k) is not None}
        if not v.get("name"):
            base = "reverse" if v.get("reverse") else "short"
            if of := given.get("turned_of"):
                base = f"{of}_{'reverse' if v.get('reverse') else 'forward'}"
            v["name"] = next(n for n in chain([base], (f"{base}_{i}" for i in count(2))) if n not in taken)
            taken.add(v["name"])
        try:
            named = bool(given.get("name"))
            own = calls.get(v["name"], given.get("pacenotes") or []) if named else []
            mine = items.get(v["name"], given.get("rally")) if named else None
            if rally and v["name"] in rally:
                mine = rally[v["name"]]
            cams = hands.get(v["name"], given.get("replay")) if named else None
            if replay and v["name"] in replay:
                cams = replay[v["name"]]
            cfg = StageVariant(**v, pacenotes=own, rally=mine, replay=cams)
        except ValueError as e:
            raise StageError(f"[[variants]]: {e}") from None
        block += f"[[variants]]\nname = {_toml_str(cfg.name)}\n"
        if cfg.label.strip():
            block += f"label = {_toml_str(cfg.label.strip())}\n"
        if cfg.reverse:
            block += "reverse = true\n"
        for k in ("start", "finish", "stop"):
            if (p := getattr(cfg, k)) is not None:
                block += f"{k} = {point(p)}\n"
        if cfg.splits:
            block += f"splits = [{', '.join(point(p) for p in cfg.splits)}]\n"
        if cfg.rally is not None:  # its own rally day items, as [rally] objects
            objs = [o.model_dump() for o in cfg.rally]
            block += "rally = [\n" + "".join(map(line, objs)) + "]\n" if objs else "rally = []\n"
        if cfg.replay is not None:  # its own cameras set by hand (empty: its own, none: the build places them all)
            block += "\n[variants.replay]\n" + rows(cfg.replay)
        block += "\n"
        for e in cfg.pacenotes:
            block += "[[variants.pacenotes]]\n"
            block += "".join(
                f"{k} = {_toml_str(x)}\n" for k, x in e.model_dump(mode="json", exclude_unset=True).items()
            )
            block += "\n"
    if block:
        block = "# Other ways to drive the stage, beside it in the game's menu (docs/stage-format.md)\n" + block
    elif not old:
        return text
    return replace_blocks(text, {"variants": block})


def set_rally(text: str, name: str, objects: list[dict] | None) -> str:
    """Stage-file text with the variant `name`'s own rally day items (as [rally] objects has them; None: none placed),
    the rest of [[variants]] as it is (set_text)."""
    from .stage import StageError

    old = tomllib.loads(text).get("variants") or []
    if not any(v.get("name") == name for v in old):
        raise StageError(f"[[variants]]: no variant {name!r} (removed?)")
    return set_text(text, old, rally={name: objects})


def set_replay(text: str, name: str, c) -> str:
    """Stage-file text with the variant `name`'s own replay cameras set by hand (a ReplayConfig; None: the full
    stage's), the rest of [[variants]] as it is (set_text)."""
    from .stage import StageError

    old = tomllib.loads(text).get("variants") or []
    if not any(v.get("name") == name for v in old):
        raise StageError(f"[[variants]]: no variant {name!r} (removed?)")
    return set_text(text, old, replay={name: c})


def view(variants, coords: list, marks: list[dict], crs: str) -> dict:
    """The variants on the stage's line as drawn (coords: [[lon, lat]]; marks: its placemarks), for the app's map:
    {"full_m": the full stage's length, "variants": [...]}. Each with its points ([lon, lat], the ones it does not say too:
    `given` names those it does), its calls changed by hand in the stage file (`pacenotes`, for set_text to bring a removed
    one back with them), length, line, what keeps it from being built (`error`), how far each point may be dragged
    (`limits`: [from, to], as parts of the line), and the same part of the road driven the other way (`turned`: its start,
    splits and finish, as set_text takes them; `has_turned`: the stage or another variant is that). `full_turned_splits`:
    the full stage's splits for a new variant in the other direction, in the order it is driven (+ Opposite direction),
    as the game's own reversed stages have them; `full_turned`: whether the stage has its reverse already (full_turned).
    Each with its own rally day items too (`rally`, None: none placed), for set_text to bring a removed one back with
    them. Only a first look: the build places them on the road it measures."""
    from pyproj import Transformer

    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xy = np.column_stack(t.transform(*np.array(coords, dtype=float).T))
    xy = xy[np.r_[True, np.hypot(*np.diff(xy, axis=0).T) > 1e-6]]
    s = arc_length(xy)
    length = float(s[-1])

    def on_line(lon: float, lat: float) -> tuple[float, float]:
        m, d = project(np.array([t.transform(lon, lat)]), xy, s)
        return float(m[0]), float(d[0])

    def lonlat(m) -> list[list[float]]:
        at = t.transform(np.interp(m, s, xy[:, 0]), np.interp(m, s, xy[:, 1]), direction="INVERSE")
        return np.column_stack(at).round(7).tolist()

    main = {m["timing"]: on_line(m["lon"], m["lat"])[0] for m in marks if m["timing"] in ("start", "finish", "stop")}
    start = main.get("start", min(RUN_UP, length / 2))
    plan = TimingPlan(start, [], main.get("finish", default_finish(length, start)), main.get("stop"))
    built = kept_road(length, plan.start, plan.finish, "start" in main, plan.stop)
    full_splits = sorted(on_line(m["lon"], m["lat"])[0] for m in marks if m["timing"] == "split")
    full_at = {"start": plan.start, **{f"split {i + 1}": m for i, m in enumerate(full_splits)}, "finish": plan.finish}
    _, back_splits, _ = turned(full_at, length, built)

    out, ways = [], []
    driven = [(False, plan.start, plan.finish)]  # each: reversed, and its start and finish along the route
    back = []  # each one's other direction, the same way
    for v in variants:

        def way(m, reverse=v.reverse):  # along the route <-> along the way it is driven
            return length - m if reverse else m

        given = {n: on_line(p.lon, p.lat) for n, p in named_points(v).items()}
        room = as_driven(built, length, v.reverse)
        at = filled({n: way(m) for n, (m, _) in given.items()}, plan, length, room, v.reverse)
        ways.append((v, at))
        far = [f"its {n} is {d:.0f} m from the road" for n, (_, d) in given.items() if d > MAX_OFF_M]
        mine = (v.reverse, way(at["start"]), way(at["finish"]))  # along the route, as those in driven
        a, b = sorted(mine[1:])
        line = lonlat(np.r_[a, s[(s > a) & (s < b)], b])
        t0, splits, t1 = turned(at, length, room)
        t0, *splits, t1 = (way(length - m) for m in (t0, *splits, t1))
        ends = [{"lon": lon, "lat": lat} for lon, lat in lonlat([t0, *splits, t1])]
        out.append(
            {
                "name": v.name,
                "label": v.label,
                "title": v.title,
                "reverse": v.reverse,
                "pacenotes": [e.model_dump(mode="json", exclude_unset=True) for e in v.pacenotes],
                "rally": None if v.rally is None else [o.model_dump(mode="json", exclude_none=True) for o in v.rally],
                "replay": None if v.replay is None else v.replay.model_dump(mode="json"),
                "length_m": round(at["finish"] - at["start"], 1),
                "points": dict(zip(at, lonlat([way(m) for m in at.values()]))),
                "given": list(given),
                "line": line[::-1] if v.reverse else line,
                "limits": {
                    n: [round(m / length, 6) for m in as_driven(ends_m, length, v.reverse)]
                    for n, ends_m in limits(at, given, room).items()
                },
                "turned": {"start": ends[0], "splits": ends[1:-1], "finish": ends[-1]},
                "error": far[0] if far else problem(at, room, v.reverse),
            }
        )
        driven.append(mine)
        back.append((not v.reverse, t0, t1))
    for v, (way_back, a, b) in zip(out, back):
        v["has_turned"] = any(r == way_back and abs(x - a) < SAME_M and abs(y - b) < SAME_M for r, x, y in driven)
    turned_splits = (
        [{"lon": lon, "lat": lat} for lon, lat in lonlat([length - m for m in back_splits])] if back_splits else []
    )
    return {
        "full_m": round(plan.finish - plan.start, 1),
        "variants": out,
        "full_turned_splits": turned_splits,
        "full_turned": full_turned(ways, plan, built, length) is not None,
    }
