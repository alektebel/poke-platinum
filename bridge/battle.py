"""Battle reader: both Pokémon, the message on screen and which touch menu is waiting."""
import struct

from bridge.story import TYPES, Story, move, species

OVERLAY = 16
MON, STRIDE = 0x2D40, 0xC0
BAG_STATE = 0x114A
PARTY_BG, PARTY_STATE = 0x1E4, 0x2078
HP_PAGE, BALLS_PAGE = 0x2C, 0x2E                    # in the bag's context: the page each pocket is on
BAG_ITEMS = 0x3C                                    # in the bag: 36 (item, count) per pocket; the HP pocket is the first
HEALS = {17: 20, 26: 50, 25: 200, 24: 999, 23: 999, 30: 50, 31: 60, 32: 80, 33: 100, 43: 20, 155: 10}      # item -> HP it gives back
MOVE_DATA = "poketool/waza/pl_waza_tbl.narc"
SPECIES_DATA = "poketool/personal/pl_personal.narc"
MENUS = {1: "command", 2: "command", 3: "command", 4: "command", 5: "command", 6: "command", 11: "moves", 12: "target",
         13: "yes_no", 14: "yes_no", 15: "yes_no", 16: "yes_no", 17: "yes_no"}
ASKS = {13: "yes or no", 14: "forget an old move to learn the new one", 15: "give up on learning the new move",
        16: "use the next Pokemon", 17: "change Pokemon"}
# centres of the touch buttons
FIGHT, RUN, YES, NO, BACK = (128, 84), (128, 172), (128, 68), (128, 140), (128, 172)
SLOTS = ((64, 52), (192, 52), (64, 116), (192, 116))
POKEMON = (216, 172)
BAG, HP_POCKET, BALLS_POCKET, USE, CLOSE = (40, 172), (64, 44), (192, 44), (104, 172), (236, 172)
ITEMS = ((64, 32), (192, 32), (64, 80), (192, 80), (64, 128), (192, 128))
NEXT_PAGE = (60, 172)
FOES = {1: (192, 44), 3: (64, 44)}                 # who to hit, in a double battle
PARTY = ((64, 24), (192, 32), (64, 72), (192, 80), (64, 120), (192, 128))
SHIFT = (128, 76)
OLD_MOVES = ((64, 72), (192, 72), (64, 120), (192, 120))      # on the screen that asks which move to forget
BAG_STATES = {1: "bag", 2: "pocket", 3: "use"}
PARTY_STATES = {1: "party", 2: "shift", 19: "learn", 20: "forget"}
BALL_BONUS = {1: 255, 2: 2, 3: 1.5, 4: 1}          # Master, Ultra, Great, Poke Ball; the others count as a Poke Ball at least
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


def catch_chance(rate, hp, max_hp, status="ok", ball=1):
    """Probability that one ball works, by the formula of generation 4."""
    if ball >= 255:
        return 1.0
    a = int((3 * max_hp - 2 * hp) * int(rate * ball) / (3 * max_hp))
    a = int(a * (2 if status in ("asleep", "frozen") else 1 if status == "ok" else 1.5))
    if a >= 255:
        return 1.0
    b = 1048560 // int(int((16711680 // max(a, 1)) ** .5) ** .5)
    return (b / 65536) ** 4


def damage(level, power, attack, defense, bonus):
    """Smallest and largest damage of a normal hit; critical hits, about 1 in 16, do twice as much."""
    top = ((2 * level // 5 + 2) * power * attack // max(defense, 1) // 50 + 2) * bonus
    return max(1, int(top * .85)), max(1, int(top))


def _stage(v, k):
    return v * (2 + max(k, 0)) / (2 - min(k, 0))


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

    # -- the bag and the party inside a battle: tasks of the game that share the battle's screen --------------
    def submenu(self):
        """{"screen": bag|pocket|use|party|shift, "at": address} of the menu that waits, or None."""
        s = self.story
        bg, palette = s._u32(self.bs + 4), s._u32(self.bs + 0x28)
        first = s._u32(self.bs + 0x1C)
        if not (s._ok(bg) and s._ok(palette) and s._ok(first)):
            return None
        head = s._u32(first) + 4                    # the task list is a ring that starts at this entry
        t = s._u32(head + 8) if s._ok(head) else 0
        for _ in range(200):
            if t == head or not s._ok(t):
                return None
            _, _, after, _, p = struct.unpack("<5I", self.read(t, 20))
            if s._ok(p) and s._ok(p + 0x1200):
                ctx, a, b = struct.unpack("<3I", self.read(p, 12))
                if s._ok(ctx) and (a, b) == (bg, palette) and s._u32(ctx) == self.bs:
                    return {"screen": BAG_STATES.get(self.read(p + BAG_STATE, 1)[0], "busy"), "at": p}
                if s._ok(ctx) and s._ok(ctx + 0x40) and s._u32(ctx + 8) == self.bs and struct.unpack("<2I", self.read(p + PARTY_BG, 8)) == (bg, palette):
                    return {"screen": PARTY_STATES.get(self.read(p + PARTY_STATE, 1)[0], "busy"), "at": p}
            t = after
        return None

    def buttons(self, sub):
        """The party in the order of the buttons of the party menu."""
        return self.story.mons(self.story._u32(self.story._u32(sub["at"])))

    def bag(self):
        return self.story.bag(self.story._u32(self.bs + 0x58))

    def text(self):
        return self.story.string(self.story._u32(self.bs + 0x18))

    def demo(self):
        """True while someone shows how to catch: the game plays that battle by itself."""
        return bool(self.story._u32(self.bs + 0x2C) & 1 << 10)

    def menu(self):
        """(kind, config number) of the menu that waits for an answer, or (None, n)."""
        n = self.read(self.sub + 0x68B, 1)[0] if self.story._ok(self.sub) else 0
        state = self.read(self.ctx, 1)[0]
        kind = None if self.demo() else MENUS.get(n)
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
        return {"species": species(sp), "id": sp, "pid": f"{struct.unpack_from('<I', b, 0x68)[0]:08x}", "level": b[0x34], "hp": hp, "max_hp": mx, "types": sorted(set(types), key=types.index),
                "status": next((n for m, n in _STATUS if status & m), "ok"),
                "stats": dict(zip(_BOOSTS[1:6], struct.unpack_from("<5H", b, 2))),
                "changed_stats": {n: v - 6 for n, v in zip(_BOOSTS, b[0x18:0x20]) if n and v != 6},
                "moves": [{"slot": k, "id": m, "name": move(m), "pp": b[0x2C + k], **self.move(m)}
                          for k, m in enumerate(struct.unpack_from("<4H", b, 0x0C)) if m]}

    def move(self, i):
        d = self.rom.member(MOVE_DATA, i) if self.rom else None
        if not d:
            return {}
        return {"kind": ("physical", "special", "status")[d[2]] if d[2] < 3 else "?", "power": d[3], "type": _type(d[4]), "accuracy": d[5]}

    def hit(self, me, foe, m):
        """Smallest and largest share of the rival's full HP that a move takes, in percent."""
        a, d = ("attack", "defense") if m["kind"] == "physical" else ("special attack", "special defense")
        lo, hi = damage(me["level"], m["power"], int(_stage(me["stats"][a], me["changed_stats"].get(a, 0))),
                        int(_stage(foe["stats"][d], foe["changed_stats"].get(d, 0))), m["effect"] * (1.5 if m["type"] in me["types"] else 1))
        return [round(100 * x / foe["max_hp"]) for x in (lo, hi)] if m["effect"] else [0, 0]

    def catch(self, foe, moves=()):
        """The balls in the bag with their chance now. Each move gets the chance of the first ball after it."""
        d = self.rom.member(SPECIES_DATA, foe["id"]) if self.rom else None
        balls = (self.bag() or {}).get("balls") or []

        def chance(b, hp):
            return round(catch_chance(d[8], hp, foe["max_hp"], foe["status"], BALL_BONUS.get(b["id"], 1)), 2) if d and hp > 0 else None
        for m in moves if balls else []:
            if m.get("takes"):
                m["then_catch"] = chance(balls[0], foe["hp"] - round(foe["max_hp"] * sum(m["takes"]) / 200))
        return [{"slot": i, "name": b["name"], "count": b["count"], "chance": chance(b, foe["hp"])} for i, b in enumerate(balls)]

    def heals(self):
        """What the bag has to give HP back: [{"id", "name", "count", "restores"}]."""
        bag = self.bag() or {}
        return [{"id": i["id"], "name": i["name"], "count": i["count"], "restores": HEALS[i["id"]]} for p in ("medicine", "berries") for i in bag.get(p) or [] if i["id"] in HEALS]

    def heal_slot(self, sub, item):
        """(place in the HP pocket of the open bag or None, page it is on)."""
        ids = struct.unpack("<72H", self.read(sub["at"] + BAG_ITEMS, 144))[::2]
        return ids.index(item) if item in ids else None, self.read(self.story._u32(sub["at"]) + HP_PAGE, 1)[0]

    def rival(self):
        """Number of the rival to hit: in a double battle the second one once the first has fainted."""
        first = self.mon(1)
        return 3 if self.story._u32(self.bs + 0x2C) & 2 and not (first and first["hp"]) and self.mon(3) else 1

    def view(self):
        kind, n = self.menu()
        sub = self.submenu() if kind in (None, "yes_no") else None
        if sub:                                      # the number of the last question stays while the bag covers it
            kind = None
        t = self.story._u32(self.bs + 0x2C)
        me, foe = self.mon(0), self.mon(self.rival())
        if me and foe:
            for m in me["moves"]:
                if m.get("power"):
                    m["effect"] = effect(m["type"], foe["types"])
                    m["takes"] = self.hit(me, foe, m)
        wild = not t & 1
        balls = self.catch(foe, me["moves"] if me else ()) if foe and wild and not t & 2 else []
        if foe:
            foe = {k: v for k, v in foe.items() if k not in ("moves", "stats")}      # a player cannot see them
        if sub and sub["screen"] == "party":
            kind = "party"
        team = self.story.mons(self.story._u32(self.bs + 0x68))
        return {"against": "trainer" if t & 1 else "wild Pokemon", "double": bool(t & 2), "demo": self.demo(), "text": self.text(), "menu": kind,
                "asks": ASKS.get(n) if kind == "yes_no" else None, "can_run": wild and n != 6, "balls": balls, "heals": self.heals(), "team": team, "me": me, "foe": foe}
