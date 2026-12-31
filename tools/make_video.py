#!/usr/bin/env python3
"""Turn a recorded session into a 1920x1080 video: the game, what Jev reads, its options, the goals and the cost.

    python -m tools.make_video NAME [--pictures 600] [--out file.mp4]      reads logs/rec/NAME/

The game runs at twice its speed. It holds still for a moment at every decision, so the choice can be read.
"""
import argparse
import json
import os
import subprocess
import textwrap

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
HOLD = {"battle_plan": 90, "send": 40, "big_goal": 80, "local_goals": 60, "place": 34, "answer": 26, "starter": 50, "move": 20}      # output pictures at 30 per second
BG, PANEL, TXT, DIM, ACC, OK, WARN = "#0b0e14", "#141926", "#e4e8f0", "#8892a6", "#58c4dd", "#3fd08c", "#e6b450"
FONTS = "/usr/share/fonts/noto/"


def font(size, bold=False, mono=False):
    return ImageFont.truetype(f"{FONTS}NotoSans{'Mono' if mono else ''}-{'Bold' if bold else 'Regular'}.ttf", size)


F = {"small": font(20), "text": font(25), "bold": font(25, True), "big": font(31, True), "said": font(32), "map": font(17, mono=True), "mapb": font(17, True, True)}


def short(model):
    return model.split(":")[-1].split("/")[-1]


def wrap(d, text, f, width, lines):
    out, n = [], max(8, int(width / (d.textlength("n", font=f) * .95)))
    for part in textwrap.wrap(" ".join(str(text).split()), n):
        out.append(part)
    return out[:lines - 1] + [out[lines - 1][:-1] + "…"] if len(out) > lines else out


class Screen:
    """What the panels show; `apply` moves it on by one diary line."""

    def __init__(self, start):
        self.goal, self.goals = start.get("goal"), start.get("goals") or []
        self.big, self.light, self.jev = short(start["big"].split("|")[0]), short(start["light"].split("|")[0]), "jev"
        self.plan = None
        self.map, self.choice, self.said, self.dex, self.usd, self.count, self.thinking = [], None, "", None, 0.0, 0, None

    def apply(self, e):
        k = e["kind"]
        self.usd += e.get("usd") or 0
        if k == "big_goal":
            self.goal, self.big, self.thinking = e["goal"], short(e["model"]), "big_goal"
        elif k == "local_goals":
            self.goals, self.light, self.thinking = e["goals"], short(e["model"]), "local_goals"
        elif k == "battle_plan":
            self.plan, self.light, self.thinking = e["plan"], short(e["model"]), "local_goals"
        elif k == "choice":
            self.choice, self.jev, self.thinking, self.count = e, e["model"], e["about"], self.count + 1
            if e["state"].get("map"):
                self.map = e["state"]["map"]
        elif k == "battle_text":
            self.said = e["text"]
        elif k == "event":
            if e["event"] == "pokedex":
                self.dex = e
            elif e["event"] == "local goal done":
                self.goals = self.goals[1:] if self.goals and self.goals[0]["goal"] == e["text"] else self.goals
            elif e["event"] == "battle ended":
                self.plan = None
            elif e["event"].startswith("heard"):
                self.said = e["text"]
        else:
            return None
        return HOLD.get(self.thinking if k == "choice" else k)

    def draw(self):
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        x, w = 1088, W - 1088 - 32

        def box(y, h, title, right="", on=False):
            d.rounded_rectangle((x, y, x + w, y + h), 10, fill=PANEL, outline=ACC if on else PANEL, width=3)
            d.text((x + 18, y + 10), title, font=F["small"], fill=ACC)
            d.text((x + w - 18 - d.textlength(right, font=F["small"]), y + 10), right, font=F["small"], fill=DIM)

        box(28, 142, "BIG GOAL", self.big, self.thinking == "big_goal")
        for i, t in enumerate(wrap(d, self.goal["goal"] if self.goal else "…", F["bold"], w - 36, 3)):
            d.text((x + 18, 60 + 33 * i), t, font=F["bold"], fill=TXT)
        box(182, 172, "BATTLE PLAN" if self.plan else "SMALL GOALS", self.light, self.thinking == "local_goals")
        for i, t in enumerate(wrap(d, self.plan or "", F["text"], w - 36, 4)):
            d.text((x + 18, 212 + 34 * i), t, font=F["text"], fill=TXT)
        for i, g in enumerate(self.goals[:4] if not self.plan else []):
            t = wrap(d, g["goal"], F["text"], w - 60, 1)[0]
            y = 230 + 34 * i
            if i == 0:
                d.polygon([(x + 20, y - 9), (x + 20, y + 9), (x + 34, y)], fill=OK)
            else:
                d.ellipse((x + 23, y - 3, x + 29, y + 3), fill=DIM)
            d.text((x + 44, 212 + 34 * i), t, font=F["bold" if i == 0 else "text"], fill=TXT if i == 0 else DIM)
        choosing = self.thinking not in ("big_goal", "local_goals", None)
        battle = bool(self.choice) and self.choice["about"] == "move"
        box(366, 430, "WHAT JEV READS", "a battle" if battle else (self.choice or {"state": {}})["state"].get("map_name", ""))
        if battle:
            st = self.choice["state"]
            for i, (who, m) in enumerate((("RIVAL", st["rival"]), ("MINE", st["mine"]))):
                if m:
                    y = 420 + 170 * i
                    d.text((x + 24, y), f"{who}  {m['pokemon']}  level {m['level']}", font=F["big"], fill=TXT)
                    d.text((x + 24, y + 46), f"{' / '.join(m['types'])}   {m['status']}", font=F["text"], fill=DIM)
                    hp = int(m["hp"].rstrip("%"))
                    d.rounded_rectangle((x + 24, y + 90, x + 624, y + 108), 8, fill="#2a3144")
                    d.rounded_rectangle((x + 24, y + 90, x + 24 + 6 * max(hp, 3), y + 108), 8, fill=OK if hp > 50 else WARN if hp > 20 else "#ef6b73")
                    d.text((x + 644, y + 82), m["hp"], font=F["text"], fill=TXT)
        else:
            picked = self.choice["pick"] if self.choice and self.choice["about"] == "place" else None
            cw, ch = 18.2, 15.4
            for r, row in enumerate(self.map[:25]):
                for c, s in enumerate(row[:41]):
                    if s == " ":
                        continue
                    me, letter = s == "@", s.isalpha()
                    px, py = x + 22 + c * cw, 402 + r * ch
                    if s == picked:
                        d.rounded_rectangle((px - 4, py + 2, px + 14, py + 21), 4, fill=ACC)
                    d.text((px, py), s, font=F["mapb" if me or letter else "map"],
                           fill=BG if s == picked else OK if me else ACC if letter else "#4a5675" if s == "#" else "#5fae7a" if s == '"' else "#4d7fc4" if s == "~" else "#8d99b5")
        box(808, 244, "JEV CHOOSES", self.jev, choosing)
        if self.choice:
            c = self.choice
            top = sorted(c["options"], key=lambda k: (-(c["probabilities"].get(k) or 0), k != c["pick"]))[:5]
            for i, k in enumerate(top):
                y, p, mine = 842 + 40 * i, c["probabilities"].get(k) or 0, k == c["pick"]
                d.rounded_rectangle((x + 18, y, x + 18 + max(4, int((w - 36) * p)), y + 34), 6, fill="#1d5a4a" if mine else "#222a3b")
                d.text((x + 28, y + 1), wrap(d, c["options"][k].split(" [")[0], F["text"], w - 150, 1)[0], font=F["bold" if mine else "text"], fill=TXT if mine else DIM)
                d.text((x + w - 90, y + 1), f"{100 * p:.0f}%", font=F["text"], fill=TXT if mine else DIM)
        # under the game: the lower screen, what was said, the counters
        d.rounded_rectangle((308, 820, 1056, 960), 10, fill=PANEL)
        for i, t in enumerate(wrap(d, self.said, F["said"], 700, 3)):
            d.text((328, 832 + 40 * i), t, font=F["said"], fill=TXT)
        cells = [("Pokédex", f"{self.dex['seen']} seen, {self.dex['caught']} caught" if self.dex else "–"), ("Decisions", str(self.count)), ("List cost", f"${self.usd:.3f}")]
        for i, (a, b) in enumerate(cells):
            d.text((328 + (0, 360, 540)[i], 972), a, font=F["small"], fill=DIM)
            d.text((328 + (0, 360, 540)[i], 996), b, font=F["big"], fill=TXT)
        return im


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--first", type=int, default=0, help="start at this picture of the film")
    ap.add_argument("--pictures", type=int, default=10**9, help="only so many pictures of the film")
    ap.add_argument("--out")
    ap.add_argument("--threads", default="3")
    a = ap.parse_args()
    src = os.path.join("logs", "rec", a.name)
    out = a.out or os.path.join(src, "video.mp4")
    events = [json.loads(x) for x in open(os.path.join(src, "events.jsonl"), encoding="utf-8")]
    frames = [int(x) for x in open(os.path.join(src, "frames.txt"))]
    screen, left, last = Screen(events[0]), [e for e in events[1:] if e["frame"] is not None], 0
    read = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", os.path.join(src, "game.mkv"), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    write = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30", "-i", "-",
                              "-c:v", "libx264", "-threads", a.threads, "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    panel, game, made = screen.draw(), None, 0

    def show(times=1):
        nonlocal made
        im = panel.copy()
        if game:
            im.paste(game.crop((0, 0, 256, 192)).resize((1024, 768), Image.NEAREST), (32, 28))
            im.paste(game.crop((0, 192, 256, 384)), (32, 820))
        data = im.tobytes()
        for _ in range(times):
            write.stdin.write(data)
        made += times

    for i, frame in enumerate(frames):
        raw = read.stdout.read(256 * 384 * 3)
        if len(raw) < 256 * 384 * 3 or i >= a.first + a.pictures:
            break
        changed = False
        while last < len(left) and left[last]["frame"] <= frame:
            hold = screen.apply(left[last])
            last, changed = last + 1, True
            if hold and i >= a.first:
                panel = screen.draw()
                show(hold)
                screen.thinking = None
        if changed:
            panel = screen.draw()
        game = Image.frombytes("RGB", (256, 384), raw)
        if i >= a.first:
            show()
    read.kill()
    write.stdin.close()
    if write.wait():
        raise SystemExit("ffmpeg failed")
    print(f"{out}: {made / 30:.0f} s")


if __name__ == "__main__":
    main()
