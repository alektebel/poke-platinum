"""Everything the agent sees and decides, one JSON per line in <folder>/events.jsonl, stamped with the game frame.

With bridge/film.py's video it is enough to make a film of the run afterwards (tools/make_video.py).
Kinds: start, choice, big_goal, local_goals, event, battle_text, action, end. Each choice and plan also saves a screenshot.
"""
import json
import os
import time

from tools.play import get

SHOTS = {"choice", "big_goal", "local_goals", "end"}


class Diary:
    def __init__(self, folder=None, fetch=get):
        self.folder, self.fetch, self.n = folder, fetch, 0
        if folder:
            os.makedirs(os.path.join(folder, "shots"), exist_ok=True)
            self.f = open(os.path.join(folder, "events.jsonl"), "w", buffering=1)

    def add(self, kind, **data):
        if not self.folder:
            return
        self.n += 1
        line = {"n": self.n, "t": round(time.time(), 3), "frame": None, "kind": kind, **data}
        try:
            line["frame"] = json.loads(self.fetch("/ping"))["frame"]
            if kind in SHOTS:
                name = f"shots/{self.n:05d}.png"
                with open(os.path.join(self.folder, name), "wb") as f:
                    f.write(self.fetch("/screen?part=both"))
                line["shot"] = name
        except Exception as e:                   # the diary never stops the game
            line["note"] = f"{type(e).__name__}: {e}"
        self.f.write(json.dumps(line, ensure_ascii=False) + "\n")
