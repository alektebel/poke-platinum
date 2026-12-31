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
    return " + ".join(dict.fromkeys((r["big"], r["light"])))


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


def main():
    if not os.path.exists(FILE):
        sys.exit("no sessions yet")
    rows = [json.loads(x) for x in open(FILE)]
    head = f"  {'planning models':<62} {'ok':<6} {'time':>7} {'game':>9} {'choices':>7} {'plans':>6} {'list $':>9}"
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
