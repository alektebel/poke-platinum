"""System 1 controllers that read the game's memory: walk a computed route, act on arrival, run dialogs.

Each one ends by itself and leaves `result` = {"ok": bool, "end": why, ...}; the bridge keeps the
last one for GET /view, so a planner can tell what really happened.
"""
from bridge.battle import BACK, BAG, BALLS_PAGE, BALLS_POCKET, HP_POCKET, CLOSE, FIGHT, FOES, ITEMS, NEXT_PAGE, NO, OLD_MOVES, OVERLAY, PARTY, POKEMON, RUN, SHIFT, SLOTS, USE, YES, Battle
from bridge.controllers import Controller
from bridge import shop as shop_states
from bridge.shop import Shop
from bridge.story import Story
from bridge.world import DIRS, FACING, GRASS, OPPOSITE, NotInField, World

PRINTING = {0x2040014}      # script waits seen while text is being typed


class Reported(Controller):
    result = None

    def end(self, app, ok, why, **kw):
        app.release_all()
        self.result = {"action": self.name, "ok": ok, "end": why, "frames": self.ticks, **kw}
        app.last_result = self.result
        return True


class GoTo(Reported):
    """Walk to a place (as listed by World.places) by the shortest route, then enter it or talk to it."""
    name = "go_to"

    def __init__(self, body):
        super().__init__(body)
        self.target = (int(body["x"]), int(body["z"]))
        self.max_frames = min(int(body.get("max_frames", 9000)), 36000)
        self.route = None
        self.phase = "plan"
        self.held = None
        self.still = 0
        self.replans = 0
        self.at = None
        self.start_map = None
        self.what = None
        self.acting = 0

    def _hold(self, app, key):
        if key != self.held:
            app.release_all()
            if key:
                app.hold([key.upper()])
            self.held = key

    def _plan(self, app):
        w = World(app.sensor._read, app.rom)
        seen = w.reach()
        places = w.places(seen)
        p = next((p for p in places if (p["x"], p["z"]) == self.target), None)
        if p is None:                          # a bare tile
            if self.target not in seen:
                return None
            p = {"what": "tile", "stand": self.target, "press": None, "then": "stand"}
        if p["stand"] is None:
            return None
        self.what, self.stand, self.press, self.then = p["what"], tuple(p["stand"]), p["press"], p["then"]
        self.start_map = w.map_id if self.start_map is None else self.start_map
        self.route = dict(w.route(seen, self.stand))
        return p

    def step(self, app):
        self.ticks += 1
        if self.ticks > self.max_frames:
            return self.end(app, False, "timeout", what=self.what)
        if app.frame % 2:
            return False
        s = Story(app.sensor._read)
        if s.app():
            return self.end(app, True, "app_opened", what=self.what)
        try:
            st = app.sensor.field_state()
            if st is None:
                return False
            map_id, x, z, facing = st
            if self.start_map is not None and map_id != self.start_map:
                self._hold(app, None)
                if s.fs and s._u32(s.fs + 0x10):       # still fading in
                    return False
                return self.end(app, True, "map_changed", what=self.what, map=map_id)
            if s.script():
                return self.end(app, True, "script_started", what=self.what)
            if self.route is None and self._plan(app) is None:
                return self.end(app, False, "unreachable", what=self.what)
        except NotInField:
            return False
        pos = (x, z)
        if pos == self.at:
            self.still += 1
        else:
            self.at, self.still = pos, 0
        if pos == self.stand:
            return self._arrive(app, FACING[facing] if 0 <= facing < 4 else None)
        d = self.route.get(pos)
        if d is None or self.still > 45:               # off the route, or someone is in the way
            self.replans += 1
            self.route, self.still = None, 0
            self._hold(app, None)
            if self.replans > 12:
                return self.end(app, False, "blocked", what=self.what, at=list(pos))
            return False
        self.phase = "walk"
        self._hold(app, d)
        return False

    def _arrive(self, app, facing):
        self.phase = "arrived"
        self.acting += 1
        if self.then == "stand" or (self.then == "enter" and self.press is None and self.acting > 90):
            return self.end(app, self.then == "stand", "arrived", what=self.what)
        if self.then == "enter":
            # a key already held from the walk does not count: press it afresh
            self._hold(app, self.press if self.acting % 30 >= 6 else None)
            if self.acting > 150:
                return self.end(app, False, "door_did_not_open", what=self.what)
            return False
        # talk: face it, then press A
        if self.acting < 4:
            self._hold(app, None)
        elif self.acting < 12 and facing != self.press:
            self._hold(app, self.press)
        elif self.acting % 24 < 4:
            self._hold(app, "a")
        else:
            self._hold(app, None)
        if self.acting > 110:
            return self.end(app, False, "no_answer", what=self.what)
        return False


class Hunt(GoTo):
    """Go to the nearest tall grass and pace there until something happens, usually a wild Pokemon."""
    name = "hunt"

    def __init__(self, body):
        super().__init__({**body, "x": 0, "z": 0})
        self.tiles, self.limit = -1, int(body.get("tiles", 250))

    def _plan(self, app):
        w = World(app.sensor._read, app.rom)
        seen = w.reach()
        pair = pacing(w, seen)
        if not pair:
            return None
        a, d, b = pair
        self.what, self.stand = "tall grass", None
        self.start_map = w.map_id if self.start_map is None else self.start_map
        self.route = {**dict(w.route(seen, a)), a: d, b: OPPOSITE[d]}
        return pair

    def step(self, app):
        before = self.at
        if super().step(app):
            return True
        self.tiles += self.at != before
        return self.end(app, False, "nothing_appeared", what=self.what) if self.tiles > self.limit else False


def pacing(w, seen):
    """(tile, direction, next tile) to walk to and fro in the nearest grass, or None. A single tile of grass will do."""
    grass = sorted((t for t in seen if (w.attr(*t) & 0xFF) in GRASS and w.header(*t) == w.map_id), key=lambda t: seen[t][0])
    for both in (True, False):
        for t in grass:
            for d, (dx, dz) in DIRS.items():
                n = (t[0] + dx, t[1] + dz)
                if n in seen and w.header(*n) == w.map_id and (not both or n in grass) and w.step(*t, d) == n and w.step(*n, OPPOSITE[d]) == t:
                    return t, d, n
    return None


class Talk(Reported):
    """Advance dialog and scripted scenes with B until control returns or the game asks something."""
    name = "talk"

    def __init__(self, body):
        super().__init__(body)
        self.max_frames = min(int(body.get("max_frames", 12000)), 36000)
        self.lines = []
        self.calm = 0
        self.held = False

    def step(self, app):
        self.ticks += 1
        if self.ticks > self.max_frames:
            return self.end(app, False, "timeout", said=self.lines)
        if app.frame % 2:
            return False
        s = Story(app.sensor._read)
        a = s.app()
        if a:
            return self.end(app, True, "app_opened", said=self.lines, overlay=a["overlay"])
        shop = Shop(s)
        if shop.at is not None and shop.state == shop_states.CONTEXT:
            app.release_all()
            return self.end(app, True, "shop", said=self.lines)
        sc = s.script()
        if sc is None:
            busy = bool(s.fs and s._u32(s.fs + 0x10))
            self.calm = 0 if busy else self.calm + 1
            app.release_all()
            return self.end(app, True, "free", said=self.lines) if self.calm > 20 else False
        self.calm = 0
        t = sc["text"]
        if t and (not self.lines or self.lines[-1] != t):
            self.lines.append(t)
        menu = sc.get("yes_no_menu") or sc.get("field_menu")
        if menu and not set(sc["waits"]) & PRINTING and sc["waits"]:
            return self.end(app, True, "question", said=self.lines, menu=menu, waits=sc["waits"])
        if self.ticks % 16 < 6:
            app.hold(["B"])
        else:
            app.release_all()
        return False


class Choose(Reported):
    """Move a menu's cursor to an option and confirm it."""
    name = "choose"

    def __init__(self, body):
        super().__init__(body)
        self.index = int(body["index"])
        self.cool = 0
        self.done = 0

    def step(self, app):
        self.ticks += 1
        if self.cool:
            self.cool -= 1
            if self.cool == 10:
                app.release_all()
            return False
        if self.done:
            return self.end(app, True, "chosen", index=self.index)
        sc = Story(app.sensor._read).script() or {}
        menu = sc.get("yes_no_menu") or sc.get("field_menu")
        if not menu or self.ticks > 900:
            return self.end(app, False, "no_menu")
        cur = menu["cursor"]
        if cur == self.index:
            app.hold(["A"])
            self.done = 1
        else:
            app.hold(["DOWN" if cur < self.index else "UP"])
        self.cool = 16
        return False


STARTERS = ("Turtwig", "Chimchar", "Piplup")        # left, centre, right in the briefcase


class ChooseStarter(Reported):
    """The briefcase: move the hand to a ball, open it and say yes."""
    name = "choose_starter"
    OVERLAY = 78

    def __init__(self, body):
        super().__init__(body)
        self.index = int(body["index"])
        self.cool = 0

    def step(self, app):
        self.ticks += 1
        if self.cool:
            self.cool -= 1
            if self.cool == 14:
                app.release_all()
            return False
        s = Story(app.sensor._read)
        a = s.app()
        if not a or a["overlay"] != self.OVERLAY:
            return self.end(app, True, "chosen", index=self.index, starter=STARTERS[self.index])
        if self.ticks > 6000:
            return self.end(app, False, "timeout")
        step, sub, _, _ = (s._u32(a["data"] + 4 * i) for i in range(4))
        cursor = s._u32(a["data"] + 0x54)
        key = "A"
        if step == 3 and sub == 8 and cursor != self.index:
            key = "RIGHT" if cursor < self.index else "LEFT"
        app.hold([key])
        self.cool = 20
        return False


class BattleAct(Reported):
    """One decision in battle: move <slot>, ball <slot>, send <pid> (the next one), switch <pid> (instead of attacking), heal <item> <pid>, forget <slot> (to learn a new move), run, yes, no, or none (just read on). Ends at the next decision."""
    name = "battle"

    def __init__(self, body):
        super().__init__(body)
        self.do = body.get("do", "none")
        self.slot, self.pid, self.item = int(body.get("slot", 0)), body.get("pid"), int(body.get("item", 0))
        self.refused = 0
        self.lines = []
        self.done = self.do == "none"
        self.cool = 0
        self.asked = None
        self.ready = 0
        self.quiet = 0
        self.out = 0
        self.evolving = False

    def step(self, app):
        self.ticks += 1
        if self.ticks > 20000:
            return self.end(app, False, "timeout", said=self.lines)
        if app.frame % 2:
            return False
        b = Battle(app.sensor._read)
        if self.evolving and b.app and not (b.ok and b.menu()[0] == "command"):      # only A here: B stops an evolution
            self.cool = (self.cool or 16) - 1
            if self.cool == 8:
                app.release_all()
            elif self.cool == 0:
                app.hold(["A"])
            t = b.text() if b.ok else None
            if t and t not in self.lines:
                self.lines.append(t)
            return False
        if not b.ok:
            self.out += 1
            app.release_all()
            if self.out < 30:
                return False
            if b.app and b.app["overlay"] == OVERLAY:          # the battle is over but its screen stays: someone evolves
                self.evolving, self.cool = True, 0
                return False
            return self.end(app, True, "app_opened" if b.app else "over", said=self.lines, overlay=b.app and b.app["overlay"])
        self.out = 0
        t = b.text()
        self.quiet += 1
        if t and (not self.lines or self.lines[-1] != t):
            self.quiet = 0
            if self.lines and t.startswith(self.lines[-1]):
                self.lines[-1] = t
            else:
                self.lines.append(t)
        if self.cool:
            self.cool -= 1
            if self.cool == 8:
                app.release_all()
            return False
        kind, n = b.menu()
        sub = b.submenu() if kind in (None, "yes_no") else None
        if sub:                                       # the number of the last question stays while the bag covers it
            kind = None
        if sub:
            return self.in_submenu(app, b, sub)
        if self.asked in ("bag", "party"):
            self.done = True                          # the menu closed: the turn goes on
        if kind == "target" and self.do == "move" and self.refused < 6:      # a double battle: which rival?
            app.touch(*FOES[b.rival() if self.refused < 3 else 4 - b.rival()])
            self.refused += 1
            self.cool = 16
            return False
        if self.done:
            if kind == "yes_no" and "nickname" in (t or "").lower():
                app.touch(*NO)
                self.cool = 16
                return False
            if kind in ("command", "yes_no"):
                self.ready += 1
                if self.ready > 6:
                    return self.end(app, True, "your_turn", said=self.lines, menu=kind)
                return False
            self.ready = 0
            if self.quiet > 900:                     # a screen this controller does not know (choose next Pokemon...)
                return self.end(app, False, "stuck", said=self.lines, config=n)
            if kind == "moves":
                app.touch(*BACK)
            else:                                    # the page of a newly caught Pokemon only closes with A
                app.hold(["A" if any("was caught" in x for x in self.lines) else "B"])
            self.cool = 12
            return False
        spot = None
        if self.do in ("yes", "no", "forget"):
            if kind == "yes_no" and self.asked in (None, n):
                self.asked, spot = n, NO if self.do == "no" else YES
        elif kind == "command":
            spot = {"run": RUN, "ball": BAG, "heal": BAG, "switch": POKEMON}.get(self.do, FIGHT)
            self.asked = "command"
        elif kind == "moves":
            spot = SLOTS[self.slot]
            self.asked = "moves"
        if spot:
            app.touch(*spot)
            self.cool = 16
        elif self.asked in ("moves",) or self.asked and self.do not in ("move", "ball", "heal", "switch", "forget"):
            self.done = True
        elif self.quiet > 600:
            return self.end(app, False, "no_menu", said=self.lines)
        return False

    def in_submenu(self, app, b, sub):
        """The bag or the party covers the battle's buttons."""
        screen, spot = sub["screen"], None
        if self.quiet > 900:
            return self.end(app, False, "stuck", said=self.lines, screen=screen)
        if screen == "busy" and self.quiet > 120:     # a message like "is already in battle!" waits for a key
            app.hold(["A"])
            self.cool = 40
            return False
        if self.done or self.do not in ("ball", "heal", "send", "switch", "forget"):
            if screen == "party" and self.do != "no":  # the game wants the next Pokemon
                self.ready += 1
                return self.end(app, True, "your_turn", said=self.lines, menu="party") if self.ready > 6 else False
            spot = CLOSE if screen != "busy" else None
            if self.do == "no" and screen == "party":  # leaving the party is the answer: nothing is asked again
                self.done = True
        elif self.do == "ball":
            if screen == "bag":
                spot = BALLS_POCKET
            elif screen == "pocket":
                page = b.read(b.story._u32(sub["at"]) + BALLS_PAGE, 1)[0]
                spot = ITEMS[self.slot % 6] if page == self.slot // 6 else NEXT_PAGE
            elif screen == "use":
                spot, self.asked = USE, "bag"
        elif self.do == "forget":
            if screen == "learn":
                self.refused += 1
                spot = OLD_MOVES[self.slot] if self.refused < 4 else CLOSE       # a hidden machine's move cannot be forgotten
                self.done = self.refused >= 4
            elif screen == "forget":
                spot, self.asked = USE, "party"
        elif self.do == "heal" and screen in ("bag", "pocket", "use"):
            if screen == "pocket":
                i, page = b.heal_slot(sub, self.item)
                spot = CLOSE if i is None else ITEMS[i % 6] if page == i // 6 else NEXT_PAGE
                self.done = i is None
            else:
                spot = HP_POCKET if screen == "bag" else USE
        elif screen == "party":
            i = next((i for i, m in enumerate(b.buttons(sub)) if m["pid"] == self.pid), None)
            if i is None or self.refused > 2:         # not there, or the game does not let it change
                if self.do == "send":
                    return self.end(app, False, "stuck", said=self.lines, screen=screen)
                spot, self.done = CLOSE, True
            else:
                spot = PARTY[i]
                if self.do == "heal":
                    self.asked = "party"
                    self.refused += 1
        elif screen == "shift":
            spot, self.asked = SHIFT, "party"
            self.refused += 1
        if spot:
            app.touch(*spot)
            self.cool = 16
        return False


class Lead(Reported):
    """Put a Pokemon first in the party through the field menu: X, POKEMON, SWITCH, and out again."""
    name = "lead"
    CHOOSE, MENU, SUBMENU, TARGET = 1, 2, 15, 28       # states of the game's party screen

    def __init__(self, body):
        super().__init__(body)
        self.pid = str(body.get("pid"))
        self.cool = 0
        self.free = 0

    def step(self, app):
        self.ticks += 1
        if self.ticks > 6000:
            return self.end(app, False, "timeout")
        if self.cool:
            self.cool -= 1
            if self.cool == 14:
                app.release_all()
            return False
        s = Story(app.sensor._read)
        party = s.party()
        if s.torn:
            return False
        slot = next((i for i, m in enumerate(party) if m["pid"] == self.pid), None)
        if slot is None:
            return self.end(app, False, "not_in_party")
        key = self.key(s, s.app(), slot)
        if key == "done":
            self.free += 1
            return self.end(app, True, "first", species=party[0]["species"]) if self.free > 30 else False
        self.free = 0
        if key:
            app.hold([key])
            self.cool = 20
        return False

    def key(self, s, a, slot):
        """The next key to press, "done", or None to wait."""
        if a:
            state = a["state"]
            if state in (self.MENU, self.SUBMENU):
                m = s.menu(s._u32(a["data"] + PARTY_MENU), s._u32(a["data"]))
                want = next((i for i, o in enumerate(m["options"]) if o.upper() == "SWITCH"), None) if m else None
                return None if m is None else "B" if want is None or not slot else step_to(m["cursor"], want)
            at = s.read(a["data"] + PARTY_CURSOR, 1)[0]
            if state == self.CHOOSE:
                return "B" if not slot else grid_to(at, slot)
            return grid_to(at, 0) if state == self.TARGET else None
        t = s._u32(s.fs + 0x10)
        if not s._ok(t):
            return "done" if not slot else "X"
        env = s._u32(t + 12)
        m = s.menu(s._u32(env + 0x20)) if s._ok(env) else None
        if not m:
            return None
        want = next((i for i, o in enumerate(m["options"]) if o.upper().endswith("MON")), None)
        return "B" if want is None or not slot else step_to(m["cursor"], want)


PARTY_MENU, PARTY_CURSOR = 0x700, 0xB29            # in the party screen: its open menu, and the slot under the cursor


def step_to(cursor, want):
    return "A" if cursor == want else "DOWN" if cursor < want else "UP"


def grid_to(at, want):
    """The party screen has two columns: 0 1 / 2 3 / 4 5. Above 5 is the button to leave: DOWN goes from it to 0.
    Changes row in the left column, where every row has a Pokemon."""
    if at == want:
        return "A"
    if at > 5:
        return "DOWN"
    if at // 2 != want // 2:
        return "LEFT" if at % 2 else "UP" if at > want else "DOWN"
    return "RIGHT" if at < want else "LEFT"


class Buy(Reported):
    """Buy a list of items from the clerk whose menu is open, then leave: {"items": [{"id", "count"}]}."""
    name = "buy"

    def __init__(self, body):
        super().__init__(body)
        self.todo = [(int(x["id"]), int(x["count"])) for x in body.get("items") or [] if int(x["count"]) > 0]
        self.cool, self.out, self.bought = 0, 0, []

    def step(self, app):
        self.ticks += 1
        if self.ticks > 20000:
            return self.end(app, False, "timeout", bought=self.bought, left=self.todo)
        if self.cool:
            self.cool -= 1
            if self.cool == 7:
                app.release_all()
            return False
        s = Story(app.sensor._read)
        shop = Shop(s)
        if shop.at is None:
            self.out += 1
            return self.end(app, not self.todo, "left the shop", bought=self.bought, left=self.todo) if self.out > 20 else False
        self.out = 0
        key = self.key(s, shop)
        if key:
            app.hold([key])
            self.cool = 13
        return False

    def key(self, s, shop):
        state = shop.state
        if state == shop_states.CONTEXT:
            m = s.menu(s._u32(shop.at + shop_states.CHOICES))
            return None if not m else step_to(m["cursor"], 0) if self.todo else "B"        # BUY is the first option
        if state == shop_states.BUY:
            if not self.todo:
                return "B"
            ids = [i["id"] for i in shop.items()]
            if self.todo[0][0] not in ids:
                self.todo.pop(0)
                return None
            return step_to(shop.cursor(), ids.index(self.todo[0][0]))
        if state == shop_states.QUANTITY:
            d = self.todo[0][1] - shop.amount() if self.todo else 0
            return "A" if not d else "RIGHT" if d >= 10 else "UP" if d > 0 else "DOWN" if d > -10 else "LEFT"
        if state == shop_states.CONFIRM:
            m = s.menu(s._u32(shop.at + shop_states.CHOICES))
            if not m:
                return None
            if m["cursor"] == 0 and self.todo:
                self.bought.append(self.todo.pop(0))
            return step_to(m["cursor"], 0)
        if state == shop_states.BYE:                  # "Please come again!"
            return "B"
        return "A" if state in (shop_states.THANKS, shop_states.PAID, shop_states.GIFT) else None
