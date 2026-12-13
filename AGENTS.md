# Project conventions

- The package targets Python 3.12; format and lint with Ruff (`ruff check`, `ruff format --check`).
- Run tests with `pytest`; keep tests offline and use synthetic fixtures for geospatial data.
- Validate stage TOML in `core/stage.py` with the existing strict Pydantic models.
- Add data providers under `sources/<kind>/`, register them at import time, and reuse `core/warp.py` for grids.
- Preserve existing provider behavior and pipeline fingerprints; do not commit generated data or downloaded sources.
