# Test play: straight to a stage's service park

(fork extension) The app's **Test play** (8 · Install) opens the game at the service park of one installed stage, or of
one of its variants, with the car, weather, start time and road condition chosen in the app, without the logos, the login
and the menus. `scripts/play-session.ps1` makes the pak of that one session with `tools/acr-play`; the app
(`install/play.py`) starts the game with it.

`-Track` is a row of `DT_TracksVariants`. The game's own events name one there too (`DefaultFreePractice`'s `Track` is
`WelesS3HafrenNorthFullForward`), and the full stage is one of the variants: `<Id>FullForward`, the others `<Id>_<name>`.
A name that ends in a number (`<Id>_reverse_2`) is written as the game keeps it, `<Id>_reverse` and the number apart:
written whole it is another name to the game, which finds no such row and crashes on the way to the service park.

```powershell
pwsh scripts/play-session.ps1 -Track AcrMgLaFaugeSS1FullForward -Car AlpineA110 -Weather 6 -Hour 20.5 -Wetness 0.8 -Out work\acr\play\sessions\1
```

The session is offline: the online login is passed over, so no time is uploaded. Nothing in the player's save is
written by the changes themselves; the game saves what it always does after a stage.

## What the pak changes

Five of the game's assets, extracted from your own installed game each time its files change, never kept in this
repository. All of them are in `/Game/Data`:

| Asset | Change |
|---|---|
| `Fsm/Templates/Main/FSM_UserSelection` | `SkipLegals` goes on to `Initialization` instead of the logos and the splash screen |
| `Fsm/Templates/Main/FSM_UserSetup` | the start goes on without `UserLogin` |
| `Fsm/Templates/Main/FSM_MainPCClient` | a state of ours, `AcrmgGo`, in place of the main menu, once: it sets the event up from our row. Leaving the stage goes to the main menu as always |
| `Fsm/Templates/Main/FSM_SetupRaceEventClient` | the stage and car are picked as the menus would, without saving them; the player's kept options, which would replace the weather and time, are passed over |
| `Database/Main/Common/DT_RaceEventConfigurations` | one row more, `AcrmgStage`: the game's `DefaultFreePractice` with the stage, weather, start time, wetness and snow |

The changes are written into the assets' own exports (`StateMachine.cs`, on `acr-ref`'s `LegacyPackage`). The project
is apart from `acr-ref` on purpose: the app counts `acr-ref`'s sources as the builder's content, so a change there
marks every installed stage as out of date.

The event is Free Practice, not the Single Rally Stage (`DefaultSingleStage`): that one has the game's AI rivals, and
120 s between starts (`DeltaTimeStart`), so the 26th to start had its clock 50 minutes past the time chosen (#565). The
menus set both up in the same way.

## Why it does not stay in the game

With the pak in `~mods`, every start of the game would go to that session. So the app keeps it in the work folder and
links it (a junction, `~mods\zz_acrmg_play`) as it starts the game. As soon as the game holds the `.pak` and `.ucas`
open, about two seconds later, the link is taken out; the game goes on reading the files. The next start from Steam is
the normal one. A link left behind, when the app ended in those seconds, is taken out when the app starts and closes,
and before each session.

## After a game update

An update that leaves the five assets alone needs nothing, nor does one that changes other rows of the event table.

`acr-play` compares each asset with the ones the session was tried with (`Session.Assets`): a state machine by the
SHA-256 of its whole `.uexp`, `DT_RaceEventConfigurations` by its `DefaultFreePractice` row alone, with the names it
uses written out (`EventRow.Fingerprint`), so an event more or less in the table changes nothing. The state machines
are compared whole because a step added elsewhere in one may matter to the session. When something differs, it makes
no pak, and the exit code (the script's too) says what can be done:

| Exit code | When | The app |
|---|---|---|
| 4 | an edit finds other bytes than it expects, or `FSM_UserSetup` changed | opens the game with its menus |
| 5 | every edit still fits | the same |

`-Try` makes the pak with exit code 5's assets all the same, to check a new version by hand, and `-Accept` takes what
stands for the five assets (`version:`, in `work\acr\play\version.txt`) as found good. The app uses neither.
`FSM_UserSetup` is never tried: it is where the online login is passed over, and with it changed the session might not
be offline.

To check a new version for everyone: extract the five assets, see what changed in the states named above, add the new
fingerprints (`acr-play` prints them), and try in the game that

1. the service park comes up with the stage, car, weather and time chosen;
2. leaving the stage goes to the main menu, and another stage starts from there;
3. the session is offline;
4. the next start from Steam shows the logos and menus.

The list of cars needs nothing: the app reads it from the game (`DT_Cars`, with `acr-ref export`) once for each
version, when a stage was installed with it, and until then shows the last one read or the one it comes with
(`install/play.py`, `CARS`).

## Known limits

- The weather is one the stage's region has: the game replaces another (snow at a stage with Greece's weather became light
  fog), so the app does not offer it.
- Damage and driving aids are the game's defaults; the pak does not set them.
- Checked on game 1.0, Steam build 26756580.
