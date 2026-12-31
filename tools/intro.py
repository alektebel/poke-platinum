#!/usr/bin/env python3
"""New game -> bedroom, reacting to the screen. Stops when the player is in the field and saves a state.

Usage: intro.py [out.ds0] [--reset] [--shots DIR]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, ".")
from tools.driver import buttons, screen  # noqa: E402
from tools.play import cmd, get  # noqa: E402


def is_menu(img):
    """The three-row info menu: its border has one exact colour."""
    return all(max(abs(a - b) for a, b in zip(img.getpixel(p), (72, 96, 120))) < 12
               for p in ((4, 40), (5, 20), (80, 20), (139, 40)))


def on_third_row(img):
    return any(max(img.getpixel((x, y))) < 120 for x in (8, 9, 10) for y in (63, 64))


def is_ball(img):
    """The big Poke Ball on the touch screen (touch its middle button)."""
    r, g, b = img.getpixel((127, 196 + 40))
    r2, g2, b2 = img.getpixel((127, 196 + 97))
    return r > 180 and g < 120 and b < 120 and b2 > 220 and b2 >= r2


KEYS = {c: (33 + 16 * i, 98 + 19 * r) for r, row in enumerate(("ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ"))
        for i, c in enumerate(row)}
NAMES = ["JEV", "RIVAL"]


def is_keyboard(img):
    """Name entry: black top screen, white name strip and pink keys below."""
    r, g, b = img.getpixel((200, 196 + 155))
    return max(img.getpixel((128, 60))) < 20 and r > 230 and 170 < g < 235 and 160 < b < 225


def type_name(name):
    for c in name:
        touch(*KEYS[c], post=16)
    touch(216, 70, post=120)


def wait(n):
    cmd({"action": "wait", "frames": n}, timeout=170)


def tap(key, post=40):
    cmd({"action": "tap", "key": key, "frames": 6})
    wait(post)


def touch(x, y, post=60):
    cmd({"action": "touch", "x": x, "y": y})
    wait(14)
    cmd({"action": "touch_release"})
    wait(post)


def in_field():
    g = json.loads(get("/state")).get("game") or {}
    m, p = g.get("map") or {}, g.get("player") or {}
    return m.get("id") == 415 and p.get("x") is not None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", nargs="?", default="rom/states/bedroom.ds0")
    ap.add_argument("--shots")
    ap.add_argument("--reset", action="store_true", help="restart the console first")
    ap.add_argument("--steps", type=int, default=260)
    args = ap.parse_args()
    cmd({"action": "turbo", "on": True})
    if args.reset:
        cmd({"action": "reset"})
        wait(1500)
        tap("START", 200)
        tap("START", 200)
    last = None
    names = list(NAMES)
    for i in range(args.steps):
        img = screen()
        if is_menu(img):
            st = "menu"
        elif is_ball(img):
            st = "ball"
        elif is_keyboard(img):
            st = "keyboard"
        elif "yes" in buttons(img):
            st = "yes_no"
        else:
            st = "text"
        if args.shots and st != last:
            img.save(os.path.join(args.shots, f"intro_{i:03d}_{st}.png"))
        last = st
        if st == "menu":            # third row: NO INFO NEEDED
            for _ in range(4):
                if on_third_row(screen()):
                    break
                tap("DOWN", 20)
            tap("A", 80)
        elif st == "ball":
            touch(127, 97)
            tap("A", 40)   # the text before it still wants a button
        elif st == "keyboard":
            if names:
                type_name(names.pop(0))
            else:
                touch(216, 70, post=120)
        elif st == "yes_no":
            touch(*buttons(img)["yes"])
        else:
            tap("A", 40)
        if in_field():
            wait(120)
            cmd({"action": "savestate", "file": args.out})
            print(f"in the field after {i + 1} steps, saved {args.out}")
            return 0
        if args.shots and i % 10 == 9:
            img.save(os.path.join(args.shots, f"intro_{i:03d}.png"))
    print("not in the field yet; last screen kind:", last)
    return 1


if __name__ == "__main__":
    sys.exit(main())
