"""Battle reader: both Pokémon, the message on screen and which touch menu is waiting."""
import struct

from bridge.story import TYPES, Story, move, species

OVERLAY = 16
MON, STRIDE = 0x2D40, 0xC0
MOVE_DATA = "poketool/waza/pl_waza_tbl.narc"
MENUS = {1: "command", 2: "command", 3: "command", 4: "command", 5: "command", 6: "command", 11: "moves", 12: "target",
         13: "yes_no", 14: "yes_no", 15: "yes_no", 16: "yes_no", 17: "yes_no"}
ASKS = {13: "yes or no", 14: "forget an old move to learn the new one", 15: "give up on learning the new move",
        16: "use the next Pokemon", 17: "change Pokemon"}
# centres of the touch buttons
FIGHT, RUN, YES, NO, BACK = (128, 84), (128, 172), (128, 68), (128, 140), (128, 172)
SLOTS = ((64, 52), (192, 52), (64, 116), (192, 116))
_BOOSTS = ("", "attack", "defense", "speed", "special attack", "special defense", "accuracy", "evasion")
_STATUS = ((0x7, "asleep"), (0x8, "poisoned"), (0x10, "burned"), (0x20, "frozen"), (0x40, "paralyzed"), (0x80, "badly poisoned"))

# attacking type -> {defending type: multiplier}, generation 4
CHART = {
    "Normal": {"Rock": .5, "Ghost": 0, "Steel": .5},
    "Fighting": {"Normal": 2, "Flying": .5, "Poison": .5, "Rock": 2, "Bug": .5, "Ghost": 0, "Steel": 2, "Psychic": .5, "Ice": 2, "Dark": 2},
    "Flying": {"Fighting": 2, "Rock": .5, "Bug": 2, "Steel": .5, "Grass": 2, "Electric": .5},
    "Poison": {"Poison": .5, "Ground": .5, "Rock": .5, "Ghost": .5, "Steel": 0, "Grass": 2},
    "Ground": {"Flying": 0, "Poison": 2, "Rock": 2, "Bug": .5, "Steel": 2, "Fire": 2, "Grass": .5, "Electric": 2},
    "Rock": {"Fighting": .5, "Flying": 2, "Ground": .5, "Bug": 2, "Steel": .5, "Fire": 2, "Ice": 2},
    "Bug": {"Fighting": .5, "Flying": .5, "Poison": .5, "Ghost": .5, "Steel": .5, "Fire": .5, "Grass": 2, "Psychic": 2, "Dark": 2},
    "Ghost": {"Normal": 0, "Ghost": 2, "Steel": .5, "Psychic": 2, "Dark": .5},
    "Steel": {"Rock": 2, "Steel": .5, "Fire": .5, "Water": .5, "Electric": .5, "Ice": 2},
    "Fire": {"Rock": .5, "Bug": 2, "Steel": 2, "Fire": .5, "Water": .5, "Grass": 2, "Ice": 2, "Dragon": .5},
    "Water": {"Ground": 2, "Rock": 2, "Fire": 2, "Water": .5, "Grass": .5, "Dragon": .5},
    "Grass": {"Flying": .5, "Poison": .5, "Ground": 2, "Rock": 2, "Bug": .5, "Steel": .5, "Fire": .5, "Water": 2, "Grass": .5, "Dragon": .5},
    "Electric": {"Flying": 2, "Ground": 0, "Water": 2, "Grass": .5, "Electric": .5, "Dragon": .5},
    "Psychic": {"Fighting": 2, "Poison": 2, "Steel": .5, "Psychic": .5, "Dark": 0},
    "Ice": {"Flying": 2, "Ground": 2, "Steel": .5, "Fire": .5, "Water": .5, "Grass": 2, "Ice": .5, "Dragon": 2},
    "Dragon": {"Steel": .5, "Dragon": 2},
    "Dark": {"Fighting": .5, "Ghost": 2, "Steel": .5, "Psychic": 2, "Dark": .5},
}


def effect(attack, defender):
    m = 1.0
    for t in set(defender):
        m *= CHART.get(attack, {}).get(t, 1)
    return m


def _type(i):
    return TYPES[i] if i < len(TYPES) else "?"


class Battle:
    """`ok` is False when no battle is on screen."""

    def __init__(self, read, rom=None):
        self.story = s = Story(read)
        self.read, self.rom = read, rom
        a = s.app()
        self.app = a
        self.ok = bool(a and a["overlay"] == OVERLAY and s._ok(a["data"]))
        if self.ok:
            self.bs = a["data"]
            self.ctx = s._u32(self.bs + 0x30)
            self.sub = s._u32(self.bs + 0x19C)
            self.ok = s._ok(self.ctx)

    def text(self):
        return self.story.string(self.story._u32(self.bs + 0x18))

    def menu(self):
        """(kind, config number) of the menu that waits for an answer, or (None, n)."""
        n = self.read(self.sub + 0x68B, 1)[0] if self.story._ok(self.sub) else 0
        state = self.read(self.ctx, 1)[0]
        kind = MENUS.get(n)
        if kind == "command" and state != 1 or kind == "moves" and state != 4:
            kind = None
        return kind, n

    def mon(self, i):
        b = self.read(self.ctx + MON + i * STRIDE, STRIDE)
        sp, = struct.unpack_from("<H", b, 0)
        if not sp:
            return None
        hp, mx = struct.unpack_from("<iI", b, 0x4C)
        status, = struct.unpack_from("<I", b, 0x6C)
        types = [_type(b[0x24]), _type(b[0x25])]
        return {"species": species(sp), "level": b[0x34], "hp": hp, "max_hp": mx, "types": sorted(set(types), key=types.index),
                "status": next((n for m, n in _STATUS if status & m), "ok"),
                "changed_stats": {n: v - 6 for n, v in zip(_BOOSTS, b[0x18:0x20]) if n and v != 6},
                "moves": [{"slot": k, "id": m, "name": move(m), "pp": b[0x2C + k], **self.move(m)}
                          for k, m in enumerate(struct.unpack_from("<4H", b, 0x0C)) if m]}

    def move(self, i):
        d = self.rom.member(MOVE_DATA, i) if self.rom else None
        if not d:
            return {}
        return {"kind": ("physical", "special", "status")[d[2]] if d[2] < 3 else "?", "power": d[3], "type": _type(d[4]), "accuracy": d[5]}

    def view(self):
        kind, n = self.menu()
        t = self.story._u32(self.bs + 0x2C)
        me, foe = self.mon(0), self.mon(1)
        if me and foe:
            for m in me["moves"]:
                if m.get("power"):
                    m["effect"] = effect(m["type"], foe["types"])
        if foe:
            foe = {k: v for k, v in foe.items() if k != "moves"}      # a player cannot see them
        return {"against": "trainer" if t & 1 else "wild Pokemon", "double": bool(t & 2), "text": self.text(), "menu": kind,
                "asks": ASKS.get(n) if kind == "yes_no" else None, "can_run": not t & 1 and n != 6, "me": me, "foe": foe}
