"""harness/mix.py: voices, music and the room of a film."""
import io
import json
import os
import subprocess

import numpy as np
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
    assert [s["say"] for s in crew.read(json.dumps({**base, "shots": [shot("Once."), shot("Twice.", who=["a"], line="Hello")]}))["shots"]] == ["Once.", ""]     # silent where somebody speaks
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
    assert bright(1) > 130 > 100 > bright(3.6) and bright(4.6) > 130
    assert f._told([0, 1, 2])[1][0] == 2.15 and f._told([0, .5, 1])[1][0] == 2.05                                    # a long line runs on, the next one waits


@needs_ffmpeg
def test_the_narrator_never_talks_over_somebody_and_the_words_lead_the_beat(tmp_path, monkeypatch):
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a room"}, "finish": False, "shots": [
        {"size": "wide shot", "action": "x", "seconds": 3, "say": "Almost closing."}, {"size": "close-up", "action": "x", "seconds": 3, "who": ["a"], "line": "Am I too late?"},
        {"size": "wide shot", "action": "x", "seconds": 3, "say": "She was scared to come in."}]}))
    film.Film.begin(str(tmp_path), b, True)
    f = film.Film(str(tmp_path), {}, FF)
    for i in range(3):
        on = "between(t,1,2)" if i == 1 else "0"
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=navy:s=320x576:r=24:d=3", "-f", "lavfi", "-i", f"sine=f=900:d=3,volume='{on}':eval=frame", "-c:a", "aac", "-shortest", str(tmp_path / f"shot{i + 1}.mp4")], check=True)
    voice = lambda first, last: (tmp_path / "voice.json").write_text(json.dumps({"lines": ["Almost closing.", "She was scared to come in."], "shots": [0, 2], "spans": [[0, first], [first + .4, first + .4 + last]]}))     # noqa: E731
    voice(2, 2)
    (at, _, d, words), = f._in_picture([0, 3, 6])
    assert abs(at - 4) < .11 and abs(d - 1) < .16 and words == "Am I too late?"
    voice(4, 2)
    assert f._told([0, 3, 6])[0][0] > 5                                                                               # it would have run into the question
    (tmp_path / "music.mp3").write_bytes(b"x")
    monkeypatch.setattr("harness.beat.listen", lambda *a: (70.0, .1))
    voice(2, 2)
    assert sum(f.beats([3.0] * 3)[0]) < 8.9                                                                           # room enough: cut on the beat
    voice(2, 2.7)
    played, first = f.beats([3.0] * 3)
    assert played == [3.0] * 3 and abs((6 + first - .1) / (60 / 70) % 1 - round((6 + first - .1) / (60 / 70) % 1)) < 1e-6     # not enough: whole shots, the last cut on a beat


@needs_ffmpeg
def test_a_phone_film_is_drawn_out_of_one_picture_never_with_the_seed_of_it(tmp_path, monkeypatch):
    from PIL import Image, ImageDraw

    from harness import media, qa
    from harness import workflows as wf
    shot = lambda size, see, **k: {"size": size, "action": "x", "seconds": 2, "who": ["a"], **k}                          # noqa: E731
    sees = ["medium shot, the train: he sits beside the rose bear.", "close-up, the train: his eyes go left.", "medium shot, elsewhere, the living room: the bear sits in one armchair, he in the other.", "medium shot, the train: two people."]
    b = crew.read(json.dumps({"medium": "phone", "cast": [{"id": "a", "look": "a man of 50"}, {"id": "b", "look": "a woman of 30"}], "place": {"look": "a train"}, "finish": False,
                              "shots": [shot("medium shot", ""), shot("close-up", ""), shot("medium shot", "", elsewhere=True), shot("medium shot", "", who=["a", "b"])]}))
    for s, see in zip(b["shots"], sees, strict=True):
        s["see"] = see
    b["props"] = [{"thing": "rose bear", "look": "a bear of red roses"}]
    film.Film.begin(str(tmp_path), b, True)
    f = film.Film(str(tmp_path), {}, FF)

    def png(im):
        out = io.BytesIO()
        im.save(out, "PNG")
        return out.getvalue()
    body = Image.new("L", f.size, 0)
    W, H = f.size
    ImageDraw.Draw(body).rectangle((W * .28, H * .33, W * .42, H * .43), fill=255)
    ImageDraw.Draw(body).rectangle((W * .1, H * .43, W * .55, H * .9), fill=255)
    for name in ("cast-a", "cast-b", "prop-1"):
        (tmp_path / f"{name}.png").write_bytes(png(Image.new("RGB", (400, 200), "grey")))
    sent, drawn, asked = {}, [], []
    monkeypatch.setattr(wf, "flux3_ok", lambda cfg: True)
    monkeypatch.setattr(wf, "cutout_mask", lambda image: "mask")
    monkeypatch.setattr(wf, "flux3", lambda pictures, words, *a, seed=None: drawn.append((pictures, words, seed)) or "still")
    monkeypatch.setattr(film.Film, "c", type("C", (), {"upload": lambda self, data, name: sent.__setitem__(name, data) or name, "stop": lambda self: None})())
    still = png(body.convert("RGB"))
    f.run = lambda g: png(body) if g == "mask" else still
    say = iter([{"ok": False, "problem": "two men"}, {"ok": True, "problem": ""},                                         # the master, then its second try
                {"ok": True, "problem": ""}, {"ok": False, "problem": "looks right", "fix": "He looks left."}, {"ok": True, "problem": ""}])
    monkeypatch.setattr(qa, "ask", lambda pictures, words, *a: asked.append(words) or next(say, {"ok": False, "problem": "a gap"}))
    monkeypatch.setattr(qa, "unload", lambda: None)
    chosen = []
    monkeypatch.setattr(f, "_number", lambda words, pictures: chosen.append(words) or len(pictures) - 2)
    monkeypatch.setattr(media, "available_models", lambda cfg: {wf.CUTTER})
    assert f._mastered([0, 1, 2, 3]) == [3]                                                                               # two people: another way
    masters = [s for _, w, s in drawn if "The place: " in w and "A photograph: " not in w]
    assert len(masters) == 2 and f.has("master-a.png") and not {s for _, w, s in drawn if "image 1. " in w} & set(masters)
    assert drawn[2][2] != drawn[5][2] and drawn[5][1].startswith("Take care: He looks left. A photograph: ") and "rose bear" not in drawn[5][1]
    assert len(drawn[2][0]) == 2 and len(drawn[5][0]) == 1 and sent[drawn[5][0][0]] == f._face("a")                       # refused once: without the master, which holds everybody where they stand
    assert "Replace the whole place" in drawn[4][1] and "elsewhere" not in drawn[4][1] and "as large beside the person as in the master" in asked[2]
    near = Image.open(io.BytesIO(sent["film-near2-0.png"]))
    assert sent["film-near1-0.png"] == f.read("master-a.png") != sent["film-near2-0.png"] and near.size == f.size
    f._one_room({})                                                                                                       # what came out of one picture is not painted over: this would ask for the models of the room pass
    assert f._moment(1).startswith("Change image 1. Now it is: close-up, the train.")
    b["shots"][2].update(see="He walks past the nurses.", where="a hospital corridor")
    film.Film.begin(str(tmp_path), b, True)
    f = film.Film(str(tmp_path), {}, FF)
    assert "The new place: a hospital corridor" in f._moment(2)
    monkeypatch.setattr(media, "available_models", lambda cfg: set())
    f.run = lambda g: 1 / 0                                                                                               # no model to cut with: the whole master
    assert f._near("a", [0, 1])(1) == f.read("master-a.png")
    f.run, say = lambda g: still, iter([])                                                                                # nobody is happy with a face alone: the choice does not ask for the product
    (tmp_path / "still2.png").unlink()
    monkeypatch.setattr(f, "_number", lambda words, pictures: chosen.append(words) or 0)
    assert f._mastered([1]) == [] and "no rose bear in the picture" in chosen[-1]
    b["medium"] = "film"
    film.Film.begin(str(tmp_path), b, True)
    assert film.Film(str(tmp_path), {}, FF)._mastered([0, 1]) == [0, 1]                                                   # a film with its own look is put together from its pieces, as before


def test_shots_are_filmed_from_their_pieces_and_a_speaking_face_photographed_out_of_them(tmp_path, monkeypatch):
    from harness import media, qa
    from harness import workflows as wf
    shot = lambda size, **k: {"size": size, "action": "a waits", "seconds": 2, "who": ["a"], **k}                       # noqa: E731
    film.Film.begin(str(tmp_path), crew.read(json.dumps({"cast": [{"id": "a", "look": "a man of 40"}, {"id": "b", "look": "a woman of 30"}], "place": {"look": "a diner"}, "finish": False,
                    "shots": [shot("wide shot"), shot("close-up"), shot("medium shot", who=["b"], line="Am I too late?"), shot("wide shot", who=["a", "b"])]})), True)
    f = film.Film(str(tmp_path), {}, FF)
    clip = tmp_path / "clip.mp4"
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x576:r=24:d=3", "-f", "lavfi", "-i", "anoisesrc=d=3:a=.01", "-c:a", "aac", "-shortest", str(clip)], check=True)
    for i in range(1, 5):
        (tmp_path / f"mock{i}.mp4").write_bytes(clip.read_bytes())
        (tmp_path / f"depth{i}.mp4").write_bytes(clip.read_bytes())
    picture = f._ff("-i", str(clip), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")
    for name in ("place", "cast-a", "cast-b", "mock1", "mock2", "mock3", "mock4"):
        (tmp_path / f"{name}.png").write_bytes(picture)
    monkeypatch.setattr(media, "available_models", lambda cfg: {wf.LTX_CAST, wf.LTX_PLAN})
    monkeypatch.setattr(media, "has_nodes", lambda cfg, name: True)
    monkeypatch.setattr(wf, "flux3_ok", lambda cfg: True)
    told = []
    loose = []
    monkeypatch.setattr(wf, "ltx", lambda cfg, first, words, *a, **k: told.append(words) or "film")
    monkeypatch.setattr(film, "PIECED", ((.909375, 1), (.725, 2)))
    monkeypatch.setattr(wf, "ltx_plan", lambda g, depth, until: loose.append((depth, until)) or g)
    monkeypatch.setattr(wf, "ltx_cast", lambda g, refs, place: g)
    monkeypatch.setattr(wf, "flux3", lambda pictures, words, *a, **k: told.append(words) or "still")
    monkeypatch.setattr(film.Film, "c", type("C", (), {"upload": lambda self, data, name: name, "stop": lambda self: None, "start": lambda self: None, "close": lambda self: None})())
    f.run = lambda g: clip.read_bytes() if g == "film" else picture
    verdicts = iter([{"ok": False, "problem": "a stranger", "fix": "one man alone"}])
    monkeypatch.setattr(film.Film, "_slop", lambda self, i, take: next(verdicts, {"ok": True, "problem": ""}))
    monkeypatch.setattr(qa, "unload", lambda: None)
    assert [f._apart(i) for i in range(4)] == [True, True, False, True]                                              # not a line
    assert f._closer(f._pieces([0, 1, 2, 3])) == []
    assert "Image 1: The man. A man of 40. Image 2: the empty place." in told[0] and "The man from Image 1 stands." in told[0] and "woman from Image 2" in told[2]
    assert told[3] == told[0] and f.has("shot1.pieces1.mp4") and f.has("first-takes/shot1-refused.mp4") and f.has("first-takes/shot2.mp4")                                                          # the refused take is kept; another take, not another word
    assert loose == [("film-depth1.mp4", .909375), ("film-depth2.mp4", .909375), ("film-depth4.mp4", .909375), ("film-depth1.mp4", .725)]      # refused once, the plan holds it longer
    assert "of image 2" in told[4] and "room of image 1" in told[4] and len(told) == 5 and f.has("still3.png") and f.has("shot2.mp4") and not f.has("shot3.mp4")
    assert abs(film.length(FF, f.path("shot1.mp4")) - 3) < .1
    for name in ("still1.png", "shot1.mp4"):
        (tmp_path / name).unlink()
    seen, says = [], ["Take 2 melts.\n{\"best\": 2}", "I can not say."]
    monkeypatch.setattr(film.Film, "_slop", lambda self, i, take: {"ok": False, "problem": "a stranger"})
    monkeypatch.setattr(media, "see", lambda model, words, pictures, **k: seen.append(len(pictures)) or says[len(seen) - 1])
    assert f._pieces([0]) == [] and seen == [2] and f.has("shot1.mp4") and f.has("shot1.pieces2.mp4")                 # none was right: the best of them, chosen once, after the last take
    for name in ("still1.png", "shot1.mp4"):
        (tmp_path / name).unlink()
    says.insert(1, "{\"best\": 1}")
    with monkeypatch.context() as m:
        f.b["props"] = [{"thing": "bear", "look": "a bear"}]
        m.setattr(film.Film, "_up_close", lambda self, i, clip: {"ok": False, "problem": "a nose"})
        m.setattr(film.Film, "_product", lambda self, i, png, k, fix="": b"mended" + fix.encode())
        found = iter([{0: (0, {"problem": "knobs on the soles", "fix": "roses on the soles"})}])                       # and looked at once more: the painter had kept the knobs
        m.setattr(film.Film, "_wares", lambda self, shots: next(found, {}))
        assert f._pieces([0]) == [] and f.read("still1.png") == b"mended roses on the soles" and not f.has("shot1.mp4")                   # the product was wrong in every take: put right in the picture, filmed from that
    f.b["props"] = []
    (tmp_path / "still1.png").unlink()
    assert f._pieces([0]) == [0]                                                                                       # no answer: a still is drawn, as before
    f.b["pieces"] = False
    assert not f._apart(0)


def test_a_take_is_held_to_what_a_camera_could_see_not_to_the_plan(tmp_path, monkeypatch):
    from harness import media
    film.Film.begin(str(tmp_path), crew.read(json.dumps({"cast": [{"id": "a", "look": "a man of 40 in a green jumper"}], "place": {"look": "a diner"}, "finish": False,
                    "shots": [{"size": "wide shot", "action": "a waits", "seconds": 1, "who": ["a"]}]})), True)
    f = film.Film(str(tmp_path), {}, FF)
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x576:r=24:d=1", str(tmp_path / "shot1.pieces.mp4")], check=True)
    asked, says = [], ['a list\n{"slop": false, "what": ""}', '{"slop": true, "what": "a cat\'s head on him"}', "no answer at all", '{"slop": false, "what": ""}']
    monkeypatch.setattr(media, "see", lambda model, words, pictures, **k: asked.append((words, len(pictures))) or says[len(asked) - 1])
    assert f._slop(0, ".pieces") == {"ok": False, "problem": "a cat's head on him"} and [n for _, n in asked] == [3, 1] and "one man of 40 in a green jumper" in asked[0][0]
    assert f._slop(0, ".pieces")["ok"]
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=white:s=320x576:r=24:d=0.5", "-f", "lavfi", "-i", "color=black:s=320x576:r=24:d=0.5", "-filter_complex", "concat", str(tmp_path / "shot1.two.mp4")], check=True)
    n = len(asked)
    assert "cuts to another picture at 0.5 s" in f._slop(0, ".two")["problem"] and len(asked) == n                      # measured, nobody is asked
    assert "must be there" not in asked[0][0].split("Look at one body")[0]
    f.b["props"] = [{"thing": "rose bear", "look": "a red bear of roses, no eyes, nose or mouth, round ears"}]                                                      # the plan shows the product: told to the video model, asked of the checker
    monkeypatch.setattr(film.Film, "_props", lambda self, n: [0])
    says += ['{"slop": true, "what": "the bear is missing"}']
    assert not f._slop(0, ".pieces")["ok"] and "The rose bear must be there" in asked[-1][0] and "rose bear stays there the whole time" in f._key(0)
    monkeypatch.setattr(film.Film, "_astray", lambda self, i, clip: .1)
    n = len(asked)
    assert "not where the plan has it" in f._slop(0, ".pieces")["problem"] and len(asked) == n                          # measured, nobody is asked
    monkeypatch.setattr(film.Film, "_astray", lambda self, i, clip: .8)
    monkeypatch.setattr(film.Film, "_tall", lambda self, k, text: "HOW TALL")
    says += ['{"slop": false, "what": ""}'] * 2
    assert f._slop(0, ".pieces")["ok"] and "HOW TALL" not in asked[n][0]                                                # its size was measured: no opinion about it
    n = len(asked)
    f.b["product"] = "rose-bear"                                                                                        # large beside its photo: two mouths on its soles were too small to be seen in the whole picture (12-28)
    f.write("ware-1.png", f._ff("-i", str(tmp_path / "shot1.pieces.mp4"), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"))
    f.write("view.json", json.dumps([{"view": {"things": [{"thing": "rose bear", "box": [.4, .5, .6, .7]}]}}]).encode())
    says += ['{"ok": false, "problem": "skin on a sole"}']
    assert f._slop(0, ".pieces") == {"ok": False, "problem": "skin on a sole"} and len(asked) == n + 1 and asked[-1][1] == 2
    f.b["product"] = None
    f.b["props"][0]["filmed"] = "a bear " + "of many small red roses " * 8 + ", a black ribbon"
    assert "a black ribbon" in f._key(0)                                                                                # written for filming, so not cut: a bear lost its bow (12-28)
    f.b["props"][0].pop("filmed")
    assert "nose" not in f._key(0) and "of roses, round ears" in f._key(0)                                              # a thing named to a video model appears, "no" or not
    f.b["place"] |= {"when": "Noon", "light": "a lamp (from the left), no hard shadow"}
    said = f._key(0)
    assert "lamp" in said.lower() and "Noon" not in said and "(" not in said and "no hard shadow" not in said                                                   # one light, told once, and only what is there


def test_another_corner_of_the_place_has_its_own_picture_and_words(tmp_path, monkeypatch):
    shot = lambda where="": {"size": "wide shot", "action": "x", "seconds": 2, "where": where}                          # noqa: E731
    film.Film.begin(str(tmp_path), crew.read(json.dumps({"cast": [], "place": {"look": "a landing"}, "shots": [shot(), shot("the inside of a lift"), shot("a brown door"), shot("the inside of a lift")]})), True)
    f, told = film.Film(str(tmp_path), {}, FF or "ffmpeg"), []
    monkeypatch.setattr(film.subprocess, "run", lambda *a, **k: (tmp_path / "empty" / "mock1.png").write_bytes(b"x") and type("P", (), {"returncode": 0, "stderr": ""})())
    monkeypatch.setattr(film.Film, "_in_one_go", lambda self: False)
    monkeypatch.setattr("harness.workflows.scene", lambda cfg, picture, words, *a, **k: told.append(words) or "g")
    monkeypatch.setattr(film.Film, "c", type("C", (), {"upload": lambda self, data, name: name})())
    f.run = lambda g: b"png"
    f.write("place.png", b"png")
    assert f._scene(1) == "place.png"                                                                                 # none drawn yet
    f.corners()
    f.corners()
    assert len(told) == 2 and "a brown door" in told[1].lower() and "a landing" not in told[1].lower() and [f._scene(i) for i in range(4)] == ["place.png", "place-2.png", "place-3.png", "place-2.png"]
    assert "a landing" in f._key(0).lower() and "the inside of a lift" in f._key(3).lower() and "a landing" not in f._key(3).lower()


def test_the_video_model_is_told_the_shot_size_the_plan_shows(tmp_path):
    film.Film.begin(str(tmp_path), crew.read(json.dumps({"cast": [{"id": "man", "look": "a man of 38, red hair"}], "place": {"look": "a shop"},
                                                         "shots": [{"size": "medium close-up", "who": ["man"], "action": "he leans in", "seconds": 3}]})), True)
    f = film.Film(str(tmp_path), {}, FF or "ffmpeg")
    plan = lambda head: f.write("view.json", json.dumps([{"people": [{"who": "man", "in": True, "sees": "front", "head": head}]}]).encode())      # noqa: E731
    assert "Medium close-up" in f._key(0)                                                                              # no plan yet
    plan(.14)
    assert "Medium shot" in f._key(0) and "close-up" not in f._key(0).lower()
    plan(.22)
    assert "Medium close-up" in f._key(0)


def test_the_video_model_is_not_told_that_it_rains_outside(tmp_path):
    plan = lambda *sounds: json.dumps({"cast": [], "place": {"look": "a flower shop", "sounds": list(sounds)}, "shots": [{"size": "wide shot", "action": "x", "seconds": 2}]})      # noqa: E731
    film.Film.begin(str(tmp_path / "a"), crew.read(plan("rain on the glass door", "warm bulb hum", "wet street dripping")), True)
    film.Film.begin(str(tmp_path / "b"), crew.read(plan("heavy rain")), True)
    a, b = (film.Film(str(tmp_path / x), {}, FF or "ffmpeg") for x in "ab")
    assert "The sound: warm bulb hum." in a._key(0) and "glass door" not in a._key(0) and "a quiet room" in b._key(0)
    assert crew.bed(a.b) == ["rain on the glass door", "warm bulb hum", "wet street dripping"]                       # the film's own sound keeps it


def test_the_same_place_at_night_is_its_first_picture_with_other_light(tmp_path, monkeypatch):
    night = "night, only the floor lamp at the left is on"
    shot = lambda when="": {"size": "wide shot", "action": "x", "seconds": 2, "when": when}                              # noqa: E731
    film.Film.begin(str(tmp_path), crew.read(json.dumps({"cast": [], "place": {"look": "a living room", "when": "morning", "light": "window light"},
                                                         "shots": [shot(), shot("morning"), shot(night), shot(night)]})), True)
    f, told = film.Film(str(tmp_path), {"flux3": True}, FF or "ffmpeg"), []
    monkeypatch.setattr("harness.workflows.flux3", lambda pictures, words, *a, **k: told.append((pictures, words)) or "g")
    monkeypatch.setattr(film.Film, "c", type("C", (), {"upload": lambda self, data, name: name})())
    f.run = lambda g: b"png"
    f.write("place.png", b"png")
    f.corners()
    assert len(told) == 1 and told[0][0] == ["film-master.png"] and "floor lamp" in told[0][1] and [f._scene(i) for i in range(4)] == ["place.png", "place.png", "place-3.png", "place-3.png"]
    assert "floor lamp" in f._key(3) and "indow light" not in f._key(3) and "indow light" in f._key(0) and "floor lamp" not in f._key(0)


def test_a_corner_is_drawn_beside_the_first_picture_of_the_place_unless_it_is_elsewhere(tmp_path, monkeypatch):
    shot = lambda **k: {"size": "wide shot", "action": "x", "seconds": 2, **k}                                         # noqa: E731
    film.Film.begin(str(tmp_path), crew.read(json.dumps({"cast": [], "place": {"look": "a bus"}, "shots": [shot(), shot(where="the driver's seat"), shot(where="a hospital room", elsewhere=True)]})), True)
    f, told = film.Film(str(tmp_path), {"flux3": True}, FF or "ffmpeg"), []
    monkeypatch.setattr(film.subprocess, "run", lambda *a, **k: (tmp_path / "empty" / "mock1.png").write_bytes(b"x") and type("P", (), {"returncode": 0, "stderr": ""})())
    monkeypatch.setattr(film.Film, "_in_one_go", lambda self: False)
    monkeypatch.setattr("harness.workflows.flux3", lambda pictures, words, *a, **k: told.append((pictures, words)) or "g")
    monkeypatch.setattr("harness.workflows.scene", lambda cfg, picture, words, *a, **k: told.append(([picture], words)) or "g")
    monkeypatch.setattr(film.Film, "c", type("C", (), {"upload": lambda self, data, name: name})())
    f.run = lambda g: b"png"
    f.write("place.png", b"png")
    f.corners()
    assert [len(p) for p, _ in told] == [2, 0] and "driver's seat" in told[0][1] and "same place as in image 2" in told[0][1]
    assert "hospital room" in told[1][1] and "a bus" not in told[1][1].lower()                                             # another place: nothing of the first one


def test_the_empty_place_is_drawn_without_the_thing_the_story_is_about(tmp_path, monkeypatch):
    b = crew.read(json.dumps({"cast": [], "place": {"look": "a landing"}, "set": [{"thing": "steel lift", "w": 1, "h": 2, "d": 1, "x": 0, "z": -2}, {"thing": "rose bear", "w": .2, "h": .25, "d": .2, "x": 0, "z": -1},
                                                                                                   {"thing": "television", "w": 1.1, "h": .6, "d": .1, "x": 0, "z": 1.2}, {"thing": "small TV", "w": .6, "h": .4, "d": .1, "x": 0, "z": -2}],
                              "props": [{"thing": "rose bear", "look": "a bear of roses"}], "shots": [{"size": "wide shot", "action": "x", "seconds": 2}]}))
    film.Film.begin(str(tmp_path), b, True)
    f, told = film.Film(str(tmp_path), {}, FF or "ffmpeg"), []
    monkeypatch.setattr(film.subprocess, "run", lambda *a, **k: (tmp_path / "empty" / "mock1.png").write_bytes(b"x") and type("P", (), {"returncode": 0, "stderr": ""})())
    monkeypatch.setattr(film.Film, "_in_one_go", lambda self: False)
    monkeypatch.setattr(film.Film, "c", type("C", (), {"upload": lambda self, data, name: name})())
    monkeypatch.setattr("harness.workflows.scene", lambda cfg, picture, words, *a, **k: told.append(words) or "g")
    f.run = lambda g: b"png"
    f.place()
    assert "small TV" in told[0] and "television" not in told[0]            # the one in front turns its back to the camera
    assert "steel lift" in told[0] and "rose bear" not in told[0] and "rose bear" not in (tmp_path / "empty" / "set.json").read_text(encoding="utf-8").split('"props"')[0]


def test_the_figures_of_the_plan_wear_their_own_colour_and_never_that_of_the_product(tmp_path):
    f = film.Film.__new__(film.Film)
    f.folder = str(tmp_path)
    f.b = {"cast": [{"id": "boy", "look": "a boy, an orange backpack over a pale blue long-sleeved shirt"}, {"id": "woman", "look": "an old woman in a lilac cardigan"},
                    {"id": "man", "look": "a man in a red jacket"}, {"id": "girl", "look": "a girl with a navy coat"}], "props": [{"thing": "rose bear", "look": "a bear of red roses"}]}
    paints = [c["paint"][0] for c in f._painted()]
    assert paints[:2] == ["blue", "purple"] and "red" not in paints and len(set(paints)) == 4
    assert f._figure("woman") == "blue"                                # no plan on the disk yet, or one drawn before: the old order
    f.write("set.json", json.dumps({**f.b, "cast": f._painted()}).encode())
    assert f._figure("woman") == "purple" and "paint" not in f.b["cast"][0]


def test_the_video_model_gets_every_whole_chart_upright_and_the_close_up_is_of_the_head_only(tmp_path):
    import io

    from PIL import Image
    f = film.Film.__new__(film.Film)
    f.folder, f.size = str(tmp_path), (544, 960)
    chart = Image.new("RGB", (1600, 900), (128, 128, 128))
    chart.paste((255, 0, 0), (0, 0, 704, 900))                         # the close-up
    chart.paste((0, 0, 255), (900, 100, 1100, 800))                    # the front
    chart.save(tmp_path / "cast-boy.png")
    page = Image.open(io.BytesIO(f._page("cast-boy.png")))
    assert page.size == (544, 960) and page.getpixel((272, 200))[0] > 200 and page.getpixel((272, 540)) == (128, 128, 128)
    assert any(page.getpixel((x, 750))[2] > 200 for x in range(0, 544, 8))
    face = crew.sheet_panels("a boy of 9, messy brown hair, an orange backpack over a pale blue shirt, dark grey trousers and black shoes")
    assert "pale blue shirt" in face["plain"] and "trousers" not in face["plain"] and "shoes" not in face["face"] and "black shoes" in face["front"]


def test_the_plan_holds_the_first_steps_and_the_charts_the_rest(monkeypatch):
    """Camera, places and sizes are decided in the first steps. Held to the end a man got the dummy's body (12-27)."""
    from harness import media
    from harness import workflows as wf
    monkeypatch.setattr(media, "available_models", lambda cfg: set(wf.LTX))
    g = wf.ltx_plan(wf.ltx_cast(wf.ltx({}, "m.png", "words", 3, 1152, 2048, hold=0.0, seed=1), ["man.png", "bear.png"], "room.png"), "depth.mp4")
    first, rest = (g[k]["inputs"]["sigmas"].split(", ") for k in ("s1_sigmas", "s3_sigmas"))
    assert first[-1] == rest[0] == "0.909375" and len(first) + len(rest) - 1 == len(wf.LTX_STEPS)
    assert g["s1_guide"]["inputs"]["model"] == ["plan", 0] and g["s3_guide"]["inputs"]["model"] == ["cast", 0]
    assert g["in3"]["inputs"]["pic2"] == ["who1", 0] and g["s3_noise"]["class_type"] == "DisableNoise"
    assert g["out1"]["inputs"]["latent"] == ["s3_split", 0] and g["av2"]["inputs"]["audio_latent"] == ["s3_split", 1]
    assert g["pos"]["inputs"]["text"] == "words" and g["empty"]["inputs"]["width"] % 64 == g["empty"]["inputs"]["height"] % 64 == 0
    for name, x in g.items():                                              # nothing is wired to a node that is not there
        assert all(v[0] in g for v in x["inputs"].values() if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int)), name


def test_a_label_tells_people_apart_in_one_line():
    said = crew.tag("A man of 80, heavy build, round friendly face with deep wrinkles, clear even skin, bald on top, brown cardigan over a checked shirt, dark brown shoes")
    assert said == "A man of 80, bald on top, brown cardigan over a checked shirt, dark brown shoes"
    assert len(crew.tag("a bear, " + ", ".join(["made of many small red roses"] * 20)).split()) <= 34


def test_the_studio_counts_its_own_first_takes(tmp_path):
    f = film.Film.__new__(film.Film)
    f.dir = str(tmp_path)
    f.path = lambda name: str(tmp_path / name)
    f._note(0, 1, ok=True, problem="")
    f._note(1, 1, ok=False, problem="two bears")
    f._note(1, 2, ok=True, problem="")
    f._note(1, 1, ok=False, chosen="the best of them")
    f._note(1, 1, ok=False, closer=True, problem="another face")
    notes = [json.loads(x) for x in (tmp_path / "notes.jsonl").read_text(encoding="utf-8").splitlines()] + [{"shot": 3, "take": 1, "ok": False}]
    t = film.tally(notes)
    assert (t["shots"], t["first"], t["takes"]) == (2, 1, 3)
    assert len(t["why"]) == 1 and t["why"][0].endswith("shot 2: two bears")
    assert t["look"] == ["shot 2, take 1"]                       # it is in the film though nobody passed it


def test_a_song_with_a_hole_in_it_is_made_again(tmp_path, monkeypatch):
    f = film.Film.__new__(film.Film)
    f.folder, f.ffmpeg, f.cfg, f.say, f.b = str(tmp_path), FF, {}, lambda text: None, {"music": "soft piano, 70 bpm", "shots": [{"seconds": 1}, {"seconds": 1}]}
    song = lambda *loud: subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", f"sine=f=300:d=8,volume='{'+'.join(f'between(t,{a},{b})' for a, b in loud)}':eval=frame", "-f", "mp3", "-"],  # noqa: E731
                                        capture_output=True, check=True).stdout
    made = [song((0, 2), (5, 8)), song((0, 7)), song((0, 8))]
    from harness import workflows
    monkeypatch.setattr(workflows, "music", lambda cfg, tags, seconds, bpm: seconds)
    monkeypatch.setattr(film.Film, "run", lambda self, seconds: made.pop(0))
    f.score()
    assert len(made) == 1 and 6.8 < f._plays("music.mp3") < 7.3 and not (tmp_path / "song.mp3").exists()      # the first stopped after 2 s, the second plays past the end
    f.write("whole.mp3", song((0, 8)))
    assert 7.8 < f._plays("whole.mp3") < 8.3                    # a song without any silence was measured as a video, and the film stopped with an error (12-30)
