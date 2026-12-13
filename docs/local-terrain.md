# Local GeoTIFF terrain

`local_geotiff` reads existing single-band GeoTIFF digital terrain models (DTMs), reprojects and mosaics only the
tiles needed for a stage. It never writes to the source files. Set it explicitly in the stage so the project cannot
fall through to local data or silently switch to a remote terrain source.

```toml
[terrain]
crs = "EPSG:4083" # REGCAN95 / UTM zone 28N; horizontal working CRS for La Palma
resolution = 1.0
margin = 1000.0

[terrain.sources]
terrain = "local_geotiff"
imagery = "es_pnoa" # existing remote PNOA imagery provider; optional

[terrain.local_geotiff]
root = "D:/Cartografia/PNOA compartido"
paths = ["derivados/MDT/La Palma"]
recursive = true
pattern = "*.tif"
units = "m" # required: the pipeline consumes elevations in metres and does not convert units
vertical_reference = "unknown" # fill only when the source's vertical datum is documented
source = "documented source/product name"
product_date = "" # set from the product metadata
product_coverage = "La Palma"
licence = "" # set from the product metadata
attribution = "" # set from the product metadata
fingerprint = "metadata" # or "sha256" for content hashing on every pipeline status/build check
```

The root and data may live anywhere outside the repository. `paths` accepts files and directories; relative entries
are resolved from `root`, while absolute entries are used directly. A relative path without `root` is resolved from
the stage TOML file. `recursive` controls directory traversal. You can also configure `paths = ["D:/MDT/tile 01.tif"]`
for an absolute file path, including Windows paths with spaces. The older `directory` and `files` fields remain
accepted for existing stage files.
If the vertical reference is unknown, keep it as `"unknown"`. The value is recorded as provenance; no
vertical datum conversion or height correction is performed. Set `units` to `m` only if the elevations are in metres;
unknown units are rejected, and other units need conversion outside this provider. Source, product date and coverage,
CRS, units, resolution, licence and attribution are recorded in the layer manifest where supplied or present in file
metadata. EPSG:4083 describes the horizontal CRS only.

Configuration is per stage because the stage already owns the terrain provider, working CRS and resolution. A shared
`root` lets multiple stages and projects use the same external library, while an explicit stage pin avoids changing
provider selection elsewhere. Personal paths stay in stage/project configuration outside this code repository; no
computer-specific paths are stored in the package or example configs.

The stage must explicitly pin `sources.terrain = "local_geotiff"`; without that, the provider never participates in
automatic selection. There is no Copernicus or other remote fallback if a configured library has missing coverage.
The build reports missing files, unreadable rasters, uncovered requested bounds and every remaining NoData cell. It
does not interpret NoData as sea and does not invent elevations. Adjacent files are selected by their transformed
geographic bounds. Files are sorted by resolved path; when valid pixels overlap, the first file with data wins.

Every input is inventoried for CRS, bounds, pixel size and NoData. `SourceInfo.res` is `0` (unknown/variable) because
a user's library may mix resolutions; each used file's effective pixel size in the stage CRS is recorded in pipeline
fingerprints and the layer manifest. The default `metadata` fingerprint includes resolved identity, size and
modification time for every configured file. `sha256` also hashes full file contents, at the cost of reading the
entire library during status checks. Added and removed files affect the fingerprint. These parameters are included
for base terrain, corridor tiles and vista, so the latter two cannot keep old tiles after a source changes.

## Connecting La Palma data

1. Keep the provider's original GeoTIFFs in the shared data library outside this repository.
2. Confirm that each file opens, has a valid horizontal CRS, and records the intended height datum in its metadata
   or source documentation. Do not infer the vertical datum from EPSG:4083.
3. Add the configuration above to a La Palma stage and point `root` and `paths` at the real library. For a first check,
   set `margin` to the desired 1–2 km section's actual needs and keep `resolution` no finer than the source data.
4. Run `acr-map-generator validate <stage-id>`, then `acr-map-generator status <stage-id>` and build it. A coverage or
   NoData error names the request extent and file inventory; fix the source library or stage extent, not the elevations.

An initial validation can use the offline synthetic fixtures with `uv run pytest tests/test_local_geotiff.py -q`.
No real La Palma data is included in this repository or downloaded by these tests.
