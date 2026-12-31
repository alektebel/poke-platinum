"""The battle controller against a scripted game: it must press the right button and stop at the next decision."""
import bridge.actions as actions
from bridge.actions import BattleAct
from bridge.battle import FIGHT, NO, SLOTS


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
            self.ok = now is not None
            self.now = now or (None, 0, None)

        def menu(self):
            return self.now[:2]

        def text(self):
            return self.now[2]

        def submenu(self):
            return {"screen": self.now[3], "at": 0} if len(self.now) > 3 else None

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
