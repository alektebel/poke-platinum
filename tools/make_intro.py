#!/usr/bin/env python3
"""Make the video that presents the project, docs/video.mp4, out of recorded sessions (1920x1080, no sound).

    python -m tools.make_intro                       the whole video
    python -m tools.make_intro --still 3 --still 20  only the pictures at those seconds, in logs/clips/

Everything on screen comes from the recordings in logs/rec: the maps, the goals, the options and their probabilities.
"""
import argparse
import bisect
import json
import os
import subprocess
from collections import deque

from PIL import Image, ImageDraw

from tools.make_clip import INK, LIT, MAP, PLATINUM, RED, SHELL, SOFT, font, lines

W, H, FPS = 1920, 1080, 30
BIG, SMALL, WHITE, GREY = "#e3b341", "#6db1f2", "#ffffff", "#8d969f"            # who decides: Claude Opus, Claude Sonnet; Jev is LIT
GAME, TEXT = (40, 178, 1024, 768), (1104, 178, 776, 768)
TITLE, NOTE, MONO, TINY = font("schibsted-700", 76), font("schibsted-400", 32), font("departure-mono", 33), font("departure-mono", 22)
END = font("schibsted-700", 118)


def ease(x):
    x = min(1, max(0, x))
    return 1 - (1 - x) ** 3


class Session:
    """A recorded session: its pictures and its diary."""

    def __init__(self, name):
        self.name = name
        self.frames = [int(x) for x in open(f"logs/rec/{name}/frames.txt") if x.strip()]
        self.events = [json.loads(x) for x in open(f"logs/rec/{name}/events.jsonl")]

    def at(self, e):
        return bisect.bisect_left(self.frames, e["frame"])

    def choice(self, picture):
        return next(e for e in self.events if e["kind"] == "choice" and self.at(e) == picture)

    def pictures(self, first, last):
        p = subprocess.run(["ffmpeg", "-loglevel", "error", "-threads", "2", "-ss", str(first / 15), "-i", f"logs/rec/{self.name}/game.mkv", "-frames:v", str(last - first),
                            "-vf", "crop=256:192:0:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        size = 256 * 192 * 3
        return [Image.frombytes("RGB", (256, 192), p[i:i + size]) for i in range(0, len(p) - size + 1, size)]


def cut(d, text, f, width):
    if d.textlength(text, font=f) <= width:
        return text
    while d.textlength(text + "…", font=f) > width:
        text = text[:-1].rstrip(" ,.(")
    return text + "…"


# -- what the text console shows ----------------------------------------------------------------------------
def route(rows, goal):
    """The shortest walk from @ to the letter, as the code would plan it."""
    find = lambda ch: next((r, row.index(ch)) for r, row in enumerate(rows) if ch in row)
    start, end = find("@"), find(goal)
    back, todo = {start: None}, deque([start])
    while todo:
        at = todo.popleft()
        if at == end:
            break
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            r, c = n = at[0] + dr, at[1] + dc
            if n not in back and 0 <= r < len(rows) and 0 <= c < len(rows[r]) and (rows[r][c] in '."' or n == end):
                back[n] = at
                todo.append(n)
    way, at = [], back.get(end)
    while at and at != start:
        way.append(at)
        at = back[at]
    return way[::-1]


def draw_map(d, choice, shown=1.0, mark=0.0, walk=0.0, top=0, count=24, left=0, cell=(21, 31)):
    rows, pick = choice["state"]["map"], choice["pick"]
    cols, (cw, ch) = TEXT[2] // cell[0] - 1, cell
    ox, oy = (TEXT[2] - cols * cw) // 2, 14
    way = route(rows, pick) if walk else []
    way = set(way[:round(len(way) * walk)])
    limit = shown * count * cols
    for r in range(count):
        for c in range(cols):
            if r * cols + c > limit:
                return
            rr, cc = top + r, left + c
            s = rows[rr][cc] if rr < len(rows) and cc < len(rows[rr]) else " "
            x, y = ox + c * cw, oy + r * ch
            if s == "@":
                d.rectangle((x - 1, y + 2, x + cw - 1, y + ch - 1), fill=WHITE)
            elif s == pick and mark:
                g = 26 * (1 - ease(mark))
                d.rectangle((x - 2 - g, y + 1 - g, x + cw + g, y + ch + g), fill=RED if mark > .5 else None, outline=LIT, width=2)
            if (rr, cc) in way:
                d.rectangle((x + 6, y + 11, x + 13, y + 18), fill=LIT)
            elif s != " ":
                d.text((x, y), s, font=MONO, fill="#000000" if s == "@" else WHITE if s == pick and mark else MAP.get(s, "#ffcf4a"))


def label(key, text):
    if key.startswith("move"):
        return text.split(":")[0]
    if key.startswith("ball"):
        return "Throw a Poké Ball"
    return "Use a Potion" if key.startswith("heal") else "Run away" if key == "run" else text.split(" [")[0].split(", ")[0]


def draw_options(d, choice, y, grown, count=4, letters=True):
    p, options = choice["probabilities"], choice["options"]
    for k in sorted(options, key=lambda k: (-(p.get(k) or 0), k != choice["pick"]))[:count]:
        share, mine = p.get(k) or 0, k == choice["pick"]
        d.rectangle((22, y, 754, y + 50), fill="#14181c")
        if share * grown > .004:
            d.rectangle((22, y, 22 + 732 * share * ease(grown), y + 50), fill=RED if mine else "#343c44")
        d.text((36, y + 7), cut(d, (f"{k} " if letters else "") + label(k, options[k]), MONO, 610), font=MONO, fill=WHITE if mine else GREY)
        n = f"{share * ease(grown):.0%}"
        d.text((742 - d.textlength(n, font=MONO), y + 7), n, font=MONO, fill=WHITE if mine else GREY)
        y += 58
    return y


def draw_fight(d, choice, grown):
    y = 26
    for side in ("rival", "mine"):
        m = choice["state"][side]
        hp = int(str(m["hp"]).rstrip("%"))
        d.text((24, y), f"{m['pokemon']} L{m['level']}", font=MONO, fill=WHITE)
        n = f"{hp}%"
        d.text((752 - d.textlength(n, font=MONO), y), n, font=MONO, fill=WHITE)
        d.text((24, y + 42), "[" + " " * 33 + "]", font=MONO, fill="#6d7680")
        d.text((45, y + 42), "#" * (max(1, round(hp * .33)) if hp else 0), font=MONO, fill="#5fd04a" if hp > 50 else "#ffcf4a" if hp > 20 else LIT)
        y += 118
    d.line((0, y + 6, TEXT[2], y + 6), fill=SHELL, width=6)
    who = f"Jev, {choice['seconds']:.2f} s"
    d.text((24, y + 34), "Which move?", font=MONO, fill=WHITE)
    d.text((752 - d.textlength(who, font=MONO), y + 34), who, font=MONO, fill=LIT)
    draw_options(d, choice, y + 92, grown, 6, letters=False)


def in_two(d, text, width):
    """As many whole parts of the sentence as fit in two lines."""
    parts = text.rstrip(".").split(", ")
    for n in range(len(parts), 0, -1):
        got = lines(d, ", ".join(parts[:n]).split(" (")[0], MONO, width)
        if len(got) <= 2:
            return got
    return [got[0], cut(d, " ".join(got[1:]), MONO, width)]


def draw_layers(d, k, big, small, done, choice=None, steps=0, won=False):
    """The four who decide, one after the other. k: output pictures since the scene began."""
    y = 18
    d.text((24, y), "Claude Opus: the big goal", font=MONO, fill=BIG)
    if won:
        d.text((752 - d.textlength("Done", font=MONO), y), "Done", font=MONO, fill=BIG)
    y += 42
    left = int((k - 4) * 2)
    for t in big:
        d.text((24, y), t[:max(0, left)], font=MONO, fill=WHITE)
        left -= len(t)
        y += 35
    y += 14
    if k > 75:
        d.text((24, y), "Claude Sonnet: the steps", font=MONO, fill=SMALL)
    y += 42
    for i in range(len(small)):
        two = in_two(d, small[i], 690)
        if k >= 84 + 14 * i:
            d.rectangle((26, y + 9, 46, y + 29), fill=SMALL if i < done else None, outline=SMALL, width=3)
            for j, t in enumerate(two):
                d.text((62, y + 35 * j), t, font=MONO, fill=WHITE if i == done else GREY)
        y += 35 * len(two) + 6
    y += 10
    if choice and k > 160:
        who = f"{choice['seconds']:.2f} s"
        d.text((24, y), "Jev: the choice", font=MONO, fill=LIT)
        d.text((752 - d.textlength(who, font=MONO), y), who, font=MONO, fill=LIT)
        draw_options(d, choice, y + 44, (k - 164) / 12, 2)
    if steps:
        d.text((24, 768 - 48), f"Code: the walk, {steps} steps", font=MONO, fill=WHITE)


# -- one picture of the video -------------------------------------------------------------------------------
def frame(caption, draw=None, game=None, slide=1.0, notes=("", "")):
    """slide: 0 = the text console alone in the middle, 1 = both side by side."""
    im = Image.new("RGB", (W, H), PLATINUM)
    d = ImageDraw.Draw(im)
    d.text((40, 48), caption, font=TITLE, fill=INK)
    s = ease(slide)
    gx, gy, gw, gh = GAME
    if game and s > 0:
        x = round(gx - (1 - s) * (gw + 60))
        d.rounded_rectangle((x - 6, gy - 6, x + gw + 5, gy + gh + 5), 10, fill=SHELL)
        im.paste(game.resize((gw, gh), Image.NEAREST), (x, gy))
    if draw:
        x, y, w, h = TEXT
        x = round((W - w) / 2 + (x - (W - w) / 2) * s)
        d.rounded_rectangle((x - 6, y - 6, x + w + 5, y + h + 5), 10, fill=SHELL)
        inside = Image.new("RGB", (w, h), "#000000")
        draw(ImageDraw.Draw(inside))
        im.paste(inside, (x, y))
    if s == 1:
        d.text((gx, 976), notes[0], font=NOTE, fill=SOFT)
        d.text((TEXT[0], 976), notes[1], font=NOTE, fill=SOFT)
    return im


def pace(session, first, last, speed):
    """How fast the game goes on screen, against the console."""
    real = speed * FPS * (session.frames[last - 1] - session.frames[first]) / (last - first) / 60
    return "The real game" + (f", {real:.0f} times as fast" if real >= 1.5 else "")


def run(session, first, last, speed, caption, draw, note, start=0):
    """Play a piece of the game; draw(d, k) gets the output picture number."""
    pics, tag = session.pictures(first, last), pace(session, first, last, speed)
    for k in range(int(len(pics) / speed)):
        text = caption(k) if callable(caption) else caption
        yield frame(text, lambda d: draw(d, start + k), pics[min(len(pics) - 1, int(k * speed))], notes=(tag, note))


# -- the scenes ---------------------------------------------------------------------------------------------
def hook():
    s = Session("plat1")
    c = s.choice(54)
    pics, tag = s.pictures(54, 152), pace(s, 54, 152, .8)
    here = lambda **k: lambda d: draw_map(d, c, **k)
    for k in range(75):
        yield frame("This AI never sees the game. It reads this.", here(shown=(k + 1) / 36), slide=0)
    for k in range(58):
        yield frame("It picks a place: E, the Pokémon Center.", here(mark=(k + 1) / 12, walk=max(0, (k - 16) / 26)), slide=0)
    for k in range(14 + int(98 / .8)):
        yield frame("And this is the real game.", here(mark=1, walk=1), pics[min(97, int(max(0, k - 14) * .8))], slide=(k + 1) / 16, notes=(tag, "What the models read: Sandgem Town"))


def gym_plan():
    """The big goal and the last three of its steps, as they stood when the walk to the Gym began."""
    s = Session("plat9")
    before = [e for e in s.events if e.get("frame") and s.at(e) <= 8376]
    goal = [e for e in before if e["kind"] == "big_goal"][-1]["goal"]["goal"].split(". ")[0] + "."
    return s, lines(ImageDraw.Draw(Image.new("RGB", (9, 9))), goal, MONO, 728), [g["goal"] for g in [e for e in before if e["kind"] == "local_goals"][-1]["goals"]][-3:]


def layers():
    s, big, small = gym_plan()
    c = s.choice(8593)
    yield from run(s, 8376, 8492, 116 / 162, lambda k: "Claude Opus sets a big goal." if k < 76 else "Claude Sonnet splits it into steps.", lambda d, k: draw_layers(d, k, big, small, 0), "Who decides what")
    door, tag = s.pictures(8609, 8610)[0], pace(s, 8609, 8722, 1)
    for k in range(66):
        yield frame("Jev chooses, in 0.16 seconds.", lambda d: draw_layers(d, 162 + k, big, small, 2, c), door, notes=(tag, "Who decides what"))
    yield from run(s, 8609, 8722, 1, "And plain code walks there.", lambda d, k: draw_layers(d, 999, big, small, 2, c, steps=21), "Who decides what")


def fight():
    s = Session("plat9")

    def turn(first, last, speed, caption, hold):
        c = s.choice(first)
        still = s.pictures(first, first + 1)[0]
        for k in range(hold):
            yield frame(caption, lambda d: draw_fight(d, c, (k + 1) / 12), still, notes=("The real game", "What Jev reads, and what it picks"))
        yield from run(s, first + 1, last, speed, caption, lambda d, k: draw_fight(d, c, 1), "What Jev reads, and what it picks")
    yield from turn(12216, 12371, 2.6, "The first Gym Leader. Razor Leaf misses.", 40)
    yield from turn(12371, 12479, 2.6, "Turtwig flinches. It is down to 36%.", 14)
    yield from turn(12479, 12800, 2.3, "It could take a Potion. It attacks.", 62)


def badge():
    s, big, small = gym_plan()
    c = s.choice(12479)
    won = {**c, "state": {"rival": {**c["state"]["rival"], "hp": "0%"}, "mine": {**c["state"]["mine"], "hp": "9%"}}}
    yield from run(s, 12800, 12905, 2.2, "One hit. Turtwig wins with 4 HP left.", lambda d, k: draw_fight(d, won, 1), "What Jev reads, and what it picks")
    yield from run(s, 13070, 13190, 1.4, "The first badge.", lambda d, k: draw_layers(d, 999, big, small, 3, won=True), "Who decides what")


def catches():
    s, note = Session("plat11"), "What Jev reads, and what it picks"
    for first, last, speed, caption in ((7386, 7640, 4, "It catches Pokémon too: weaken it first…"), (7728, 8030, 4, "…and then throw the ball.")):
        c = s.choice(first)
        still = s.pictures(first, first + 1)[0]
        for k in range(30):
            yield frame(caption, lambda d: draw_fight(d, c, (k + 1) / 12), still, notes=("The real game", note))
        yield from run(s, first + 1, last, speed, caption, lambda d, k: draw_fight(d, c, 1), note)


def totals():
    """From the first Pokemon to the badge, added up from the diaries."""
    choices = plans = frames = usd = 0
    for name in ["lap1"] + [f"plat{i}" for i in range(1, 10)]:
        s = Session(name)
        for e in s.events:
            if name == "plat9" and e.get("frame") and s.at(e) > 13490:
                break
            choices += e["kind"] == "choice"
            plans += e["kind"] in ("big_goal", "local_goals")
            usd += e.get("usd") or 0 if e["kind"] == "call" else 0
            frames += (e.get("result") or {}).get("frames") or 0 if e["kind"] == "action" else 0
    return [(f"{choices}", "choices by Jev"), (f"{plans}", "plans by Claude"), (f"{frames / 3600:.0f} min", "of game time"), (f"${usd:.2f}", "of model calls, at list price")]


def end():
    rows, last = totals(), Session("plat9").pictures(13150, 13151)[0].resize((768, 576), Image.NEAREST)
    for k in range(165):
        im = Image.new("RGB", (W, H), PLATINUM)
        d = ImageDraw.Draw(im)
        d.text((40, 60), "From its first Pokémon", font=END, fill=INK)
        d.text((40, 190), "to its first badge", font=END, fill=INK)
        d.rounded_rectangle((1106, 428, 1885, 1015), 10, fill=SHELL)
        im.paste(last, (1112, 434))
        for i, (n, what) in enumerate(rows):
            if k > 14 + 9 * i:
                d.text((44, 434 + 98 * i), n, font=font_number, fill=RED)
                d.text((330, 440 + 98 * i), what, font=font_what, fill=INK)
        if k > 60:
            d.text((44, 948), "github.com/alektebel/poke-platinum", font=font_url, fill=INK)
        yield im


font_number, font_what, font_url = font("departure-mono", 66), font("schibsted-400", 50), font("departure-mono", 44)
SCENES = [hook, layers, fight, badge, catches, end]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--still", type=float, action="append", help="save only the picture at this second (can be repeated)")
    ap.add_argument("--out", default="docs/video.mp4")
    a = ap.parse_args()
    film = (im for scene in SCENES for im in scene())
    if a.still:
        want, n = {int(t * FPS): t for t in a.still}, 0
        for n, im in enumerate(film):
            if n in want:
                im.save(f"logs/clips/intro_{want[n]:g}.png")
        return print(f"{n / FPS:.1f} s in all")
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    write = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-threads", "2",
                              "-preset", "fast", "-crf", "20", "-tune", "animation", "-pix_fmt", "yuv420p", "-movflags", "+faststart", a.out], stdin=subprocess.PIPE)
    n = 0
    for n, im in enumerate(film, 1):
        write.stdin.write(im.tobytes())
    write.stdin.close()
    if write.wait():
        raise SystemExit("ffmpeg failed")
    print(f"{a.out}: {n / FPS:.1f} s, {os.path.getsize(a.out) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
