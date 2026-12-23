"""Data files got by hand or ordered on a country's site, for every project: "Downloaded data" in the app's work folder,
next to Projects (#63), a folder per kind and in it one per source (pointcloud/es_pnoa_laz/)."""

from __future__ import annotations

from pathlib import Path

from . import paths

FOLDER = "Downloaded data"


def folder(kind: str, source: str) -> Path:
    """The folder of a source's files (not made here)."""
    return paths.work_dir() / FOLDER / kind / source
