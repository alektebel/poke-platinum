# An AI plays Pokémon Platinum by reading it

[![The text the AI reads beside the real game](docs/demo.gif)](https://cdn.jsdelivr.net/gh/alektebel/poke-platinum@main/docs/video.mp4)

It never looks at the screen. The game's memory becomes text: a map made of characters, what people say, who is fighting. Claude plans, a fast model called [Jev](https://typesafe.ai) makes every choice, and plain code does the walking and presses the buttons.

**[Watch the video](https://cdn.jsdelivr.net/gh/alektebel/poke-platinum@main/docs/video.mp4)** (49 seconds, no sound).

## How far it got

From its first Pokémon to its first badge, won with 4 HP left:

| | |
|---|---|
| Choices by Jev | 318, about 0.17 seconds each |
| Plans by Claude | 94: 8 big goals and 86 lists of steps |
| Game time | 73 minutes |
| Model calls | $2.12 at list price |

It was not one sitting. The game was saved and loaded again while the code learned new screens, such as shops and evolutions.

## What it reads

This is Sandgem Town. `@` is the player, `#` is blocked, `"` is tall grass, `v` is a ledge, and each letter is a place it can choose:

```text
""##vvvvv########vvvvvvvvv###
""##.....########.........###
""""......""""""...T......###
""""......""""""..........###
""""......""""""..........###
################..........###
################....A.....###
####################@.....###
####################......###
################..........###
################......#######
################......#######
####I##....##E##D....B#C#####
.K........................###

A) north exit to Route 202, 1 steps [been there]
C) door to Sandgem Town Mart, 14 steps [never used]
E) door to Sandgem Town Pokemon Center 1F, 18 steps [never used]
I) door to Sandgem Town Pokemon Research Lab, 27 steps [been there and was told: "Rowan: Hm! Good answer! ...
```

The step was "Enter the Pokemon Center", and Jev picked `E`. (Some rows and options are left out here.)

## Who decides what

| | Who | For example |
|---|---|---|
| Big goal | Claude Opus | "Beat Roark, the Oreburgh Gym Leader, and get his Badge" |
| Steps | Claude Sonnet | 3 to 6 small ones: "Talk to the nurse to heal the whole party" |
| Choice | Jev | which place, which answer, which move, when to throw a ball |
| Movement | code | the shortest way there, and every button |

Each step carries a check that the code can verify, such as "is in Oreburgh City" or "has 6 balls", so no model decides by itself that something is finished. Sonnet plans again when somebody says something new, a road stays closed, Jev is unsure or nothing new happens.

- **Fights:** Jev sees both Pokémon, what each move would do, and what a Potion would give back. When one faints, it chooses the next.
- **Catching:** it also gets the balls as options, with the chance to catch now (the game's own formula) and after each attack.
- **Hidden moves:** when an HM is in the bag and nobody knows it, the fast player chooses who learns it and code goes through the menus.
- **Shops:** Sonnet writes the shopping list, and code checks it against the stock and the money.
- **Getting stuck:** when nothing changes for a while, a watchdog presses A, then B, then goes back to the last save.

### What it cannot do yet

Teach a hidden move to a Pokémon that already knows four moves. Rock Smash works in the real game; Cut, Surf, Strength and the others are taught the same way, but nothing has tried them on a tree, on water or on a boulder yet. Potions outside battle, double battles with two Pokémon of its own, and the PC boxes.

## Run it

You need Linux, Python 3.12, `xvfb-run`, `ffmpeg`, your own copy of Pokémon Platinum (US version) in `rom/`, a key for Jev in `JEV_TOKEN`, and Claude Code logged in: Claude is asked through `claude -p` and uses that plan's quota. No part of the game is in this repository.

```bash
python3 -m venv .venv && .venv/bin/pip install py-desmume pillow httpx pytest
.venv/bin/python -m pytest -q tests                # needs neither the game nor a key

mkdir -p rom/states
.venv/bin/python run_bridge.py                     # the emulator, on port 7790
.venv/bin/python tools/intro.py rom/states/bedroom.ds0      # in another terminal: from "New game" to the bedroom, then saves

tools/session.sh bedroom party:1 starter           # load, play until it has a Pokemon, save as "starter", stop
tools/session.sh starter "map:Sandgem Town" sandgem
```

`MISSION="..." tools/session.sh ...` changes what the big goals aim at. `BIG_MODEL` and `LIGHT_MODEL` change who plans; if Claude fails, Qwen on QDivZero answers when there is a `QDIV_key`. `tools/torre.sh` runs the emulator on another computer (address in `.remote.env`).

## Watch it live

    python -m tools.live          # then open http://127.0.0.1:7795

The page shows the real screen beside the text that is read, the big goal, the small goals, every choice of Jev with its
probabilities, and what happens. It follows the newest session and only reads, so open or close it at any time.

## Stream it

    python -m tools.obs_setup               once: adds a profile and a scene called Platinum to OBS (1080p, 30 fps, 6000 kbps, NVENC, no sound)
    python -m tools.stream plat6            keeps the game going from that save, session after session, at the console's speed; Ctrl+C saves
    obs --profile Platinum --collection Platinum

Put the address and the key of the stream in OBS (Settings, Stream), never in this repository. The scene shows http://127.0.0.1:7795/?stream, which says
"Back in a moment" between two sessions. With `FAST_MODEL=juan-14b` it also starts Juan, with fewer layers on the graphics card (`LAYERS=24`) so that OBS fits beside him. If the picture is black, turn off the browser hardware acceleration in OBS (Settings, Advanced).

`python -m tools.make_clip logs/clips/NAME.json` cuts a short tall clip for a phone out of recorded sessions; the format of the cut is in the file's help.

## Jev against Juan

`FAST_MODEL=juan` puts an open model that runs on this computer ([Juan](https://huggingface.co/sergiogmn/juan-mini-4b)) in the place of Jev; `FAST_MODEL=random` picks anything, to see how much the choices matter. Same save, same planners:

    tools/juan.sh                                                              starts Juan on the graphics card
    tools/juan.sh 14b                                                          or the bigger one, for FAST_MODEL=juan-14b: it needs 8 GB on the card and 4 GB of memory
    tools/race.sh duel1 mart "map:Oreburgh City" 3 3600 jev juan random        not during a stream: the live page follows the newest session
    python -m tools.timesteps duel1                                            decisions and game time to each place

### A run of days, alone

    cp rom/states/bedroom.ds0 rom/states/juan14b0.ds0      the name of the save is the name of the run
    tools/alone.sh start juan14b0                          a new run in the background, with Juan 14B and a frozen copy of the code
    tools/alone.sh status                                  how far it is, with the last landmarks
    tools/alone.sh stop                                    saves and stops; "start" without a name goes on
    python -m brain.landmarks juan14b                      when it reached each place, badge, Pokémon and key item: clock, timesteps, choices
    python -m brain.landmarks juan14b jev                  two runs side by side

It starts again by itself after a crash, starts Juan again if he falls, waits while Claude does not answer, keeps the laptop awake, and stops after five hours without anything new.

### Who finishes the game in fewer timesteps

A timestep is one frame of the console that an action used, 60 a second. The time a model thinks does not count, so a slow model or a busy computer changes nothing.
Forty hours of play are 8.6 million. The total goes from save to save and is on the live page; `tools.stream` also counts the sessions that got stuck and were thrown away, and it
ends by itself when the game marks the story as completed (`--until champion`; `badges:3` works too). A fair run plays the whole way with the same models, from `bedroom`.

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
- `python -m tools.make_intro` makes the video at the top of this page.
- The cost is the pay-as-you-go list price, to compare models; a subscription does not charge it. Prices, with source and date, are in `brain/prices.json`; `claude -p` reports its own.
- `PLATINUM_PORT=7791` runs a second emulator beside the first.

## Inside

[docs/INTERNALS.md](docs/INTERNALS.md) has the layout of the bridge, its endpoints, the first dashboard and the addresses in the game's memory.

Pokémon belongs to Nintendo, Creatures and GAME FREAK. This is a fan experiment and has nothing to do with them.
