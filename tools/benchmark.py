#!/usr/bin/env python3
"""Compare the sessions in logs/benchmark.jsonl: one line per stretch of the game and pair of planning models.

    python -m tools.benchmark            all sessions, grouped
    python -m tools.benchmark --each     one line per session
"""
import json
import os
import sys
from statistics import median

FILE = "logs/benchmark.jsonl"


def planners(r):
    fast = r.get("fast") or "jev"
    return " + ".join(dict.fromkeys((r["big"], r["light"]))) + ("" if fast.startswith("jev") else f", played by {fast}")


def groups(rows):
    out = {}
    for r in rows:
        key = (f"{r['from']} -> {r['until']}", planners(r) + (" (MIXED: a fallback answered)" if r["mixed"] else ""))
        out.setdefault(key, []).append(r)
    return out


def line(name, rs):
    ok = [r for r in rs if r["reached"]]
    m = lambda f: median(f(r) for r in ok) if ok else None              # noqa: E731
    cell = lambda v, f: f.format(v) if v is not None else "-"          # noqa: E731
    return (f"  {name:<62} {len(ok)}/{len(rs):<4} {cell(m(lambda r: r['seconds']), '{:.0f} s'):>7} {cell(m(lambda r: r['game_frames'] / 3600), '{:.1f} min'):>9} "
            f"{cell(m(lambda r: r['stats']['jev']), '{:.0f}'):>7} {cell(m(lambda r: r['cost']['calls'] - r['stats']['jev']), '{:.0f}'):>6} "
            f"{cell(m(lambda r: r['cost']['usd']), '${:.4f}'):>9}{'  some calls have no known price' if any(r['cost']['unpriced_calls'] for r in rs) else ''}")


def nuzlocke(rows):
    """Best team first: how far, then fewer deaths, then cheaper."""
    by = {}
    for r in rows:
        by.setdefault((r["from"], r["nuzlocke"]["game_minutes"]), {}).setdefault(planners(r) + (" (MIXED)" if r["mixed"] else ""), []).append(r)
    for (start, minutes), teams in by.items():
        print(f"\nNUZLOCKE from {start}, at most {minutes} minutes of game time\n  {'planning models':<48} {'runs':>4} {'progress':>8} {'badges':>6} {'dead':>5} {'alive':>5} {'over':>5} {'list $':>8}  furthest")
        mid = {t: [median(f(r) for r in rs) for f in (lambda r: r["nuzlocke"]["progress"], lambda r: r["nuzlocke"]["badges"], lambda r: len(r["nuzlocke"]["deaths"]),
                                                      lambda r: len(r["nuzlocke"]["alive"]), lambda r: r["cost"]["usd"])] for t, rs in teams.items()}
        for t in sorted(teams, key=lambda t: (-mid[t][0], -mid[t][1], mid[t][2], mid[t][4])):
            m, rs = mid[t], teams[t]
            best = max(rs, key=lambda r: r["nuzlocke"]["progress"])["nuzlocke"]["furthest"]
            print(f"  {t:<48} {len(rs):>4} {m[0]:>8g} {m[1]:>6g} {m[2]:>5g} {m[3]:>5g} {sum(bool(r['nuzlocke']['over']) for r in rs):>3}/{len(rs)} {m[4]:>8.3f}  {best}")


def main():
    if not os.path.exists(FILE):
        sys.exit("no sessions yet")
    rows = [json.loads(x) for x in open(FILE)]
    head = f"  {'planning models':<62} {'ok':<6} {'time':>7} {'game':>9} {'choices':>7} {'plans':>6} {'list $':>9}"
    nuzlocke([r for r in rows if r.get("nuzlocke")])
    rows = [r for r in rows if not r.get("nuzlocke")]
    last = None
    for (stretch, name), rs in sorted(groups(rows).items()):
        if stretch != last:
            print(f"\n{stretch}\n{head}")
            last = stretch
        for n, group in ([(f"{r['name']}: {name}", [r]) for r in rs] if "--each" in sys.argv else [(name, rs)]):
            print(line(n, group))
    print("\nMedians of the sessions that got there. List $ is the pay-as-you-go price, not what a subscription charges.")


if __name__ == "__main__":
    main()
