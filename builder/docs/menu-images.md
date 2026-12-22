# Track-selection menu images (2026-10-23)

What ACR's track-selection screens show for a stage, where each image comes from, and what the additive port replaces.
Tools: `acr-additive menu-dump`, `menu-assets`, `menu-options`, `tpk-png` (`tools/acr-additive/Menu.cs`, `MenuArt.cs`, `MenuOptions.cs`).
Dumps and previews: `work/acr/menu-preview/` (`dump/` = every DB table as JSON, `vanilla-*/` = a vanilla stage's images, `<Id>/` = a stage's
generated images, `loading-contact.*.png` = all DR2 loading art, `spot-*.png` = one stage per location).

## How the menu finds an image

Every image field of a track / variant / location row is a `DBReference {Table, Row}` into a texture table; a texture-table row
(`DBTexture`) is a single soft path. So a new image needs a new **texture-table row** - the four tables the registry overrode before
(DT_Levels, DT_Tracks, DT_TracksVariants, DT_TracksLocations) can only point at rows that already exist.

| Screen element | Row field | Texture table | Wales / Hafren South (vanilla) | Format |
|---|---|---|---|---|
| Main-menu location tile (portrait card) | DT_TracksLocations.BackgroundImage | DT_TracksLocationsBackgrounds | T_WalesRally 406x737 photo | B8G8R8A8, 1 mip |
| Location logo plate | DT_TracksLocations.Logo | DT_TracksLocationsLogos | T_RallyWales 485x218 | B8G8R8A8 |
| Track map (all variants, white) | DT_Tracks.Map | DT_TracksTextures | T_HafrenSouthS4Base 800x800 | DXT5 |
| Track backdrop photo / lobby | DT_Tracks.TrackImage, LobbyTrackImage | DT_TracksTextures | T_HafrenSouthBackground 1325x922 | B8G8R8A8 |
| Variant banner | DT_TracksVariants.VariantImage | DT_TracksTextures | T_Severne 1720x448 | BC7 |
| Variant lobby thumbnail | DT_TracksVariants.LobbyVariantImage | DT_TracksTextures | T_Afon_Lobby 170x100 | B8G8R8A8 |
| Variant route map (red, start/finish icons) | DT_TracksVariants.MapSmall | DT_TracksTextures | T_HafrenSouthS4 800x800 | DXT5 |
| Height profile | DT_TracksVariants.ElevationMap | DT_TracksTextures | T_HafrenSouthAltimetry 306x142 | B8G8R8A8 |
| Loading screen | DT_LoadingScreen (Data/UI/Datatable) | - | T_*TrackBkgWide 7680x2160 | DXT1 (not touched) |

All are UI textures: TEXTUREGROUP_UI, sRGB, NeverStream, inline mips (one, except the T_Rally* logos, which have a full chain).
Numbers on the info panel come from the variant row: `Length` (km), `Elevation` (Vector2D min / max m), `ElevationAtStart`,
`Sectors[] {Length km, SurfaceType, DegradationLevel}`, `DifficultyLevel` (fork extension: an IR stage's own, spec `Variants[].DifficultyLevel`, `MenuDifficulty.cs`), `AverageRoadWidness` (float, metres; fork extension: an IR stage's own, spec `Variants[].RoadWidth`, `MenuRoadWidth.cs`), `SurfaceTypes`, `StartLocation` (`GeoCoordinates`, int64 lat / long in degrees x 360000; fork extension: an IR stage's own start, spec `Variants[].Start`, `MenuInfo.cs`; DR2-ported stages, `gen-stage-specs.ps1`, have no `Start` and keep Hafren South's 52°27'N 3°41'W).

## What the build does (`menu_images = true`, set for every stage in `config/stages.toml`)

Spec block `"Menu": { "Images": true, "Art": "<DR2 loading tpk>", "ElevationOffset": <m, optional> }` (written by `scripts/gen-stage-specs.ps1`).

- `menu-assets` (run by `mods/additive/build.ps1` per stage) writes into the **stage container** under `/Game/AcrXs/Stages/<Id>/Menu/T_<Id>_<Kind>`,
  each a copy of a same-size, same-format vanilla UI texture with its mip overwritten (`UiTexture.Write`); previews go to `work/acr/menu-preview/<Id>/`.
  - drawn from the IR centreline (`work/ir/<stage>/stage.json`), vanilla style: **Map** 800x800 white route; **MapSmall** 800x800 red route
    (222,24,22) with start ring + direction arrow, finish dot and chequered flag; **Elevation** 306x142 red profile over white dashed guides,
    scaled to the stage's own climb (at least 20 m). Plan view: screen right = +X, screen up = -Z (DR2's own route maps, up to a rotation).
  - cropped from DR2's loading art (`Art`, inside a 6% inset because the art's edges are blurred): **Backdrop** 1325x922 (TrackImage and
    LobbyTrackImage), **Banner** 1720x448 BC7 (VariantImage, encoded with BCnEncoder), **Lobby** 170x100 (LobbyVariantImage).
  - fork extension (#457): from the stage's own art instead (`"ArtPng"`, an 8-bit RGB / RGBA PNG of any size; `menu-assets
    --art-png`, written by `gen-ir-spec.ps1` from `<IR>/menu/art.png`): each of the three is the largest crop of its shape,
    made smaller by `ArtZoom` (1 to 8) and centred on `ArtX` / `ArtY` (shares of the image's width and height, 0.5 by
    default), held inside the image (`MenuArt.Placed`). One centre and zoom for the three, so the app draws each crop as a
    frame over the image. No inset: the image is the author's own, not DR2's blurred art.
- DR2 art: `scripts/prepare-menu-art.ps1` extracts `frontend/streamed_textures/loading/<loc>_rally_NN_route_{0,2,3}.tpk` (78 painted aerials,
  2304x1296 BC1, no logos or text; all checked on `loading-contact.*.png`) from the local DR2 install into `work/dr2/menu-art/`; gen-stage-specs
  and build.ps1 run it when missing. Choice: the stage's own route when DR2 has art for it, else route 0 of the same rally, else any art of the
  location; `menu_art = "<name>"` overrides, `menu_art = "none"` keeps the template's photos.
- `registry` appends `<Id>_{Map,MapSmall,Elevation,Backdrop,Banner,Lobby}` to **DT_TracksTextures** (the fifth overridden table, add-only,
  vanilla rows byte-identical) and points the track / variant fields at them; sets the sector lengths from the splits the level's
  RaceSectors use (three sectors; one more per split past two, `Sectors[]` grown by copying the last split's entry, #209). Elevation / ElevationAtStart only change with `ElevationOffset` (DR2 Y is not altitude: Poland is about -1644 m).
- Locations (`[locations.*]` in `config/stages.toml`; Wales and Greece stages join the vanilla rows, the others are new rows cloned from Wales):
  - `country` = a vanilla DT_Countries row (flag via its Icon -> DT_CountryFlags, and the "Nation" text). There is no Scotland row, so
    Scotland uses UnitedKingdom; Monte Carlo uses Monaco like ACR's own. Note the row spellings `FinlAnd` / `PolAnd`.
  - `Discipline` (fork extension, ACRMG #419): Rally (DT_Disciplines) for every new location, whatever it is cloned from. The game's
    one circuit is Livigno, the Snow template, whose clone was listed as a circuit; `verify` checks it.
  - `surface` = Gravel / Tarmac / Snow: the location's SurfaceTypesData (info-box surface %) comes from Wales / Alsace / Livigno, and every
    variant's SurfaceTypes, CarSetupDefaultSurfaceType and TireCompounds from WelesS4HafrenSouth / AlsaceS2Munster / LivignoTestTrack01
    (GravelOnly / TarmacSnow / FullSnow). Matches `config/surface-map.toml` (tarmac: Germany, Spain, Monte Carlo; snow: Sweden).
    Fork extension (`MenuSurfaces.cs`): an IR stage with several surface kinds (`surface_mix` in its stage.json) gets its own split
    in the variant's SurfaceTypes and each sector's SurfaceType (the kind of most of the sector), and a new location with such a
    stage its stages' split by length in SurfaceTypesData, as ACR's own Elatia (Gravel 85, Tarmac 15) and Greece (0.79 / 0.21).
    A stage of one kind gets that kind in each sector's SurfaceType (until now the clone template's Gravel, also on Tarmac and
    Snow). Both are checked first against the game's own rows (a round trip of their bytes); when they do not encode the same
    way the values stay the template's, with a message.
  - `tile` / `logo` reuse a vanilla DT_TracksLocationsBackgrounds / Logos row (only Monte Carlo: Montecarlo / MonteCarlo). Otherwise the
    registry generates them (`MenuLocations.cs`, `menu-locations`) into the **registry container** as `/Game/AcrXs/Locations/<Loc>/T_<Loc>_{Tile,Logo}`
    and appends `AcrXs<Loc>` rows to DT_TracksLocationsBackgrounds / Logos (overridden only then; add-only):
    **Tile** 406x737 (template T_WalesRally) cropped from `tile_art` or the location's first `*_route_0` loading art, or
    (fork extension, #457) from the location's own `Location.TilePng` placed by `TileZoom` / `TileX` / `TileY` as the
    stage art above (`gen-ir-spec.ps1` from `<IR>/menu/tile.png`); **Logo** 485x218
    (template T_RallyWales, full mip chain, box-filtered) from `scripts/menu-location-logos.ps1` (the launcher: `tools/launcher/Logos.cs`):
    the round rally-plate banner of the location's `LogoStyle`, `assets/rally-plate/banner-round-<style>.png` (800x352, our own
    art: a dark plate with a gold or white rim, a map with a faint tulip arrow, an ACRMG band at the bottom in the rim's
    colour; eleven styles, default charcoal-gold; an unknown one is warned about and gets the default) with "RALLY" (56 px, centred on x 400, baseline y 120) over
    the location name (120 px, centred, baseline y 241), both white Barlow Bold over a soft shadow (black 50%, 4 px down,
    blurred), scaled to 485x213 and centred in the logo's height. A name wider than 667 px is squeezed horizontally, never made
    smaller; below 80% of its width the build warns and suggests an own `logo.png`. Barlow is SIL OFL 1.1
    (`assets/rally-plate/OFL.txt`). No DR2 or WRC marks. `logo_colors` only turns the generated logo on; its colours are no
    longer used (`logo_style` / `-LogoStyle` pick the style). Previews: `work/acr/menu-preview/locations/`
    (`<Loc>.Tile.png`, `<Loc>.Logo.png`, `selection-strip.png` = rough mock of the rally strip with the vanilla flags).
    An own image (`Location.LogoPng`) replaces the generated logo: `mods/additive/build.ps1` fits it as it is
    (`scripts/location-logo-png.ps1`), or with `Location.LogoFrame` puts it in the plate (`scripts/location-logo-frame.ps1`):
    it covers the inside of `assets/rally-plate/frame-mask.png`, centred, under `frame-<style>.png` (the rim, its shadow
    inside, the plate's shadow) and, unless `Location.LogoTag` is false, `band-<style>.png` (the ACRMG band), placed in the
    logo as the generated plate is. `Location.LogoZoom` sizes the image (1 covering the inside, 0.1 to 8),
    `LogoOffsetX` / `LogoOffsetY` move its centre by a share of the inside's width / height and `LogoRotate` turns it
    clockwise by degrees; they are held so that a larger image still covers the inside and a smaller one stays in it. The
    image's transparent parts show `Location.LogoBackground` (#rrggbb), or the style's plate colour
    (`assets/rally-plate/styles.json`). With `Location.LogoText` "RALLY" and the location name are written over it as
    on the generated logo, white with its shadow or black (`LogoTextColour`), moved down by `LogoTextOffsetY` pixels (up when negative); both scripts draw the text with
    `scripts/rally-plate-text.ps1`. The launcher does not read own logos yet.
  - Rally plates on the cars (`Location.Plates`, written by `gen-ir-spec.ps1` unless `-NoPlates`): the game shows a
    location's banners from **DT_StickersTrackLogos** (`/Game/Data/Database/Main/Customization/`, row struct
    `DBTrackLogoTextures {round, Wide}`): **Wide** 800x240, opaque, beside the race number on the door's plate, and
    **round** 800x352, a sticker. `scripts/rally-plates.ps1` draws them in the location's `LogoStyle` into the logo
    folder as `<Loc>.round.png` (the location's menu logo at full size: the round banner and its text, or an own
    `LogoPng` put in the plate with its `Logo*` options, `location-logo-frame.ps1 -Full`, or fitted as it is,
    `location-logo-png.ps1` 800x352) and
    `<Loc>.wide.png` (`assets/rally-plate/banner-wide-<style>.png`: the template's wide map in the style's colours and
    an ACRMG tab at the top left in the rim's colour; "RALLY" 56 px at x 54, baseline y 102, the name 111 px, baseline
    y 201, squeezed past 618 px, white with the shadow; an 8 px border in the rim's colour, `styles.json` `rim`, unless
    `Location.PlateBorder` is false). `menu-locations` writes them as `/Game/AcrXs/Locations/<Loc>/T_<Loc>_{Round,Wide}`
    over vanilla `T_GreeceRound_B` / `T_GreeceWide_B` (B8G8R8A8, the same sizes) into the registry container, and the
    registry appends a row cloned from `Default` pointing at them (the table is overridden only then; add-only), keyed
    by the location's row (`<Loc>`, as vanilla names its rows Wales, Greece): the game looks the plates up by it, not
    by the logo row (`AcrXs<Loc>`), as checked in the game. The wide banner can have an own image, apart
    from the logo (`gen-ir-spec.ps1 -PlatePng`, by default `<IR>/menu/plate.png`, with `-PlateOptions` "key=value;...";
    spec `Location.Plate` {Png, Tag, Style, Zoom, OffsetX, OffsetY, Rotate, Background, Text, TextColour,
    TextOffsetY}): the wide banner covered by it (`scripts/plate-wide.ps1`: zoomed, moved, turned over
    its Background, then the border, the ACRMG tab `assets/rally-plate/wide-tab-<style>.png` unless Tag is false, and
    "RALLY" with the name when Text is on). The launcher
    does not write them yet. Background: the notes repo's `devnote/research/rally-plates/README.md`.
  - `description` -> HistoryAndTrivia (info-box text).
  - Difficulty (fork extension, `MenuDifficulty.cs`): a variant with `DifficultyLevel` (1-10; `gen-ir-spec.ps1` takes
    the IR's `difficulty.level`) gets it; a new location gets `DifficultyLevelData` {Value, Range}: the mean of its
    variants' levels rounded half up, in the `DT_TracksDifficultiesRanges` band that holds it (Easy 1-3, Medium 4-7,
    Hard 8-10), the rule that gives all six of the game's locations. Without any: the template's (Hafren South 7;
    Wales 6, Alsace 5 or Livigno 3 Medium / Easy). The encoding is checked first by a round trip of the templates' own
    values; `verify` checks each variant's level, each new location's value and band, and the bands against the game's.
  - Road width (fork extension, `MenuRoadWidth.cs`, #418): a variant with `RoadWidth` (metres, 0-50; `gen-ir-spec.ps1`
    takes the IR's `difficulty.width_m` to 0.1 m) gets it in `AverageRoadWidness`, the stage selection's "Road Width".
    Without one: the template's (Hafren South 4.5). The game's own values are set by hand per location (Alsace 4.3,
    Wales 4.5, Monte Carlo 5.5 / 7.1, Greece 6 / 8, Sweden 5.5 / 6.5, Livigno 18); a measured one is often below them.
    The float is checked first by a round trip of the template's own value; `verify` checks each variant's width.
- `verify`: DT_TracksTextures / Backgrounds / Logos keep every vanilla row identical; each stage texture row resolves to a Texture2D of the
  expected format / size in exactly that stage's container and not in vanilla; the track / variant fields point at them (or at the template's
  when there is no art); sectors add up to the stage length; variant surface fields equal the vanilla surface variant's. Per new location:
  Country is the configured vanilla row; tile / logo are the configured vanilla row or a B8G8R8A8 texture of the template size only in the
  registry container; SurfaceTypesData equals the vanilla surface location's; with plates, both DT_StickersTrackLogos rows
  point at a B8G8R8A8 round / wide texture of vanilla's size only in the registry container. The registry container holds exactly the overridden tables
  plus the generated location textures, and all of them survive the retoc round trip byte-identical.
- Alternative tile source (not used yet, needs a decision): DR2's frontend bundles `b_locations_{non,}persistent_{base,patch}.pssg` hold
  ground-level location photos like ACR's own tiles (`s_<loc>_l` 608x400, `panel_<loc>` 352x240; USA = `s_michigan`, Scotland =
  `s_scotland_gravel`). Dump with `dr2-extract pssg-textures <pssg> <dir>`; comparison: `work/acr/menu-preview/locations/photo-tiles.png`.

## Open

- `ElevationOffset` per location (absolute heights in the panel are still Hafren's).
- The profile is scaled per stage, so very flat stages (Poland 01 r2, 27 m) look as hilly as steep ones; raise the 20 m minimum span if wanted.
- Not tested in game yet.
