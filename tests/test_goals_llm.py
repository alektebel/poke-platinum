import pytest

from brain.goals import clean_check, clean_goal, is_done

NEW = {"talked": [], "heard": []}


def view(name="Route 201", party=()):
    return {"field": {"map": {"name": name}}, "party": list(party)}


def test_map_check_uses_exact_names():
    assert clean_check({"type": "map", "map": "route 201"}) == {"type": "map", "map": "Route 201"}
    with pytest.raises(ValueError, match="real names"):
        clean_check({"type": "map", "map": "Laboratory"})


def test_unknown_or_empty_checks_are_refused():
    for bad in (None, {}, {"type": "win"}, {"type": "talked", "to": " "}, {"type": "heard"}):
        with pytest.raises(ValueError):
            clean_check(bad)
    with pytest.raises(ValueError):
        clean_goal({"goal": "", "done": {"type": "healed"}})


def test_is_done():
    assert is_done({"type": "map", "map": "Route 201"}, view(), NEW)
    assert not is_done({"type": "map", "map": "Route 202"}, view(), NEW)
    assert not is_done({"type": "map", "map": "Route 201"}, {"field": None, "party": []}, NEW)
    assert not is_done({"type": "party", "at_least": 1}, view(), NEW)
    assert is_done({"type": "party", "at_least": 1}, view(party=[{"hp": 3, "max_hp": 20}]), NEW)
    assert not is_done({"type": "healed"}, view(party=[{"hp": 3, "max_hp": 20}]), NEW)
    assert not is_done({"type": "healed"}, view(), NEW)
    assert is_done({"type": "heard", "text": "rowan"}, view(), {"talked": [], "heard": ["Prof. Rowan is here"]})
