"""What the game is saying and asking, read from RAM: dialog text, menus, party, battle.

Layouts: github.com/pret/pokeplatinum (script_manager.h, field_script_context.h, menu.h,
overlay_manager.h, savedata.h, pokemon.h, battle_system.h, battle_mon.h).
"""
import json
import os
import struct

from bridge.world import NAMES, FS_PTRS

_DIR = os.path.dirname(os.path.abspath(__file__))
CHARS = {int(k): v for k, v in json.load(open(os.path.join(_DIR, "charmap_full.json"), encoding="utf-8")).items()}
SCRIPT_MAGIC = 0x3643F
PARTY_ENTRY = 2
PLAYER_ENTRY = 1
BAG_ENTRY = 3
FLAGS_ENTRY, FLAGS_AT, GAME_COMPLETED = 4, 576, 2404      # the flags of the story come after 288 variables of 2 bytes
POKEDEX_ENTRY = 7
LAST_POKEMON = 493
MON_SIZE = 236
BATTLE_MON_SIZE = 0xC0
SHUFFLE = ("ABCD ABDC ACBD ACDB ADBC ADCB BACD BADC BCAD BCDA BDAC BDCA CABD CADB CBAD CBDA CDAB CDBA "
           "DABC DACB DBAC DBCA DCAB DCBA").split()
TYPES = ("Normal Fighting Flying Poison Ground Rock Bug Ghost Steel ??? Fire Water Grass Electric Psychic Ice Dragon Dark").split()


def species(i):
    return NAMES["species"].get(str(i), f"species {i}")


def item(i):
    return NAMES["items"].get(str(i), f"item {i}")


# where each pocket starts in the bag, and its size: (items, 4 bytes each)
POCKETS = {"items": (0, 165), "key_items": (165, 50), "machines": (215, 100), "medicine": (327, 40), "berries": (367, 64), "balls": (431, 15), "battle_items": (446, 30)}


def pocket(raw):
    """[{"slot", "id", "name", "count"}] of one pocket."""
    pairs = struct.unpack(f"<{len(raw) // 2}H", raw)
    return [{"slot": i, "id": a, "name": item(a), "count": c} for i, (a, c) in enumerate(zip(pairs[::2], pairs[1::2])) if a and c]


def move(i):
    return NAMES["moves"].get(str(i), f"move {i}")


def text(codes):
    out = []
    i = 0
    while i < len(codes):
        c = codes[i]
        if c == 0xFFFF:
            break
        if c == 0xFFFE:                       # control sequence: id, count, args
            i += 3 + (codes[i + 2] if i + 2 < len(codes) else 0)
            continue
        out.append(CHARS.get(c, ""))
        i += 1
    return "".join(out)


def _crypt(data, seed):
    out = bytearray(data)
    for i in range(0, len(out) - 1, 2):
        seed = (seed * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        struct.pack_into("<H", out, i, struct.unpack_from("<H", out, i)[0] ^ (seed >> 16))
    return bytes(out)


def pokemon(raw):
    pid, flags, checksum = struct.unpack_from("<IHH", raw, 0)
    if pid == 0 and checksum == 0:
        return None
    # the game opens a Pokemon in its place to look at it: for a moment the marks say one thing and the bytes another, so the bytes decide
    boxes = [raw[8:136], _crypt(raw[8:136], checksum)][::1 if flags & 2 else -1]
    box = next((b for b in boxes if sum(struct.unpack("<64H", b)) & 0xFFFF == checksum), boxes[0] if flags & 2 else None)
    tails = [raw[136:236], _crypt(raw[136:236], pid)][::1 if flags & 1 else -1]
    tail = next((t for t in tails if 0 < t[4] <= 100 and struct.unpack_from("<H", t, 6)[0] <= struct.unpack_from("<H", t, 8)[0] < 1000), None)
    if box is None or tail is None:
        return None
    order = SHUFFLE[((pid >> 13) & 31) % 24]
    block = {c: box[32 * i:32 * i + 32] for i, c in enumerate(order)}
    moves = struct.unpack_from("<4H", block["B"], 0)
    pp = block["B"][8:12]
    status, level = struct.unpack_from("<IB", tail, 0)
    hp, max_hp = struct.unpack_from("<HH", tail, 6)
    return {"pid": f"{pid:08x}", "species": species(struct.unpack_from("<H", block["A"], 0)[0]), "level": level, "hp": hp, "max_hp": max_hp,
            "status": "ok" if not status else "status condition", "moves": [{"name": move(m), "pp": p} for m, p in zip(moves, pp) if m]}


class Story:
    torn = False                                  # a Pokemon was caught half written: read again

    def __init__(self, read):
        self.read = read
        self.fs = None
        for p in FS_PTRS:
            c = self._u32(p)
            m = self._u32(c + 0x38) if self._ok(c) else 0       # the battle code reuses the first address
            if self._ok(m) and self._u32(m + 0x128) == c:
                self.fs = c
                break

    def _u32(self, a):
        return struct.unpack("<I", self.read(a, 4))[0]

    @staticmethod
    def _ok(v):
        return 0x02000000 <= v < 0x02400000

    def string(self, p):
        if not self._ok(p):
            return None
        cap, size, magic = struct.unpack("<HHI", self.read(p, 8))
        if magic != 0xB6F8D2EC or size > cap or size > 1024:
            return None
        if not size:                              # reading 0 bytes would return one
            return ""
        return text(struct.unpack(f"<{size}H", self.read(p + 8, 2 * size)))

    # -- which screen ------------------------------------------------------
    def app(self):
        """Overlay number of the application running on top of the field, or None."""
        if not self.fs:
            return None
        child = self._u32(self._u32(self.fs) + 4)
        return {"overlay": self._u32(child + 0x0C), "state": self._u32(child + 0x14), "data": self._u32(child + 0x1C)} if self._ok(child) else None

    # -- scripts -----------------------------------------------------------
    def script(self):
        t = self._u32(self.fs + 0x10) if self.fs else 0
        for _ in range(8):
            if not self._ok(t):
                return None
            prev, _, _, env = struct.unpack("<4I", self.read(t, 16))
            if self._ok(env) and self._u32(env) == SCRIPT_MAGIC:
                b = self.read(env, 0x4C)
                w = struct.unpack("<19I", b)
                out = {"box": b[8] != 0, "script": struct.unpack_from("<H", b, 10)[0], "waits": [], "text": None, "options": None}
                for ctx in (w[14], w[15]):
                    if self._ok(ctx):
                        h = self.read(ctx, 8)
                        if h[1] == 2:
                            out["waits"].append(struct.unpack_from("<I", h, 4)[0] & ~1)
                if out["box"]:
                    out["text"] = self.string(w[17])
                out["yes_no_menu"] = self.menu(w[9])
                if self._ok(w[4]):
                    out["field_menu"] = self.menu(self._u32(w[4] + 0xB8))
                return out
            t = prev
        return None

    def menu(self, p, bg=None):
        """An open list of options. bg: whose background it is drawn on, the field's if not given."""
        if not self._ok(p):
            return None
        b = self.read(p, 0x18)
        choices, win = struct.unpack_from("<II", b, 0)
        n = b[0x0A]
        if not (self._ok(choices) and self._ok(win) and 0 < n <= 28 and self._u32(win) == (bg or self._u32(self.fs + 8))):
            return None
        opts = [self.string(self._u32(choices + 8 * i)) for i in range(n)]
        return {"options": opts, "cursor": b[0x15]} if all(o is not None for o in opts) else None

    # -- save data ---------------------------------------------------------
    def entry(self, i):
        sd = self._u32(self.fs + 0x0C)
        page, size, loc = struct.unpack("<iII", self.read(sd + 0x20024 + 16 * i, 12))
        return (sd + 0x14 + loc, size) if page == i and loc < 0x20000 else (None, 0)

    def party(self):
        if not self.fs:
            return []
        a, _ = self.entry(PARTY_ENTRY)
        return self.mons(a) if a else []

    def mons(self, a):
        cap, n = struct.unpack("<II", self.read(a, 8))
        if cap != 6 or n > 6:
            return []
        out = [m for m in (pokemon(self.read(a + 8 + MON_SIZE * i, MON_SIZE)) for i in range(n)) if m]
        self.torn = self.torn or len(out) < n
        return out

    def trainer(self):
        """{"badges", "money", "champion"} from the save data."""
        a, _ = self.entry(PLAYER_ENTRY) if self.fs else (None, 0)
        if a is None:
            return None
        money, _, _, badges = struct.unpack("<IBBB", self.read(a + 4 + 20, 7))
        return {"badges": badges.bit_count(), "money": money, "champion": self.flag(GAME_COMPLETED)}

    def flag(self, n):
        """One of the story's yes-or-no marks (generated/vars_flags.txt of the decompilation)."""
        a, _ = self.entry(FLAGS_ENTRY)
        return a is not None and bool(self.read(a + FLAGS_AT + n // 8, 1)[0] >> n % 8 & 1)

    def bag(self, at=None):
        """The pockets that matter, from the save data or from a copy at `at` (battles use one)."""
        a = at or (self.entry(BAG_ENTRY)[0] if self.fs else None)
        return {k: pocket(self.read(a + 4 * o, 4 * n)) for k, (o, n) in POCKETS.items()} if a and self._ok(a) else None

    def pokedex(self):
        """How many species were seen and caught and which are caught, or None before the save data is ready."""
        if not self.fs:
            return None
        a, _ = self.entry(POKEDEX_ENTRY)
        if a is None:
            return None
        d = struct.unpack("<33I", self.read(a, 132))
        if d[0] != 0xBEEFCAFE:
            return None

        def those(words):                    # bit n is Pokemon n + 1; the bits after the last one are filler
            bits = sum(x << 32 * i for i, x in enumerate(words))
            return [i + 1 for i in range(LAST_POKEMON) if bits >> i & 1]
        caught = those(d[1:17])
        return {"seen": len(those(d[17:33])), "caught": len(caught), "have": [species(i) for i in caught]}
