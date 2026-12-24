"""Data files a country's site gives to a person only: put by hand in "Downloaded data" in the app's work folder, next to
Projects (#63), for every project. A folder per site, whatever the kind of the files."""

from __future__ import annotations

from pathlib import Path

from . import paths

FOLDER = "Downloaded data"


def folder(site: str) -> Path:
    """The folder of a site's files (not made here)."""
    return paths.work_dir() / FOLDER / site
