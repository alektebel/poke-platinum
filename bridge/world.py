"""The field as text: tiles, characters, doors and exits, and the shortest walk to each.

Tiles come from the ROM's land data through the map matrix the game has loaded, so the
map does not stop at the edge of the screen. Characters, warps and signs come from RAM.
Layouts: github.com/pret/pokeplatinum (field_system.h, land_data.c, map_object.c, events.h,
player_move.c for ledges and one-way tiles, field_control.c for how each kind of warp fires).
"""
import json
import os
import struct
from collections import deque

NAMES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "names.json")))
BEHAVIOR = {int(k): v for k, v in NAMES["behaviors"].items()}
DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}
COMPASS = {"up": "NORTH", "down": "SOUTH", "left": "WEST", "right": "EAST"}
WATER = {k for k in NAMES["surfable"] if "BRIDGE" not in BEHAVIOR[k]}
GRASS = {k for k, v in BEHAVIOR.items() if "GRASS" in v}
LEDGE = {d: {k for k, v in BEHAVIOR.items() if v.startswith("JUMP_" + c)} for d, c in COMPASS.items()}
BLOCKS = {d: {k for k, v in BEHAVIOR.items() if v == f"BLOCK_{c}WARD" or (v.startswith("BLOCK_") and "_AND_" in v and c in v)}
          for d, c in COMPASS.items()}
STEP_ON = {k for k, v in BEHAVIOR.items() if v in ("WARP_ENTRANCE_NORTH", "WARP_NORTH", "WARP_PANEL", "ESCALATOR", "ESCALATOR_FLIP_FACE")}
PUSH = {k: d for k, v in BEHAVIOR.items() for d, c in COMPASS.items()
        if v in (f"WARP_ENTRANCE_{c}", f"WARP_{c}", f"WARP_STAIRS_{c}") and k not in STEP_ON}
DOOR = next(k for k, v in BEHAVIOR.items() if v == "DOOR")
FACING = ("up", "down", "left", "right")
FS_PTRS = (0x021BF680, 0x021C07DC)
LEDGE_CHAR = {"up": "^", "down": "v", "left": "<", "right": ">"}
LEGEND = {"@": "you", "#": "blocked: wall, tree, furniture or building", ".": "walkable ground", '"': "tall grass: walkable, wild Pokemon appear",
          "~": "water: blocked", "v<>^": "ledge: can only be jumped in the direction it points", " ": "outside the map"}
LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuwxyz0123456789"


def map_name(i):
    return NAMES["maps"].get(str(i), f"map {i}")


class NotInField(Exception):
    pass


class World:
    """One consistent reading of the field. `read(addr, n) -> bytes`."""

    def __init__(self, read, rom):
        self.read, self.rom = read, rom
        self._load()

    # -- memory ----------------------------------------------------------
    def _u32(self, a):
        return struct.unpack("<I", self.read(a, 4))[0]

    def _ptr(self, a):
        v = self._u32(a)
        if not 0x02000000 <= v < 0x02400000:
            raise NotInField(f"no pointer at {a:#x}")
        return v

    def _load(self):
        fs = None
        for p in FS_PTRS:
            try:
                cand = self._ptr(p)
                if self._u32(self._ptr(cand + 0x38) + 0x128) == cand:   # the object manager points back
                    fs = cand
                    break
            except NotInField:
                continue
        if fs is None:
            raise NotInField("no field system")
        self.fs = fs
        self.map_id = self._u32(self._ptr(fs + 0x1C))
        if not 0 < self.map_id < 600:
            raise NotInField(f"map id {self.map_id}")
        self.running = self._u32(fs + 0x68)
        self.scripted = self._u32(fs + 0x10) != 0       # a field task: script, dialog or map change
        # map matrix: which terrain block and which map each 32x32 square belongs to
        mm = self.read(self._ptr(fs + 0x2C), 6 + 900 * 2 + 900 + 900 * 2)
        self.mw, self.mh = mm[0], mm[1]
        self.headers = struct.unpack_from("<900H", mm, 6)
        self.lands = struct.unpack_from("<900H", mm, 6 + 1800 + 900)
        if not (0 < self.mw <= 30 and 0 < self.mh <= 30):
            raise NotInField("no map matrix")
        # characters
        man = self._ptr(fs + 0x38)
        n = min(self._u32(man + 4), 64)
        arr = self.read(self._ptr(man + 0x124), n * 0x128)
        me = self._ptr(self._ptr(fs + 0x3C) + 0x30)
        base = self._u32(man + 0x124)
        self.objects = []
        self.player = None
        for i in range(n):
            o = i * 0x128
            st, _, lid, _, gfx, _, ttype, _, script = struct.unpack_from("<9I", arr, o)
            if not st & 1:
                continue
            face, x, z = (struct.unpack_from("<i", arr, o + k)[0] for k in (0x28, 0x64, 0x6C))
            if base + o == me:
                self.player = (x, z)
                self.facing = FACING[face] if 0 <= face < 4 else None
            elif not st & (1 << 9):
                self.objects.append({"id": lid, "x": x, "z": z, "what": NAMES["objects"].get(str(gfx), f"object {gfx}"),
                                     "script": script, "trainer": ttype != 0, "facing": FACING[face] if 0 <= face < 4 else None})
        if self.player is None:
            raise NotInField("no player object")
        # events of this map
        hd = self._ptr(fs + 0x14)
        nb, _, nw, _, pb, _, pw, _ = struct.unpack("<8I", self.read(hd, 32))
        self.warps = [dict(zip(("x", "z", "to", "to_warp"), struct.unpack("<4H", self.read(pw + 12 * i, 8)))) for i in range(min(nw, 64))]
        self.signs = []
        for i in range(min(nb, 64)):
            script, typ, x, z, _, face = struct.unpack("<HHiiiH", self.read(pb + 20 * i, 18))
            self.signs.append({"x": x, "z": z, "type": typ, "script": script})
        self._solid = {(o["x"], o["z"]) for o in self.objects if o["what"] != "Invisible"}

    # -- tiles -----------------------------------------------------------
    def attr(self, x, z):
        if x < 0 or z < 0 or x >= self.mw * 32 or z >= self.mh * 32:
            return None
        t = self.rom.terrain(self.lands[z // 32 * self.mw + x // 32])
        return None if t is None else t[(z % 32) * 32 + x % 32]

    def header(self, x, z):
        """Map id a tile belongs to (indoor matrices hold only one map)."""
        h = self.headers[z // 32 * self.mw + x // 32]
        return h if self.outdoors else self.map_id

    @property
    def outdoors(self):
        return self.map_id in self.headers[:self.mw * self.mh] and self.mw * self.mh > 4

    def walkable(self, x, z):
        a = self.attr(x, z)
        return a is not None and not a >> 15 and (a & 0xFF) not in WATER and (x, z) not in self._solid

    def step(self, x, z, d):
        """Tile reached by walking one step from (x, z), or None."""
        dx, dz = DIRS[d]
        n = (x + dx, z + dz)
        here, there = self.attr(x, z), self.attr(*n)
        if here is None or there is None:
            return None
        if (there & 0xFF) in LEDGE[d]:
            land = (x + 2 * dx, z + 2 * dz)
            return land if self.walkable(*land) else None
        if (here & 0xFF) in BLOCKS[d] or (there & 0xFF) in BLOCKS[OPPOSITE[d]]:
            return None
        return n if self.walkable(*n) else None

    def reach(self, avoid=(), limit=40000):
        """BFS over the current map: {tile: (steps, previous tile, direction)}."""
        seen = {self.player: (0, None, None)}
        q = deque([self.player])
        avoid = set(avoid) | {(w["x"], w["z"]) for w in self.warps if self._behavior(w) in STEP_ON}
        while q and len(seen) < limit:
            c = q.popleft()
            if c != self.player and self.header(*c) != self.map_id:
                continue                      # another map: an exit, not a corridor
            for d in DIRS:
                n = self.step(*c, d)
                if n and n not in seen and (*c, d) not in avoid:
                    seen[n] = (seen[c][0] + 1, c, d)
                    if n not in avoid:
                        q.append(n)
        return seen

    @staticmethod
    def route(seen, tile):
        out = []
        while tile and seen[tile][1] is not None:
            _, prev, d = seen[tile]
            out.append((prev, d))
            tile = prev
        return out[::-1]

    def _behavior(self, w):
        a = self.attr(w["x"], w["z"])
        return None if a is None else a & 0xFF

    # -- places ----------------------------------------------------------
    def places(self, seen=None):
        """Everything worth walking to: how far, where to stand and what to do on arrival."""
        seen = seen or self.reach()
        out = []

        def add(kind, what, x, z, stand, then, **kw):
            best = min((s for s in stand if s[0] in seen), key=lambda s: seen[s[0]][0], default=None)
            out.append({"kind": kind, "what": what, "x": x, "z": z, "steps": seen[best[0]][0] if best else None,
                        "stand": best[0] if best else None, "press": best[1] if best else None, "then": then, **kw})

        def around(x, z):
            """Stand next to (x, z) and face it; a counter in between is fine."""
            s = [((x - dx, z - dz), d) for d, (dx, dz) in DIRS.items()]
            for d, (dx, dz) in DIRS.items():
                a = self.attr(x - dx, z - dz)
                if a is not None and (a & 0xFF) == 0x80:      # TABLE: talk across it
                    s.append(((x - 2 * dx, z - 2 * dz), d))
            return s

        groups = {}
        for w in self.warps:
            groups.setdefault((w["to"], w["to_warp"], self._behavior(w)), []).append(w)
        for (to, _, b), ws in groups.items():
            stand = []
            for w in ws:
                p = (w["x"], w["z"])
                if b in PUSH:
                    stand.append((p, PUSH[b]))
                elif b in STEP_ON:
                    stand.append((p, None))
                else:
                    stand += [((p[0] - dx, p[1] - dz), d) for d, (dx, dz) in DIRS.items()]
            kind = "stairs" if b in PUSH and "STAIRS" in BEHAVIOR[b] else "door"
            dest = "the previous map" if to == 4095 else map_name(to)
            add(kind, f"{kind} to {dest}", ws[0]["x"], ws[0]["z"], stand, "enter", to=to)
        if self.outdoors:
            edges = {}
            for t, (n, *_ ) in seen.items():
                h = self.header(*t)
                if h != self.map_id and (h not in edges or n < edges[h][1]):
                    edges[h] = (t, n)
            for h, (t, n) in edges.items():
                dx, dz = t[0] - self.player[0], t[1] - self.player[1]
                side = seen[t][2]
                add("exit", f"{COMPASS[side].lower()} exit to {map_name(h)}", *t, [(t, None)], "enter", to=h)
        for o in self.objects:
            if o["what"] == "Invisible":
                continue
            kind = "item" if o["what"] == "Pokeball" else "sign" if "Sign" in o["what"] else "person"
            if kind == "sign":                # signposts are read from the south only
                add(kind, o["what"], o["x"], o["z"], [((o["x"], o["z"] + 1), "up")], "talk", id=o["id"], script=o["script"])
                continue
            add(kind, ("item ball" if kind == "item" else o["what"]) + (" (trainer)" if o["trainer"] else ""), o["x"], o["z"],
                around(o["x"], o["z"]), "talk", id=o["id"], script=o["script"])
        for s in self.signs:
            if s["type"] == 2:
                continue                      # hidden item
            a = self.attr(s["x"], s["z"])
            b = BEHAVIOR.get((a or 0) & 0xFF, "")
            what = {"PC": "PC", "TV": "TV", "TOWN_MAP": "wall map"}.get(b) or ("bookshelf" if "BOOKSHELF" in b else "sign or object to look at")
            add("sign", what, s["x"], s["z"], around(s["x"], s["z"]), "talk", script=s["script"])
        grass = min((t for t in seen if (self.attr(*t) & 0xFF) in GRASS and self.header(*t) == self.map_id), key=lambda t: seen[t][0], default=None)
        if grass:
            add("grass", "nearest tall grass", *grass, [(grass, None)], "stand")
        out.sort(key=lambda p: (p["steps"] is None, p["steps"] or 0))
        for i, p in enumerate(out):
            p["label"] = LABELS[i] if i < len(LABELS) else "?"
        return out

    # -- text ------------------------------------------------------------
    def char(self, x, z):
        a = self.attr(x, z)
        if a is None:
            return " "
        b = a & 0xFF
        for d in DIRS:
            if b in LEDGE[d]:
                return LEDGE_CHAR[d]
        if b in WATER:
            return "~"
        if a >> 15:
            return "#"
        return '"' if b in GRASS else "."

    def ascii(self, places=None, seen=None, width=41, height=25):
        """Rows of text centred on the player, with each place's label on its tile.
        Indoors, only the room is drawn: what can be reached and its walls."""
        seen = seen or self.reach()
        places = self.places(seen) if places is None else places
        near = None if self.outdoors else {(x + i, z + j) for x, z in seen for i in (-1, 0, 1) for j in (-1, 0, 1)}
        marks = {(p["x"], p["z"]): p["label"] for p in reversed(places)}
        marks[self.player] = "@"
        px, pz = self.player
        x0, z0 = px - width // 2, pz - height // 2
        rows = ["".join(marks.get((x, z)) or (self.char(x, z) if near is None or (x, z) in near else " ") for x in range(x0, x0 + width)) for z in range(z0, z0 + height)]
        blank = {" ", "#"} if not self.outdoors else {" "}
        while len(rows) > 1 and set(rows[0]) <= blank and set(rows[1]) <= blank:
            rows.pop(0)
        while len(rows) > 1 and set(rows[-1]) <= blank and set(rows[-2]) <= blank:
            rows.pop()
        left = min((next((i for i, c in enumerate(r) if c not in blank), width) for r in rows), default=0)
        right = max((max((i for i, c in enumerate(r) if c not in blank), default=0) for r in rows), default=width)
        return [r[max(0, left - 1):right + 2] for r in rows]

    def view(self):
        seen = self.reach()
        places = self.places(seen)
        return {"map": {"id": self.map_id, "name": map_name(self.map_id), "outdoors": self.outdoors}, "player": list(self.player),
                "facing": self.facing, "busy": self.scripted, "rows": self.ascii(places, seen), "legend": LEGEND, "places": places}
