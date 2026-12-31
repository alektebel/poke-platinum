#!/usr/bin/env python3
"""Cut a short clip for social media out of recorded sessions: tall, few words, readable on a phone.

    python -m tools.make_clip logs/clips/rival.json [--still 12.5]      writes logs/clips/rival.mp4 (or one picture of it)

The cut is a list of {"from": session, "first": picture, "last": picture, "speed": 2, "caption": "..."}. Pictures are those of
logs/rec/<session>/game.mkv; at speed 1 the game runs at twice its own pace. "hold": how long it stays still at each decision, in pictures.
"""
import argparse
import bisect
import json
import os
import re
import subprocess

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1350, 30
PLATINUM, SHELL, INK, SOFT, RED, LIT = "#d5dae0", "#aab3bd", "#17202b", "#4a5665", "#ad1f17", "#ff5a4d"
MAP = {"#": "#6d7680", ".": "#3f474f", '"': "#57b847", "~": "#3f8fe0"}
FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge", "web", "fonts")
GAME, BOX = (28, 158, 1024, 768), (22, 948, 1036, 380)


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name + ".woff2"), size)


CAPTION, SMALL, MONO, TINY = font("schibsted-700", 47), font("schibsted-400", 34), font("departure-mono", 33), font("departure-mono", 22)
ASK = {"place": "Where to go?", "move": "Which move?", "answer": "What to answer?", "send": "Who goes next?"}


def lines(d, text, f, width):
    out = [""]
    for w in text.split():
        t = f"{out[-1]} {w}".strip()
        if d.textlength(t, font=f) > width and out[-1]:
            out.append(w)
        else:
            out[-1] = t
    return out


def cut(d, text, f, width):
    while d.textlength(text, font=f) > width:
        text = text[:-2].rstrip() + "…"
    return text


def panel(caption, choice, grown=1.0, end=None):
    """Everything but the game. `grown`: how far the bars have opened, 0 to 1."""
    im = Image.new("RGB", (W, H), PLATINUM)
    d = ImageDraw.Draw(im)
    text = lines(d, caption, CAPTION, W - 56)
    if len(text) == 2:                               # two lines of about the same length
        w = caption.split()
        text = min(([" ".join(w[:i]), " ".join(w[i:])] for i in range(1, len(w))), key=lambda t: max(d.textlength(x, font=CAPTION) for x in t))
    for i, t in enumerate(text[:2]):
        d.text((28, (26 if len(text) > 1 else 54) + 56 * i), t, font=CAPTION, fill=INK)
    gx, gy, gw, gh = GAME
    d.rounded_rectangle((gx - 6, gy - 6, gx + gw + 5, gy + gh + 5), 10, fill=SHELL)
    x, y, w, h = BOX
    d.rounded_rectangle((x, y, x + w, y + h), 10, fill="#000000", outline=SHELL, width=6)
    if end:
        for i, (who, what) in enumerate(end):
            d.text((x + 34, y + 34 + 82 * i), who, font=MONO, fill=LIT if who == "Jev" else "#ffffff")
            d.text((x + 310, y + 34 + 82 * i), what, font=MONO, fill="#c9ced4")
        return im
    if not choice:
        return im
    st, p = choice["state"], choice["probabilities"]
    top = sorted(choice["options"], key=lambda k: (-(p.get(k) or 0), k != choice["pick"]))
    left, oy, count = x + 26, y + 22, 3
    if st.get("map"):
        rows = st["map"]
        r0, c0 = next((r, row.index("@")) for r, row in enumerate(rows) if "@" in row)
        for r in range(14):
            for c in range(28):
                rr, cc = r0 - 7 + r, c0 - 14 + c
                s = rows[rr][cc] if 0 <= rr < len(rows) and 0 <= cc < len(rows[rr]) else " "
                px, py = x + 24 + 14 * c, y + 22 + 24 * r
                if s == "@" or s == choice["pick"]:
                    d.rectangle((px - 1, py + 1, px + 13, py + 23), fill="#ffffff" if s == "@" else RED)
                d.text((px, py), s, font=TINY, fill="#000000" if s == "@" else "#ffffff" if s == choice["pick"] else MAP.get(s, "#ffcf4a"))
        left, count = x + 450, 4
    battle = st if st.get("mine") else st.get("battle") or {}
    for side in ("rival", "mine"):
        m = battle.get(side)
        if m:
            hp = int(str(m["hp"]).rstrip("%"))
            n = max(1, round(hp / 5)) if hp else 0
            d.text((left, oy), f"{m['pokemon']} {m['level']}", font=MONO, fill="#ffffff")
            d.text((left + 336, oy), "[" + " " * 20 + "]", font=MONO, fill="#6d7680")
            d.text((left + 357, oy), "#" * n, font=MONO, fill="#5fd04a" if hp > 50 else "#ffcf4a" if hp > 20 else LIT)
            d.text((left + 819, oy), f"{hp}%", font=MONO, fill="#ffffff")
            oy += 44
    oy += 14 if battle else 0
    d.text((left, oy), ASK.get(choice["about"], "What to do?"), font=MONO, fill="#ffffff")
    who = "Jev" if st.get("map") else f"Jev, {choice['seconds']:.1f} s"
    d.text((x + w - 26 - d.textlength(who, font=MONO), oy), who, font=MONO, fill=LIT)
    oy += 54
    right = x + w - 26
    for k in top[:count]:
        share, mine = p.get(k) or 0, k == choice["pick"]
        d.rectangle((left, oy, right, oy + 46), fill="#14181c")
        if share * grown > .004:
            d.rectangle((left, oy, left + (right - left) * share * grown, oy + 46), fill=RED if mine else "#3a4249")
        name = choice["options"][k].split(" [")[0]
        name = name.split(":")[0] if choice["about"] == "move" else name
        name = re.sub(r"^(\w+) exit to ", r"\1 to ", name).removeprefix("door to ").removeprefix("nearest ")
        name = "Run away" if name.startswith("Run away") else name.split(",")[0]
        pct = f"{100 * share:.0f}%"
        d.text((left + 12, oy + 5), cut(d, name[0].upper() + name[1:], MONO, right - left - 120), font=MONO, fill="#ffffff" if mine else "#a9b1b9")
        d.text((right - 12 - d.textlength(pct, font=MONO), oy + 5), pct, font=MONO, fill="#ffffff" if mine else "#a9b1b9")
        oy += 54
    return im


def pictures(name, first, last):
    """The pictures of a film from first to last, as raw bytes."""
    p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-threads", "2", "-ss", f"{max(0, first - .5) / 15:.4f}", "-i", f"logs/rec/{name}/game.mkv", "-frames:v", str(last - first),
                          "-fps_mode", "passthrough", "-vf", "crop=256:192:0:0,setpts=N/15/TB", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    while len(raw := p.stdout.read(256 * 192 * 3)) == 256 * 192 * 3:
        yield raw
    p.wait()


def film(spec):
    """Every picture of the clip."""
    im, game = None, None
    for s in spec["cut"]:
        events = [json.loads(x) for x in open(f"logs/rec/{s['from']}/events.jsonl")]
        frames = [int(x) for x in open(f"logs/rec/{s['from']}/frames.txt")]
        choices = [(bisect.bisect_left(frames, e["frame"]), e) for e in events if e["kind"] == "choice"]
        first, last, speed, hold = s["first"], s["last"], s.get("speed", 2), s.get("hold", 12)
        choice = next((e for i, e in reversed(choices) if i < first), None) if s.get("keep", True) else None
        todo, due, base = [c for c in choices if first <= c[0] < last], 0.0, panel(s["caption"], choice)
        for i, raw in enumerate(pictures(s["from"], first, last)):
            new = None
            while todo and todo[0][0] <= first + i:
                new = todo.pop(0)[1]
            if i < due and not new and game:
                continue
            due = max(due, i) + speed if i >= due else due
            game = Image.frombytes("RGB", (256, 192), raw).resize(GAME[2:], Image.NEAREST)
            if new:
                for k in range(hold):
                    base = panel(s["caption"], new, min(1, (k + 1) / 7) if hold > 7 else 1)
                    base.paste(game, GAME[:2])
                    yield base
            im = base
            im.paste(game, GAME[:2])
            yield im
    if spec.get("end"):
        im = panel(spec["end"]["caption"], None, end=spec["end"]["lines"])
        im.paste(game, GAME[:2])
        for _ in range(int(spec["end"].get("seconds", 4) * FPS)):
            yield im


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec")
    ap.add_argument("--still", type=float, action="append", help="save only the picture at this second (can be repeated)")
    a = ap.parse_args()
    spec, base = json.load(open(a.spec)), os.path.splitext(a.spec)[0]
    if a.still:
        want = {int(t * FPS): t for t in a.still}
        for n, im in enumerate(film(spec)):
            if n in want:
                im.save(f"{base}_{want[n]:g}.png")
        return print(f"{n / FPS:.1f} s in all")
    write = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-threads", "3",
                              "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", base + ".mp4"], stdin=subprocess.PIPE)
    n = 0
    for n, im in enumerate(film(spec), 1):
        write.stdin.write(im.tobytes())
    write.stdin.close()
    if write.wait():
        raise SystemExit("ffmpeg failed")
    print(f"{base}.mp4: {n / FPS:.1f} s")


if __name__ == "__main__":
    main()
