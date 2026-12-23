"""Whether a country's servers answer from here, for the providers that say theirs may not (SourceInfo.hosts).

Some national services answer only from some countries (Poland's: #548). A provider names the servers it needs, and
registry.select takes it only where they all answer, else the next one (the worldwide data). The map asks ahead, when it
is zoomed in there (gui/api.reach_check), so that a Fetch need not wait for it.

A server that has answered once is remembered (servers.json in the app data) and not asked again: down for a day, it
fails its Fetch with an error, and does not turn a stage to coarser data unnoticed. One that has not is asked again
after RETRY_S. What was found is kept for the app's Log (take_lines).
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import paths

TIMEOUT = 4.0  # s: a blocked connection is not refused, it only times out
RETRY_S = 3600.0

_silent: dict[str, float] = {}  # host: when it last did not answer (time.monotonic)
_lines: list[str] = []
_lock = threading.Lock()  # one asks, the others wait for its answer


def _file() -> Path:
    return paths.app_data_dir() / "servers.json"


def _answered() -> dict[str, str]:
    """{host: the day it first answered}."""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _ask(host: str) -> bool:
    """Any answer will do, an error page's too: only the connection is in question."""
    import requests

    from .registry import USER_AGENT

    try:
        url, headers = f"https://{host}/", {"User-Agent": USER_AGENT}
        requests.get(url, headers=headers, timeout=TIMEOUT, stream=True, allow_redirects=False).close()
    except requests.RequestException:
        return False
    return True


def known(hosts: tuple[str, ...]) -> bool | None:
    """Whether all of them answer, as far as it is known without asking; None: not known (any more)."""
    now = time.monotonic()
    if any(h in _silent and now - _silent[h] < RETRY_S for h in hosts):
        return False
    done = _answered()
    return True if all(h in done for h in hosts) else None


def answers(hosts: tuple[str, ...], what: str) -> bool:
    """Whether all of them answer, asked at once where it is not known; `what`: whose they are, for the Log."""
    if (ok := known(hosts)) is not None:
        return ok
    with _lock:
        if (ok := known(hosts)) is not None:  # another thread has just asked
            return ok
        done = _answered()
        left = [h for h in hosts if h not in done]
        with ThreadPoolExecutor(len(left)) as pool:
            got = dict(zip(left, pool.map(_ask, left), strict=True))
        for h, ok in got.items():
            if ok:
                _silent.pop(h, None)
                done[h] = time.strftime("%Y-%m-%d")
            else:
                _silent[h] = time.monotonic()
        if any(got.values()):
            _remember(done)
        silent = [h for h, ok in got.items() if not ok]
        if silent:
            _lines.append(f"{what}: no answer from {', '.join(silent)}; the worldwide data is used where there is any")
        else:
            _lines.append(f"{what}: the servers answer ({', '.join(hosts)}); the country's own data is used")
        return not silent


def _remember(done: dict[str, str]) -> None:
    from .files import write_atomic

    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        write_atomic(_file(), json.dumps(done, indent=2))
    except OSError as e:  # asked again at the next start
        _lines.append(f"could not write {_file().name}: {type(e).__name__}")


def take_lines() -> list[str]:
    """What was found since the last call, for the Log."""
    out, _lines[:] = list(_lines), []
    return out
