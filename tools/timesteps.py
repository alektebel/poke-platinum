#!/usr/bin/env python3
"""How many timesteps each player needs: decisions, and frames of game time that its actions used (60 are one second of the console).

    python -m tools.timesteps duel1            the sessions of the race duel1, one block per player
    python -m tools.timesteps plat1 plat3      single sessions

The time that a model thinks does not count, so a slow model or a busy computer changes nothing.
"""
import glob
import json
import os
import sys
from statistics import median


def walk(events):
    """[(what, decisions, frames)] for each thing reached for the first time, and the totals."""
    frames, decisions, seen, out = 0, 0, set(), []
    for e in events:
        if e["kind"] == "choice":
            decisions += 1
        elif e["kind"] == "action":
            frames += (e.get("result") or {}).get("frames") or 0
        elif e["kind"] == "event":
            what = {"moved": lambda: "in " + e["text"].split(" -> ")[-1], "caught": lambda: "caught " + e["text"]}.get(e["event"], lambda: None)()
            if what and what not in seen:
                seen.add(what)
                out.append((what, decisions, frames))
    return out, decisions, frames


def load(name):
    path = f"logs/rec/{name}/events.jsonl"
    events = [json.loads(x) for x in open(path)]
    steps, decisions, frames = walk(events)
    end = next((e for e in events if e["kind"] == "end"), {})
    fast = next((e["model"] for e in events if e["kind"] == "choice"), "?")
    return {"name": name, "fast": fast, "steps": steps, "decisions": decisions, "frames": frames, "reached": end.get("reached"), "until": events[0].get("until")}


def names(args):
    out = []
    for a in args:
        out += [a] if os.path.exists(f"logs/rec/{a}/events.jsonl") else sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob(f"logs/rec/{a}-*/events.jsonl"))
    return out


def report(runs):
    by = {}
    for r in runs:
        by.setdefault(r["fast"], []).append(r)
    order = []
    for r in runs:
        order += [w for w, _, _ in r["steps"] if w not in order]
    print(f"{'player':<16} {'got there':>9} {'decisions':>10} {'game time':>10}   until {runs[0]['until']}")
    for fast, rs in by.items():
        ok = [r for r in rs if r["reached"]]
        cell = (f"{median(r['decisions'] for r in ok):>10.0f} {median(r['frames'] for r in ok) / 3600:>6.1f} min" if ok else f"{'-':>10} {'-':>10}")
        print(f"{fast:<16} {f'{len(ok)}/{len(rs)}':>9} {cell}")
    print("\nfirst time, median of the runs that did it: decisions / minutes of game time (runs)")
    print(f"{'':<34}" + "".join(f"{f:>26}" for f in by))
    for w in order:
        row = ""
        for rs in by.values():
            hit = [next((d, f) for x, d, f in r["steps"] if x == w) for r in rs if any(x == w for x, _, _ in r["steps"])]
            row += f"{f'{median(d for d, _ in hit):.0f} / {median(f for _, f in hit) / 3600:.1f} ({len(hit)}/{len(rs)})' if hit else '-':>26}"
        print(f"{w[:34]:<34}{row}")


if __name__ == "__main__":
    runs = [load(n) for n in names(sys.argv[1:])]
    if not runs:
        raise SystemExit(__doc__)
    report(runs)
