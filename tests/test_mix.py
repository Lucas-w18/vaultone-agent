"""harness/mix.py: voices, music and the room of a film."""
import json
import os
import subprocess

import pytest

from harness import crew, film, finish, mix
from harness.paths import find_ffmpeg

FF = find_ffmpeg({})
needs_ffmpeg = pytest.mark.skipif(not FF, reason="no ffmpeg here")
np = pytest.importorskip("numpy")
SET = [{"thing": "back wall", "w": 6, "h": 2.7, "d": .1, "x": 0, "z": -2, "y": 0}, {"thing": "old radio", "w": .4, "h": .3, "d": .2, "x": 1, "z": 0, "y": .8},
       {"thing": "table", "w": 2, "h": .8, "d": 3, "x": 0, "z": 0, "y": 0}]


def brief(**more):
    return {"shots": [{"action": "waits"}, {"focus": "old radio", "action": "the dial glows", "marks": []}], "set": SET} | more


def tone(path, source, seconds):
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", source, "-t", str(seconds), "-ar", "48000", str(path)], check=True)


def test_music_comes_out_of_the_radio_only_when_the_story_says_so():
    assert mix.source(brief(), 1)["thing"] == "old radio"
    assert mix.source(brief(), 0) is None                                # from the first frame it is a score
    assert mix.source(brief(shots=[{"action": "waits"}, {"action": "walks"}]), 1) is None


def test_a_thing_is_heard_from_where_it_stands():
    view = [{"camera": {"at": [0, 1.4, 2], "lens": 40}, "view": {"things": []}, "people": [{"who": "a", "x": .5, "away": 3, "in": True}]}]
    b = {"shots": [{"marks": [{"who": "a", "x": 0, "z": -1}]}]}
    x, far = mix.place(b, view, 0, SET[1])
    assert .3 < x < .6 and 2.2 < far < 2.3                               # outside the list of what is seen, so by the plan: to the right
    left, right = mix.sides(x, far)
    assert left < right < 1.2 and mix.sides(0, 6)[0] < mix.sides(0, 1.5)[0] == pytest.approx(1)
    assert mix.place(b, [], 0, SET[1]) == (0.0, 1.5)


def test_the_two_copies_of_the_music_add_up_to_one():
    from math import isclose
    gains = [mix.fader([(3, 4), (5, 6)], under).split("exprs='val(0)*(")[1].split(")|val(1)")[0] for under in (True, False)]
    for t in (0, 2.6, 2.8, 3.5, 4.5, 6.4, 9):                            # 4.5: between two close lines it stays down
        down, up = (eval(g, {"clip": lambda v, a, b: max(a, min(b, v)), "t": t}) for g in gains)      # noqa: S307 - our own formula, not input
        assert isclose(down + up, 1) and (down == 1) == (2.9 <= t <= 6.2)


def test_a_room_has_an_echo_and_a_street_has_none(tmp_path):
    assert not mix.room({"set": SET[1:]}, str(tmp_path / "room.wav"))
    assert mix.room({"set": SET}, str(tmp_path / "room.wav")) and os.path.getsize(tmp_path / "room.wav") > 9000


@needs_ffmpeg
def test_a_hissing_voice_comes_closer_to_speech(tmp_path):
    tone(tmp_path / "v.wav", "anoisesrc=color=pink:a=.3:seed=1", 2)
    was = mix.balance(mix._read(FF, str(tmp_path / "v.wav")))
    how, talk = mix.voice(FF, str(tmp_path / "v.wav"))
    now = mix.balance(mix._read(FF, str(tmp_path / "v.wav"), how))
    assert abs(now[3] - mix.SPEECH[3]) < abs(was[3] - mix.SPEECH[3]) - 4 and talk[0] < .1 and talk[1] > 1.9


@needs_ffmpeg
def test_a_whole_mix_with_a_radio_a_room_and_a_voice(tmp_path):
    """Silence without a time in front of the music once made every sample of the film noise, and only a measurement showed it."""
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a room"}, "finish": False, "shots": [
        {"size": "wide shot", "action": "x", "seconds": 2}, {"size": "close-up", "action": "The old radio begins to glow", "seconds": 2},
        {"size": "close-up", "who": ["a"], "line": "Hello", "action": "z", "seconds": 2}]}))
    b |= {"set": SET, "score": {"mode": "own", "from": 2}, "music": "waltz"}
    film.Film.begin(str(tmp_path), b, False)
    f = film.Film(str(tmp_path), {}, FF)
    f.beats = lambda lengths: ([2.0] * 3, 0.0)
    for i in range(3):
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:r=24:d=2", "-f", "lavfi", "-i", f"anoisesrc=d=2:seed={i + 3}:a=.4,volume='between(t,.6,1.3)':eval=frame,"
                        "aformat=channel_layouts=stereo:sample_rates=48000", "-c:a", "aac", "-shortest", str(tmp_path / f"shot{i + 1}.mp4")], check=True)
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=f=55:d=9:r=48000", "-f", "lavfi", "-i", "sine=f=660:d=9:r=48000", "-filter_complex", "amix=inputs=2:normalize=0",
                    str(tmp_path / "music.mp3")], check=True)
    f._cut("film.mp4", True)
    finish.master(FF, f.path("film.mp4"), True)
    loud, peak = finish.loudness(FF, f.path("film.mp4"))
    assert abs(loud + 14) < .6 and peak <= -1 and f.out_of_place() == []
    sound = mix._read(FF, f.path("film.mp4"))
    level = lambda a, b: 10 * np.log10((sound[int(a * 48000):int(b * 48000)] ** 2).mean() + 1e-12)                      # noqa: E731
    assert level(0, 1.5) < -40 < level(3.4, 3.9) < level(4.7, 5.2) - 6  # silence, then the radio, then the voice well above it
    second = sound[int(2.95 * 48000):][:48000]                           # one second: one Hz a step
    spectrum = np.abs(np.fft.rfft(second * np.hanning(48000)))
    assert spectrum[660] > 30 * spectrum[55]                             # and a small radio has no bass


@needs_ffmpeg
def test_a_narrator_lies_on_the_cuts_with_his_words_under_the_picture(tmp_path):
    shot = lambda say, **k: {"size": "wide shot", "action": "x", "seconds": 2, "say": say, **k}                       # noqa: E731
    base = {"cast": [{"id": "a", "look": "x"}], "place": {"look": "a room"}, "finish": False}
    b = crew.read(json.dumps({**base, "shots": [shot("Somebody has to turn off the light in your fridge."), shot(""), shot("Nobody ever thanked him.")]}))
    assert b["shots"][0]["seconds"] >= 4 and b["shots"][1]["seconds"] == 2                                           # time for the words
    assert not any(s["say"] for s in crew.read(json.dumps({**base, "shots": [shot("Once."), shot("", who=["a"], line="Hello")]}))["shots"])     # one kind of voice in a film
    film.Film.begin(str(tmp_path), b, True)
    f = film.Film(str(tmp_path), {}, FF)
    f.size, f.beats = (320, 576), lambda lengths: ([2.0] * 3, 0.0)
    for i in range(3):
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=navy:s=320x576:r=24:d=2", "-f", "lavfi", "-i", "anoisesrc=d=2:a=.01", "-c:a", "aac", "-shortest", str(tmp_path / f"shot{i + 1}.mp4")], check=True)
    tone(tmp_path / "voice.wav", "sine=f=900:r=48000,volume='between(t,0,1.5)+between(t,2,3)':eval=frame", 3.2)
    (tmp_path / "voice.json").write_text(json.dumps({"lines": [s["say"] for s in b["shots"] if s["say"]], "shots": [0, 2], "spans": [[0, 1.5], [2, 3]]}))
    f.narrate()                                                                                                      # recorded already: nothing to do
    f._cut("film.mp4", False)
    sound = mix._read(FF, f.path("film.mp4"))
    level = lambda a, b: 10 * np.log10((sound[int(a * 48000):int(b * 48000)] ** 2).mean() + 1e-12)                      # noqa: E731
    assert min(level(.5, 1.6), level(4.3, 5)) > max(level(2.2, 4), level(5.4, 5.9)) + 15
    bright = lambda t: max(subprocess.run([FF, "-v", "error", "-ss", str(t), "-i", f.path("film.mp4"), "-frames:v", "1", "-vf", "format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout)     # noqa: E731
    assert bright(1) > 130 > 100 > bright(3) and bright(4.6) > 130
    assert f._told([0, 1, 2])[1][0] == 2.15 and f._told([0, .5, 1])[1][0] == 2.05                                    # a long line runs on, the next one waits
