"""A recorded voice in somebody's mouth (harness/spoken.py): the sound, the seam and what the studio does with them."""
import json
import subprocess

import numpy as np
import pytest

from harness import caramel, crew, film, hear, lipsync, media, spoken
from harness.paths import find_ffmpeg

FF = find_ffmpeg({})
R = spoken.RATE


def _tone(seconds, hz, loud):
    return loud * np.sin(np.arange(int(seconds * R)) * 2 * np.pi * hz / R)


def test_the_voice_takes_the_moment_of_the_old_one_and_the_room_stays():
    room = np.random.default_rng(1).normal(0, .002, 4 * R)
    shot, line = room.copy(), np.concatenate([np.zeros(R // 2), _tone(.8, 700, .5), np.zeros(R // 2)])
    shot[int(1.5 * R):int(2.5 * R)] += _tone(1, 300, .2)
    voice, sound = spoken.lay(shot, line)
    level = lambda x, a, b: np.sqrt((x[int(a * R):int(b * R)] ** 2).mean())                       # noqa: E731
    assert len(voice) == len(sound) == len(shot) and abs(level(voice, 1.6, 2.2) / .1414 - 1) < .15       # there, as loud as the old voice
    hz = np.fft.rfftfreq(R // 2, 1 / R)[np.argmax(abs(np.fft.rfft(sound[int(1.6 * R):int(2.1 * R)])))]
    assert abs(hz - 700) < 5 and level(voice, 0, 1.4) == 0
    assert .5 < level(sound, 2.6, 2.9) / .002 < 2 and np.array_equal(sound[:R], shot[:R])               # the room goes on where the old voice was longer
    long = spoken.lay(shot, np.concatenate([_tone(3.2, 700, .5)]))[0]
    assert np.flatnonzero(abs(long) > .01)[-1] / R - np.flatnonzero(abs(long) > .01)[0] / R > 3          # a longer line keeps its last word


def test_the_sound_moves_onto_the_lips():
    x = np.arange(2 * R, dtype=float)
    assert spoken.moved(x, 0) is x and spoken.moved(x, -5)[0] == x[R // 5] and spoken.moved(x, 5)[R // 5] == x[0] and len(spoken.moved(x, -5)) == len(spoken.moved(x, 5)) == len(x)


@pytest.mark.skipif(not FF, reason="ffmpeg is needed")
def test_the_large_head_is_laid_back_without_a_seam(tmp_path):
    clip = lambda name, c: subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"color={c}:s=270x480:r=24:d=0.5", "-pix_fmt", "yuv420p", str(tmp_path / name)], check=True)      # noqa: E731
    clip("near.mp4", "0x808080"), clip("far.mp4", "0x707070"), clip("other.mp4", "0xf0f0f0")
    p = lambda n: str(tmp_path / n)                                                                       # noqa: E731
    assert spoken.back(FF, p("near.mp4"), p("far.mp4"), (60, 60, 210, 326), (270, 480), p("out.mp4")) < spoken.APART
    raw = np.frombuffer(subprocess.run([FF, "-v", "error", "-i", p("out.mp4"), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout, np.uint8).reshape(480, 270)
    assert abs(int(raw[190, 135]) - 128) < 4 and abs(int(raw[20, 20]) - 112) < 4 and abs(np.diff(raw[190].astype(int))).max() < 6
    assert spoken.back(FF, p("other.mp4"), p("far.mp4"), (60, 60, 210, 326), (270, 480), p("out.mp4")) > spoken.APART


def test_the_studio_records_first_and_goes_on_alone_without_the_voice(tmp_path, monkeypatch):
    b = crew.read(json.dumps({"medium": "film", "cast": [{"id": "a", "look": "a woman in his old coat"}, {"id": "b", "look": "a man, tired"}], "place": {"look": "a room"}, "shots": [
        {"size": "close-up", "who": ["a"], "action": "x", "line": "Am I too late?"}, {"size": "close-up", "who": ["b"], "action": "x", "line": "No."}, {"size": "wide shot", "who": ["a"], "action": "x"}]}))
    film.Film.begin(str(tmp_path), b, True)
    f, said = film.Film(str(tmp_path), {}, FF or ""), []
    f.real = True
    for m in (hear, lipsync):
        monkeypatch.setattr(m, "available", lambda _c: True)
    monkeypatch.setattr(media, "unload_llms", lambda *_: None)
    monkeypatch.setattr(caramel, "there", lambda: True)

    def speak(_cfg, _ff, lines, out, voice, **_):
        said.append((lines, voice))
        if voice == "male":
            raise RuntimeError("never said right")
        open(out, "wb").close()
    monkeypatch.setattr(caramel, "speak", speak)
    f._record()
    assert said == [(["Am I too late?"], "female"), (["No."], "male")] and f.has("line1.wav") and not f.has("line2.wav") and not f.has("line3.wav")
