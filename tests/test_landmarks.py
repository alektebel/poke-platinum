import json

from brain.landmarks import Landmarks, compare, load, table


def view(place="Bedroom", have=(), items=(), badges=0, champion=False):
    return {"field": {"map": {"name": place}} if place else None, "pokedex": {"have": list(have)}, "bag": {"key_items": {i: 1 for i in items}}, "trainer": {"badges": badges, "champion": champion},
            "party": [{"species": "Turtwig", "level": 5}]}


def test_each_landmark_is_written_once_with_its_time_and_timesteps(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    t = {"timesteps": 0, "choices": 0, "usd": 0}
    m = Landmarks("juan", lambda: t)
    assert m.look(view(items=["Journal"])) == []                                   # what it starts with is no landmark
    t.update(timesteps=500, choices=3)
    assert m.look(view("Town", have=["Turtwig"], items=["Journal"])) == [("place", "Town"), ("pokemon", "Turtwig")]
    assert m.look(view("Town", have=["Turtwig"])) == [] and m.look(view("Bedroom")) == []
    m = Landmarks("juan", lambda: t)                                                # the next session, gone back to an older save
    t.update(timesteps=900)
    assert m.look(view("Town", have=["Turtwig"], badges=1)) == [("badge", "1")] and not m.new
    m.defeat("Roark"), m.defeat("Roark")
    lines = load("juan")
    assert [x["kind"] for x in lines] == ["start", "place", "pokemon", "badge", "defeat", "defeat"]
    assert lines[1]["timesteps"] == 500 and lines[3]["place"] == "Town" and lines[3]["party"] == ["Turtwig L5"] and len(lines[1]["when"]) == 19
    assert "BADGE 1  (Town)" in table("juan") and "lost battle 2: Roark" in table("juan")


def test_two_runs_side_by_side(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for run, n in (("juan", 700), ("jev", 400)):
        m = Landmarks(run, lambda: {"timesteps": n, "choices": 1, "usd": 0})
        m.look(view()), m.look(view("Town"))
    m.look(view(None, champion=True))
    rows = compare(["juan", "jev"]).splitlines()
    assert rows[1].split() == ["Town", "700", "400"] and rows[2].split()[-2:] == ["-", "400"]


def test_without_a_name_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    m = Landmarks()
    m.look(view()), m.add("taught", "x"), m.defeat("y")
    assert not list(tmp_path.iterdir()) and json.dumps(load("none")) == "[]"
