import io
import json
import struct

from PIL import Image

from bridge.film import IDLE, Film
from bridge.story import Story
from brain.diary import Diary


class FakeProcess:
    def __init__(self, *a, **k):
        self.stdin, self.data = self, bytearray()

    def write(self, b):
        self.data += b

    def close(self):
        pass

    def wait(self, timeout):
        pass


def test_film_keeps_play_and_cuts_the_thinking(tmp_path):
    f = Film(str(tmp_path), popen=FakeProcess)
    img = Image.new("RGB", (256, 384))
    for i in range(10):
        f.add(img, i * 4, True)
    for i in range(10, 200):
        f.add(img, i * 4, False)
    f.add(img, 800, True)
    r = f.close()
    frames = [int(x) for x in open(tmp_path / "frames.txt")]
    assert r["pictures"] == len(frames) == 10 + IDLE + 1 and frames[-1] == 800
    assert len(f.out.data) == len(frames) * 256 * 384 * 3


def test_film_survives_a_dead_encoder(tmp_path):
    class Dead(FakeProcess):
        def write(self, b):
            raise BrokenPipeError("gone")
    f = Film(str(tmp_path), popen=Dead)
    f.add(Image.new("RGB", (256, 384)), 4, True)
    f.add(Image.new("RGB", (256, 384)), 8, True)
    assert "gone" in f.close()["error"]


def test_diary_stamps_frames_and_saves_shots(tmp_path):
    png = io.BytesIO()
    Image.new("RGB", (4, 4)).save(png, "PNG")
    d = Diary(str(tmp_path), fetch=lambda p: b'{"frame": 77}' if p == "/ping" else png.getvalue())
    d.add("choice", pick="A")
    d.add("event", text="é")
    a, b = [json.loads(x) for x in open(tmp_path / "events.jsonl", encoding="utf-8")]
    assert (a["frame"], a["pick"], b["text"]) == (77, "A", "é") and (tmp_path / a["shot"]).exists() and "shot" not in b


def test_diary_never_stops_the_game(tmp_path):
    def broken(p):
        raise ConnectionError("no bridge")
    d = Diary(str(tmp_path), fetch=broken)
    d.add("choice", pick="A")
    assert "no bridge" in json.loads(open(tmp_path / "events.jsonl").read())["note"]
    Diary(None).add("choice")                       # off: does nothing


def test_pokedex_counts():
    s = Story.__new__(Story)
    s.fs = 1
    s.entry = lambda i: (0x1000, 0) if i == 7 else (None, 0)
    caught, seen = [0] * 16, [0] * 16
    caught[12], seen[12], seen[0] = 1 << 2, 1 << 2 | 1 << 5, 1
    caught[15] = seen[15] = 0xFF000000                   # what the game really keeps there
    s.read = lambda a, n: struct.pack("<33I", 0xBEEFCAFE, *caught, *seen)
    assert s.pokedex() == {"seen": 3, "caught": 1, "have": ["Turtwig"]}
    s.read = lambda a, n: bytes(132)
    assert s.pokedex() is None
