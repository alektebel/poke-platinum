#!/usr/bin/env python3
"""When a run reached each thing for the first time: clock, timesteps, choices and cost.

    python -m brain.landmarks juan          the table of the run whose sessions are juan1, juan2...
    python -m brain.landmarks juan jev      side by side: timesteps to each landmark

One line of logs/landmarks/<run>.jsonl per landmark. It belongs to the run, not to a session, so something that is done again after going back to an older save keeps its first time.
"""
import json
import os
import sys
import time

FOLDER = "logs/landmarks"


def path(run):
    return os.path.join(FOLDER, f"{run}.jsonl")


def load(run):
    try:
        return [json.loads(x) for x in open(path(run)) if x.strip()]
    except OSError:
        return []


class Landmarks:
    """Without a name it records nothing."""

    def __init__(self, run=None, totals=None, setup=None):
        self.run, self.totals, self.setup = run, totals, setup or {}
        lines = load(run) if run else []
        self.new = bool(run) and not lines
        self.done = {(x["kind"], x["what"]) for x in lines} | {tuple(h) for x in lines for h in x.get("had", [])}
        self.defeats = sum(x["kind"] == "defeat" for x in lines)

    def write(self, kind, what, **more):
        self.done.add((kind, what))
        os.makedirs(FOLDER, exist_ok=True)
        t = self.totals()
        with open(path(self.run), "a") as f:
            f.write(json.dumps({"t": round(time.time(), 1), "when": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "what": what, "timesteps": t["timesteps"],
                                "choices": t["choices"], "usd": round(t["usd"], 4), **more}, ensure_ascii=False) + "\n")

    def add(self, kind, what, **more):
        if self.run and (kind, what) not in self.done:
            self.write(kind, what, **more)
            return True

    def defeat(self, by, **more):
        self.defeats += 1
        self.add("defeat", f"{self.defeats}: {by}", **more)

    def look(self, v):
        """Everything in this view that is there for the first time. What a new run starts with is only noted on its first line."""
        if not self.run:
            return []
        bag, trainer = v.get("bag") or {}, v.get("trainer") or {}
        f = v.get("field")
        here = {"place": f["map"]["name"]} if f else {}
        team = {**here, "party": [f"{m['species']} L{m['level']}" for m in v.get("party") or []]}
        found = [("place", f["map"]["name"], {})] if f else []
        found += [("pokemon", s, here) for s in (v.get("pokedex") or {}).get("have", [])]
        found += [("item", i, here) for k in ("key_items", "machines") for i in bag.get(k) or {}]
        found += [("badge", str(n), team) for n in range(1, trainer.get("badges", 0) + 1)]
        found += [("champion", "the game is completed", team)] if trainer.get("champion") else []
        if self.new:
            self.new = False
            self.write("start", "start", had=[[k, w] for k, w, _ in found], **self.setup, **team)
            self.done |= {(k, w) for k, w, _ in found}
            return []
        return [(k, w) for k, w, more in found if self.add(k, w, **more)]


NAME = {"place": "", "pokemon": "first ", "item": "got ", "badge": "BADGE ", "taught": "hidden move: ", "defeat": "lost battle ", "champion": "", "start": ""}


def table(run):
    lines = load(run)
    if not lines:
        return f"nothing recorded for {run}"
    t0 = lines[0]["t"]
    out = [f"{'when':<19}  {'since start':>11}  {'timesteps':>11}  {'choices':>7}  landmark"]
    for x in lines:
        s = int(x["t"] - t0)
        where = f"  ({x['place']})" if x.get("place") and x["kind"] not in ("place", "start") else ""
        out.append(f"{x['when']}  {s // 3600:>5}:{s // 60 % 60:02}:{s % 60:02}  {x['timesteps']:>11,}  {x['choices']:>7,}  {NAME[x['kind']]}{x['what']}{where}")
    return "\n".join(out)


def compare(runs):
    data = {r: {(x["kind"], x["what"]): x["timesteps"] for x in load(r) if x["kind"] not in ("start", "defeat")} for r in runs}
    order = list(dict.fromkeys(k for d in data.values() for k in d))
    out = [f"{'landmark':<44}" + "".join(f"{r:>14}" for r in runs)]
    for k in order:
        out.append(f"{(NAME[k[0]] + k[1])[:43]:<44}" + "".join(f"{data[r][k]:>14,}" if k in data[r] else f"{'-':>14}" for r in runs))
    return "\n".join(out)


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit(__doc__)
    print(table(sys.argv[1]) if len(sys.argv) == 2 else compare(sys.argv[1:]))
