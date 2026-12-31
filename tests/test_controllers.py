"""The battle controller against a scripted game: it must press the right button and stop at the next decision."""
import bridge.actions as actions
from bridge.actions import BattleAct
from bridge.battle import FIGHT, NO, OLD_MOVES, SLOTS, YES


class App:
    frame = 0
    last_result = None

    class sensor:
        _read = None

    def __init__(self):
        self.touched, self.held = [], []

    def touch(self, *p):
        self.touched.append(p)

    def hold(self, keys):
        self.held += keys

    def release_all(self):
        pass


def play(monkeypatch, body, menu_of, limit=5000):
    """menu_of(app) -> (kind, config, text), or None when the battle is over."""
    app = App()

    class Fake:
        app = None

        def __init__(self, read):
            now = menu_of(app)
            self.app = {"overlay": actions.OVERLAY} if now == "evolution" else None
            now = None if now == "evolution" else now
            self.ok = now is not None
            self.now = now or (None, 0, None)

        def menu(self):
            return self.now[:2]

        def text(self):
            return self.now[2]

        def submenu(self):
            return {"screen": self.now[3], "at": 0} if len(self.now) > 3 else None

        def heal_slot(self, sub, item):
            return 7, 1                              # second place of the second page

        def buttons(self, sub):
            return [{"pid": "aa"}, {"pid": "bb"}]

        def rival(self):
            return 1

        def read(self, a, n):
            return bytes(n)                          # first page of the pocket

        class story:
            _u32 = staticmethod(lambda a: 0)

    monkeypatch.setattr(actions, "Battle", Fake)
    c = BattleAct(body)
    for app.frame in range(limit):
        if c.step(app):
            return app, c.result
    raise AssertionError("the controller never ended")


def test_move_opens_fight_then_the_slot_then_reads_on(monkeypatch):
    def game(app):
        if len(app.touched) == 0:
            return "command", 1, "What will TURTWIG do?"
        if len(app.touched) == 1:
            return "moves", 11, "What will TURTWIG do?"
        return (None, 0, "TURTWIG used Withdraw!") if len(app.held) < 3 else ("command", 1, "What will TURTWIG do?")
    app, r = play(monkeypatch, {"do": "move", "slot": 1}, game)
    assert app.touched == [FIGHT, SLOTS[1]] and r["end"] == "your_turn"
    assert "TURTWIG used Withdraw!" in r["said"]


def test_no_is_answered_once_and_a_new_question_is_left_alone(monkeypatch):
    app, r = play(monkeypatch, {"do": "no"}, lambda a: ("yes_no", 14 if not a.touched else 15, "?"))
    assert app.touched == [NO] and r["end"] == "your_turn" and "B" not in app.held      # B would mean "no"


def test_end_of_battle(monkeypatch):
    _, r = play(monkeypatch, {"do": "none"}, lambda a: (None, 0, "won!") if len(a.held) < 4 else None)
    assert r["ok"] and r["end"] == "over"


def test_unknown_screen_is_reported_instead_of_pressing_for_ever(monkeypatch):
    _, r = play(monkeypatch, {"do": "none"}, lambda a: (None, 0, "Choose a Pokemon."), limit=20000)
    assert not r["ok"] and r["end"] == "stuck"


def test_an_old_move_is_forgotten_for_a_new_one(monkeypatch):
    def game(app):
        n = len(app.touched)
        if n == 0:
            return "yes_no", 2, "Make it forget another move?"
        if n < 3:
            return None, 0, "Which move should be forgotten?", ("learn", "forget")[n - 1]
        return (None, 0, "TURTWIG learned Curse!") if len(app.held) < 3 else None
    app, r = play(monkeypatch, {"do": "forget", "slot": 1}, game)
    assert app.touched == [YES, OLD_MOVES[1], actions.USE] and r["end"] == "over"
    assert "TURTWIG learned Curse!" in r["said"]


def test_a_move_that_cannot_be_forgotten_does_not_trap_it(monkeypatch):
    def game(app):
        if not app.touched:
            return "yes_no", 2, "Make it forget another move?"
        return ("yes_no", 3, "Give up?") if actions.CLOSE in app.touched else (None, 0, "Which move should be forgotten?", "learn")
    app, r = play(monkeypatch, {"do": "forget", "slot": 0}, game)
    assert app.touched[-1] == actions.CLOSE and r["end"] == "your_turn" and r["menu"] == "yes_no"


def test_the_bag_is_seen_although_the_last_question_left_its_number(monkeypatch):
    """After "Use next Pokemon?" the game still says 16 while the bag is open."""
    def game(app):
        n = len(app.touched)
        if n == 0:
            return "command", 1, "What will PSYDUCK do?"
        if n < 4:
            return "yes_no", 16, "What will PSYDUCK do?", ("bag", "pocket", "use")[n - 1]
        return (None, 0, "JEV used one Poke Ball!") if len(app.held) < 3 else None
    app, r = play(monkeypatch, {"do": "ball", "slot": 0}, game)
    assert app.touched == [actions.BAG, actions.BALLS_POCKET, actions.ITEMS[0], actions.USE] and r["end"] == "over"


def test_a_double_battle_asks_whom_to_hit(monkeypatch):
    """The question comes a moment after the move, when the controller already thinks it is done."""
    def game(app):
        n = len(app.touched)
        if n < 2:
            return ("command", 1, "What will TURTWIG do?") if n == 0 else ("moves", 11, "What will TURTWIG do?")
        if n == 2:
            return (None, 0, "What will TURTWIG do?") if app.frame < 90 else ("target", 12, "What will TURTWIG do?")
        return (None, 0, "TURTWIG used Tackle!") if len(app.held) < 5 else ("command", 1, "What will TURTWIG do?")
    app, r = play(monkeypatch, {"do": "move", "slot": 0}, game)
    assert app.touched == [FIGHT, SLOTS[0], actions.FOES[1]] and "TURTWIG used Tackle!" in r["said"]


def test_an_evolution_only_gets_a(monkeypatch):
    """B would stop it."""
    app, r = play(monkeypatch, {"do": "none"}, lambda a: "evolution" if len(a.held) < 6 else None)
    assert set(app.held) == {"A"} and r["ok"] and r["end"] == "over"
