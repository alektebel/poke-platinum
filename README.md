# jev-platinum

AI-agent bridge for Pokémon Platinum (NDS, US Rev 0). A localhost HTTP bridge wraps the
DeSmuME emulator (via `py-desmume`), exposing game state and validated actions so an LLM
"System 2" brain can set goals while deterministic controllers ("System 1") execute
frame-level input.

Mirrors the architecture of `jev-mindustry`: Sensor → `/state`, Actuator → `/command`.

## Layout

- `bridge/emu.py` — DeSmuME wrapper: frame loop, keypad/touch injection, savestates, window
- `bridge/server.py` — HTTP bridge (`/state`, `/catalog`, `/ping`, `/screen`, `/command`,
  `/events`, `/memory`, `/telemetry`) + live dashboard at `/`
- `bridge/actuator.py` — validated action execution on the emu thread
- `bridge/sensor.py` — RAM → JSON snapshot (calibration in progress)
- `bridge/controllers.py` — System 1: dialog/menu/battle/walk controllers
- `bridge/telemetry.py` — session telemetry: System 2 goals, jev's actions, live System 1 state
- `bridge/experiment.py` — experiment recorder: JSONL trace of everything crossing the bridge
- `bridge/web/index.html` — realtime dashboard (no build step, plain HTML/JS)
- `tools/` — driving/calibration scripts used to play through the intro
- `tools/trace.py` — inspect experiment traces (`list`, `summary`, `timeline`,
  `commands`, `path`, `report`, `close`)
- `experiments/exp_<ts>/` — recorded runs: `trace.jsonl`, `shots/`, `meta.json`,
  `summary.json`

## Run

```bash
pip install py-desmume py7zr pillow
python3 run_bridge.py                # windowed, port 7790
python3 tools/play.py state          # inspect game state
python3 tools/play.py shot out.png   # save a frame
```

Then open **http://127.0.0.1:7790/** in a browser for the live dashboard:

- left: DS screens (streamed), game state chips, dialog text, event stream
- right: System 2 main goal (+ goal history), live System 1 controller
  (phase/progress bar), and the action log — every `/command` jev executed,
  with its full input/result behind a "see more" expander

System 2 declares the main goal with either:

```json
{"action": "set_goal", "text": "Get the starter from Rowan"}
{"action": "walk_to", "x": 3, "z": 5, "goal": "walk to the stairs"}
```

## Playing from text only (Jev)

The game is turned into text from its memory, so nothing has to be recognised in the image:

- `bridge/world.py` — ASCII map (`@` player, `#` wall, `"` tall grass, `~` water, letters = places) plus a list of
  the places with their distance, and the shortest walk to each (ledges, one-way tiles, people)
- `bridge/story.py` — dialog text, open menus, the party; `bridge/battle.py` — both Pokémon, moves, battle menus
- `bridge/rom.py` — terrain and move data read from the ROM
- `bridge/actions.py` — what the code does alone: `go_to`, `talk`, `choose`, `choose_starter`, `battle`
- `GET /view` returns all of it; the dashboard shows it next to the screen as "what jev reads"

`brain/agent.py` decides, in four layers:

| Layer | Who | Decides |
|---|---|---|
| Big goal | Claude Opus (`BIG_MODEL`, about 4 s, once) | e.g. "get the first Pokémon" |
| Local goals | Claude Sonnet (`LIGHT_MODEL`, about 6 s) | 3 to 6 small steps, each with a check the code can verify |
| Choice | Jev (about 0.2 s) | which place, which answer, which move |
| Movement | code | the route and the buttons |

Claude is asked through `claude -p`, so it needs Claude Code logged in and uses that plan's quota. If it fails, Qwen on
QDivZero answers. For Qwen only: `BIG_MODEL=unlimited:qwen/qwen4-35b LIGHT_MODEL=unlimited:qwen/qwen-3.8-27b`.

The light model plans again when somebody says something new, a road stays closed, Jev is unsure or nothing new happens.

```bash
python3 -m venv .venv && .venv/bin/pip install py-desmume pillow httpx pytest
tools/bridge.sh rom/states/bedroom.ds0             # bridge on a virtual display on this computer
tools/torre.sh rom/states/bedroom.ds0              # or on another computer (address in .remote.env), with port 7790 forwarded
.venv/bin/python -m brain.agent --until party:1    # needs JEV_TOKEN, and claude or QDIV_key
.venv/bin/python -m brain.agent --resume           # go on with the saved plan
tools/session.sh starter "map:Sandgem Town" try2   # all of it unattended: load, play, save the game, stop
.venv/bin/python -m pytest -q tests                # no ROM needed
```

Catching: when a wild Pokémon is not in the Pokédex yet and there are balls, Jev also gets the balls as options, with the
chance to catch it now (the game's own formula) and the chance after each attack. In the grass the code paces to and fro
until something appears. When a Pokémon faints, Jev chooses the next one. `MISSION="..." tools/session.sh ...` changes what
the big goals aim at.

Shops: the light model writes the shopping list, code checks it against the stock and the money. Written but not yet seen in the real game: potions in battle, replacing a move. Not handled yet: evolution, potions outside battle, double battles, PC boxes.

## Watch it live

    python -m tools.live          # then open http://127.0.0.1:7795

The page shows the real screen beside the text that is read, the big goal, the small goals, every choice of Jev with its
probabilities, and what happens. It follows the newest session and only reads, so open or close it at any time.

## Stream it

    python -m tools.obs_setup               once: adds a profile and a scene called Platinum to OBS (1080p, 30 fps, 6000 kbps, NVENC, no sound)
    python -m tools.stream plat6            keeps the game going from that save, session after session, at the console's speed; Ctrl+C saves
    obs --profile Platinum --collection Platinum

Put the address and the key of the stream in OBS (Settings, Stream), never in this repository. The scene shows http://127.0.0.1:7795/?stream, which says
"Back in a moment" between two sessions. If the picture is black, turn off the browser hardware acceleration in OBS (Settings, Advanced).

`python -m tools.make_clip logs/clips/NAME.json` cuts a short tall clip for a phone out of recorded sessions; the format of the cut is in the file's help.

## Nuzlocke

`NUZLOCKE=1` makes a session a Nuzlocke. `brain/nuzlocke.py` keeps the rules, so no model can bend them:

- A Pokémon that faints is dead, also after the Pokémon Center: it is never offered again, and it is moved out of the first place.
- Only the first wild Pokémon of each area can be caught, once there are balls. A species already caught does not count as the first one.
- The run ends when nobody is left alive or a battle is lost.

The tested model sets the goals and writes a short battle plan when a hard battle starts, when another Pokémon comes in and when
HP gets low (at most 6 per battle). Jev plays the turns from that plan and may change Pokémon. Runs are ranked by how far they got
in the story, then badges, then fewer dead, then cost.

    NUZLOCKE=1 GAME_MINUTES=60 USD=3 tools/race.sh nuz1 nuzstart - 3 7200 claude qwen codex mistral

`GAME_MINUTES` counts only the time that actions take in the game, so a slow model is not punished. `nuzstart` is a save on
Route 202 with Turtwig and the first five Poké Balls. `BATTLE_MODEL` writes the battle plans with another model than `BIG_MODEL`.

## Recording and benchmark

`tools/session.sh` films the game and keeps every decision in `logs/rec/NAME/`: `game.mkv` with the game frame of each picture in `frames.txt`, `events.jsonl` (what was asked, the options, the choice and its probabilities, goals, dialog, tokens, seconds and list price of every model call) and screenshots in `shots/`.

    python -m tools.make_video NAME          # logs/rec/NAME/video.mp4: the game beside the map, the choices, the goals and the cost
    tools/freeze.sh                          # copy the code to .bench/, so edits do not change a race that is running
    cd .bench && tools/race.sh race1 bedroom party:1 3 400     # 3 rounds, at most 400 s each; teams: claude sonnet qwen codex mistral
    python -m tools.benchmark                # how many got there, time, choices, plans and cost per team

- Planning models are `claude:...` (`claude -p`), `codex:...` (`codex exec`, read-only), `vibe:...` (Mistral) or `unlimited:...` (QDivZero). Jev makes the choices in all teams.
- The cost is the pay-as-you-go list price, to compare models; a subscription does not charge it. Prices, with source and date, are in `brain/prices.json`; `claude -p` reports its own.
- `PLATINUM_PORT=7791` runs a second emulator beside the first.

## Status

- Bridge, input injection, touch, savestates, screenshots: working
- Sensor RAM map: wired and verified against live gameplay
  - `sFieldSystem` static (0x021BF680, or 0x021C07DC while a battle reuses it) → FieldSystem → Location / PlayerAvatar / MapObject
  - `/state` returns scene, map id, player grid x/z/facing, gender
  - Party: entry 2 of the SaveData body, decrypted in `bridge/story.py`
- Intro automation: title → Rowan script → bedroom driven by `tools/driver.py`
  (note: intro touch boxes need ≥10-frame key holds; bottom screen starts at
  composite row 196 of 388)
- Savestates: `rom/states/bedroom.ds0` = post-intro bedroom, control returned
- System 2 harness (`tools/brain.py`) + System 1 controllers: drives the map
  autonomously (frontier BFS over visited tiles, learned walls are *edges*,
  failed walk targets are memoized; WalkController aborts early on
  blocked/unreachable instead of burning its frame budget, and only aligned
  bumps count as wall evidence)

## Sensor map (calibrated)

```
sFieldSystem (0x021BF680) -> FieldSystem*
FS+0x0C SaveData*   FS+0x1C Location*   FS+0x38 MapObjectManager*   FS+0x3C PlayerAvatar*
Location:    mapHeaderID@0  warpId@4  x@8  z@0xC  facing@0x10
PlayerAvatar: gender@0x20   MapObject*@0x30
MapObject:   facingDir@0x28  x@0x64  y@0x68  z@0x6C  pos.fx32@0x70
sSaveDataPtr (0x021C0794) -> SaveData*  (body @+0x14; page table @+0x20024, party = entry 2)
```
