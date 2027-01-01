"""The phone edit: words on time, nothing hidden, nothing twice, nothing that fits any video."""
import json
import os
import re
import subprocess

import numpy as np
import pytest

from harness import phone_edit as pe
from harness.paths import find_ffmpeg


def film(n=4):
    words, shots, t = [], [], 0.0
    for i in range(n):
        k = len(words)
        for w in (f"Grandpa{i}", "hates", f"bear{i}."):
            words.append([w, round(t, 2), round(t + .4, 2)])
            t += .5
        t += .3
        shots.append({"clip": f"shot{i + 1}", "line": [k, len(words)], "after": .3, "len": 1.7})
    return {"faster": 1.0, "hold": .25, "accent": "#d00", "key": "#fd0", "words": words, "shots": shots}


def plan(n=4):
    return {"idea": "x", "hook": "don't buy this for your grandpa", "shots": [{"n": i + 1, "key": f"bear{i}", "zoom": "hates", "big": "DAY 1" if i == 0 else None,
                                    "thing": {"at": f"bear{i}", "when": "after", "name": f"thing{i}", "what": "a red thing"}} for i in range(n)], "look": "marker", "card": None, "score": None}


def test_the_look_changes_from_video_to_video_and_every_look_is_drawn_and_described():
    e, now = film(), lambda look, used, wish="": " ".join(pe.rules(e, {**calm(), "look": look}, used, wish))
    assert "look" not in now("tape", []) and "look is one of" in now("comic", [])
    assert "take another one" in now("plain", [{"film": "older, before there were looks"}]) and "take another one" in now("tape", [{"look": "tape"}, {"captions": "film"}])
    assert "take another one" not in now("tape", [{"look": "tape"}], "like a police file")      # asked for: then twice in a row is right
    with open(os.path.join(pe.SKILL, "scripts", "edit.html"), encoding="utf-8") as f:
        page = f.read()
    with open(os.path.join(os.path.dirname(pe.__file__), "gateway", "static", "app.html"), encoding="utf-8") as f:
        menu = re.search(r's-cut-look">(.*?)</select>', f.read())[1]
    assert set(re.findall(r'value="(\w+)"', menu)) == set(pe.LOOKS)
    for look in pe.LOOKS:                                # one the page doesn't know would fall back without a word
        assert re.search(rf"\b{look}: {{ ", page) and f"\n- {look}: " in pe.read("looks.md") and (look in ("plain", "karaoke") or f"#hook.{look} " in page) and (look == "plain" or f"#cap.{look} " in page), look


def test_somebody_is_named_once_and_never_on_top_of_something_else():
    ok = {"shot": 2, "at": "bear1", "name": "GERALD", "fact": "won't share his chair"}
    now = lambda spot, **more: " ".join(x for x in pe.rules(film(), {**calm(), "spot": spot, **more}, []) if "spot" in x)  # noqa: E731
    clear = calm()["shots"]
    clear[1]["thing"] = None
    assert now(ok, shots=clear) == "" and "something else" in now(ok) and "not the first" in now({**ok, "shot": 1}) and "a word of its line" in now({**ok, "at": "never"}, shots=clear)
    assert "a card and a spot" in now(ok, shots=clear, card={"kind": "notes", "after": 1, "title": "Reasons", "lines": ["a", "b"]})


def calm(n=4):
    """A plan as the rules want it: the hook, two things, an empty end."""
    p = plan(n)
    p["shots"][0]["thing"] = p["shots"][-1]["thing"] = None
    return p


def test_a_word_heard_differently_stands_between_its_neighbours():
    got = pe.align("He hates it, truly", [["He", 0, .2], ["ate", .3, .5], ["truly", 1, 1.4]], 0, 1.5)
    assert [w[0] for w in got] == ["He", "hates", "it,", "truly"] and got[0][1:] == [0, .2] and got[3][1:] == [1, 1.4]
    assert .2 <= got[1][1] < got[1][2] <= got[2][1] < got[2][2] <= 1
    assert all(a[2] <= b[1] + .001 for a, b in zip(got, got[1:], strict=False))


def test_a_plan_that_can_be_shown_has_no_faults_and_what_cannot_be_shown_is_named():
    e = film()
    assert pe.rules(e, calm(), []) == []
    full = plan()
    full["shots"][1]["big"] = "DAY 1"
    crowded = " ".join(pe.rules(e, full, []))
    assert "4 shots have a thing" in crowded and "last shot stays calm" in crowded and "shot 2 has a big word and a thing" in crowded
    p = calm()
    for o in p["shots"]:
        o["big"] = "DAY 2"
    assert "more than two big words" in " ".join(pe.rules(e, p, []))
    p = plan()
    p["shots"][0]["big"] = "HE HATES"
    p["shots"][1]["thing"]["name"] = "thing0"
    p["shots"][2]["thing"]["at"] = "never said"
    bad = " ".join(pe.rules(e, p, []))
    assert "already says HE HATES" in bad and "used twice" in bad and p["shots"][2]["thing"] is None
    assert pe.rules(e, {"shots": []}, [])[0].startswith("there are 4 shots")


def test_the_last_videos_things_and_cards_do_not_come_back():
    p = plan()
    p["card"] = {"kind": "wanted", "after": 1, "title": "WANTED", "lines": ["a", "b"]}
    used = [{"film": "old", "card": "wanted", "things": ["thing2"]}]
    bad = " ".join(pe.rules(film(), p, used))
    assert "thing2" in bad and "a wanted card was in one of the last videos" in bad
    assert not any("card was" in x for x in pe.rules(film(), p, used + [{"card": "list"}, {"card": None}]))
    p["card"]["after"] = 4
    assert any("not the last" in x for x in pe.rules(film(), p, []))


@pytest.mark.parametrize("card, wrong", [
    ({"kind": "lock", "title": "2:14 AM Tuesday", "lines": ["Mom: you up?", "Mom: I took your seat"]}, ""),
    ({"kind": "lock", "title": "2:14 AM", "lines": ["you up?", "I took your seat"]}, "Sender: message"),
    ({"kind": "search", "title": "is it normal", "lines": ["is it normal to lose to a dog", "is it normal to cry"]}, ""),
    ({"kind": "search", "title": "is it normal", "lines": ["why does my dog sit like a boss", "is it normal"]}, "begins with the title"),
    ({"kind": "receipt", "title": "Pet store", "lines": ["Treats: $4", "TOTAL: my dignity"]}, ""),
    ({"kind": "level", "title": "MY PATIENCE", "lines": ["100", "3%", "critically low"]}, ""),
    ({"kind": "level", "title": "MY PATIENCE", "lines": ["full", "empty"]}, "in percent"),
    ({"kind": "notes", "title": "Reasons", "lines": ["He took my spot", "On purpose"]}, ""),
])
def test_each_new_card_is_checked_for_what_it_needs(card, wrong):
    p = plan()
    p["card"] = {**card, "after": 1}
    said = " ".join(x for x in pe.rules(film(), p, []) if "card" in x or "line" in x or "suggestion" in x)
    assert (wrong in said) if wrong else "card" not in said, said


def test_a_thing_nobody_can_place_is_found():
    e, p = film(), plan()
    order = sorted(range(4), key=lambda i: f"thing{i}"[::-1])
    right = {chr(65 + k): i + 1 for k, i in enumerate(order)}
    assert pe.lost(e, p, lambda q: json.dumps({"lines": right})) == []
    assert pe.lost(e, p, lambda q: json.dumps({"lines": {**right, "B": 0}})) == [(order[1], f"thing{order[1]}")]
    assert pe.lost(e, p, lambda q: "no idea") == []


def test_a_joke_comes_after_its_word_never_with_the_punch_in_and_is_seen_long_enough():
    e, p = film(), plan()
    s, o = e["shots"][0], p["shots"][0]
    assert pe.moment(e, s, o) == pytest.approx(.85)                                 # the shot ends at 1.7: it still stands .85 s
    s["len"] = 5
    assert pe.moment(e, s, o) == pytest.approx(1.6)                                 # its word ends at 1.4
    o["thing"].update(at="hates", when="with")
    assert pe.moment(e, s, o) == pytest.approx(pe.when(e, s, "hates") + .4)         # the camera moves on the same word


def test_the_punch_in_keeps_the_person_and_the_thing_beside_them_in_the_picture():
    m = np.zeros((192, 108), np.uint8)
    m[40:190, 10:50] = 255                                        # somebody on the left
    m[140:190, 50:100] = 255                                      # the bear beside them, near the right edge
    z, x, _ = pe.punch(m, False, True)
    left = min(1 - 1 / z, max(0, x - .5 / z))
    assert z >= 1.1 and left <= 10 / 108 + .01 and left + 1 / z >= 99 / 108 - .01
    m[140:190, 50:100] = 0
    assert pe.punch(m, False, True)[0] == 1.25 and pe.punch(m, False, False)[0] == 1


def test_a_big_word_ends_up_where_nothing_covers_it():
    cover = np.zeros((192, 108), bool)
    cover[40:, 20:90] = True
    b = {"text": "TUESDAY", "x": .5, "y": 900, "size": 300, "at": 0, "to": 1}
    got = pe.free(b, cover, [(1, .5, .5)], 150)
    w, h = .64 * 7 * got["size"], .74 * got["size"]
    x, y = got["x"] * pe.W, got["y"]
    assert w <= pe.W - 80 and y - h >= 149 and not cover[int((y - h) / 10):int(y / 10) + 1, int((x - w / 2) / 10):int((x + w / 2) / 10) + 1].any()
    assert pe.free(b, np.ones((192, 108), bool), [(1, .5, .5)], 150) is None


def test_the_outline_of_a_mask_is_measured_and_an_empty_one_has_none():
    body = np.zeros((192, 108), bool)
    assert pe.outline(body) == ()
    body[48:96, 27:54] = True
    assert pe.outline(body) == (.25, .25, .5, .5)


def test_a_sticker_stays_off_the_person_the_captions_and_the_buttons():
    body = np.zeros((192, 108), bool)
    body[60:, 30:80] = True
    x, y, w = pe.room(body, False)
    box = np.zeros_like(body)
    box[int((y - w * .45) / 10):int((y + w * .45) / 10), int((x - w / 2) / 10):int((x + w / 2) / 10)] = True
    assert (box & body).sum() / box.sum() < .06 and y + w * .45 <= 1270
    assert pe.room(np.ones_like(body), False) is None


def test_the_time_line_follows_the_voice_and_ends_right_after_it():
    e = film(2)
    e["shots"][0].update(key=["bear0"], view=[["hates", 1.2, .5, .4]], pops=[{"prop": "x", "at": "bear0"}])
    e["shots"].insert(1, {"clip": "shot1", "freeze": .1, "seconds": 2.0, "poster": {"kind": "list"}, "sounds": [["thud", .12, .6]]})
    t = pe.timeline(e, lambda c: 99)
    d = t["data"]
    first, card, last = d["shots"]
    assert first["view"][0][0] == pytest.approx(.58) and first["pops"][0]["at"] == pytest.approx(1.08) and first["pops"][0]["to"] == card["at"]
    assert last["at"] - card["at"] == pytest.approx(2) and d["sounds"][0][1] == pytest.approx(card["at"] + .12)
    words = [w for c in d["caps"] for w in c]
    assert [w["word"] for w in words] == [w[0] for w in e["words"]] and [w["word"] for w in words if w["key"]] == ["bear0."]
    assert len(t["voice"]) == 2 and d["seconds"] - words[-1]["at"] < 1.2
    assert 0 < d["said"] - words[-1]["at"] < d["seconds"] - words[-1]["at"]


def test_a_last_picture_that_is_held_keeps_its_music(tmp_path):
    e = pe.Edit(str(tmp_path), str(tmp_path), lambda text: None)
    os.makedirs(e.at(""), exist_ok=True)
    e.ff("-f", "lavfi", "-i", "sine=f=300:d=12", str(tmp_path / "music.mp3"))
    e.ff("-f", "lavfi", "-i", "sine=f=500:d=2", e.at("voice.wav"))
    e.sound({"faster": 1}, {"seconds": 6, "said": 2.0, "shots": [{"at": 0, "pops": []}], "sounds": []}, [(0, 2, 0)])
    bed = np.frombuffer(e.ff("-i", e.at("bed.wav"), "-f", "f32le", "-ac", "1", "-ar", "1000", "-"), np.float32)
    assert abs(bed[4200:4600]).max() > .02 and abs(bed[5980:]).max() < .02                                              # 1.5 s of nothing ended a quiet film (12-30)


def test_the_music_stops_and_dies_away_in_a_room():
    out = pe.ring(np.sin(np.arange(96000) / 20).astype(np.float32).reshape(-1, 2) * .2, 48000, 2)
    loud = [float(np.sqrt((out[int(a * 48000):int(a * 48000) + 4800] ** 2).mean())) for a in (.8, 1.05, 1.5, 1.9)]
    assert len(out) == 96000 and loud[0] > loud[1] > loud[2] > loud[3] > 0 and abs(out[-1]).max() < 1e-4
    long = pe.ring(np.sin(np.arange(96000) / 20).astype(np.float32).reshape(-1, 2) * .2, 48000, 3.5)                       # a last picture held for 2.5 s after the music
    assert len(long) == 168000 and abs(long[48000:60000]).max() > .01 and not long[-24000:].any()


def test_the_reviewer_can_drop_and_change_but_not_say_what_the_narrator_says():
    e = {**film(3), "props": {"cup": "a cup"}}
    e["shots"][0].update(behind=[{"text": "DAY 1", "size": 300}], pops=[{"prop": "cup"}])
    e["shots"].insert(1, {"clip": "shot1", "poster": {}})
    seen = [(0, "behind", "DAY 1"), (0, "pops", "cup"), (1, "poster", "")]
    n = pe.revise(e, seen, [{"n": 1, "do": "change", "to": "hates"}, {"n": 2, "do": "change", "to": "a tin mug", "name": "mug"}, {"n": 3, "do": "drop"}, {"n": 9, "do": "drop"}, {"do": "drop"}])
    assert n == 2 and e["shots"][0]["behind"][0]["text"] == "DAY 1" and e["shots"][0]["pops"][0]["prop"] == "mug" and e["props"]["mug"] == "a tin mug" and len(e["shots"]) == 3


def test_a_new_description_under_an_old_name_is_drawn_again(tmp_path, monkeypatch):
    monkeypatch.setattr(pe, "find_ffmpeg", lambda cfg: "ffmpeg")
    ed = pe.Edit(str(tmp_path / "films" / "bear" / "run"), str(tmp_path))
    for n in ("cup", "blanket"):
        with open(ed.at(f"prop-{n}.webp"), "wb") as f:
            f.write(b"x")
    ed.save("drawn.json", {"cup": "a tin cup", "blanket": "a red blanket", "gone": "a hat"})
    assert ed.undrawn({"cup": "a tin cup", "blanket": "a brown blanket", "gone": "a hat"}) == {"blanket": "a brown blanket", "gone": "a hat"}


def test_what_a_video_used_is_remembered_once_and_the_owners_verdicts_are_read(tmp_path, monkeypatch):
    home = str(tmp_path)
    monkeypatch.setattr(pe, "find_ffmpeg", lambda cfg: "ffmpeg")
    ed = pe.Edit(str(tmp_path / "films" / "bear" / "run"), home)
    d = {"seconds": 20, "score": [], "shots": [{"behind": [{"text": "NO"}], "pops": [{"prop": "mug"}]}, {"behind": [], "pops": [], "poster": {"kind": "list"}}]}
    with open(ed.at("edit.data.js"), "w", encoding="utf-8") as f:
        f.write("const EDIT = " + json.dumps(d) + ";")
    ed.remember()
    ed.remember()
    assert [(r["film"], r["hook"], r["card"], r["things"]) for r in pe.remembered(home)] == [("bear", "NO", "list", ["mug"])]
    assert "counts more" not in pe.taste(home)
    (tmp_path / "taste.md").write_text("- fewer posters", encoding="utf-8")
    assert pe.taste(home).endswith("- fewer posters")


def test_a_symbol_that_fits_every_video_is_refused_and_words_on_a_thing_are_short():
    p = plan()
    p["shots"][1]["thing"].update(name="Ban", what="a red sign")
    p["shots"][2]["thing"]["says"] = "RESERVED FOR THE BEAR"
    bad = " ".join(pe.rules(film(), p, []))
    assert "ban: a symbol that fits every video" in bad and "too long to read" in bad
    assert pe.object_of({"what": "a brass table sign.", "says": "RESERVED"}) == 'a brass table sign, on it in large clear letters only the words "RESERVED"'
    assert pe.object_of({"what": "a brown mug"}).endswith("nothing written on it")


def test_the_best_whole_picture_is_taken_and_a_thing_with_none_is_left_out(tmp_path, monkeypatch):
    from contextlib import nullcontext

    from PIL import Image
    monkeypatch.setattr(pe, "find_ffmpeg", lambda cfg: "ffmpeg")
    ed = pe.Edit(str(tmp_path / "films" / "bear" / "run"), str(tmp_path))
    monkeypatch.setattr(ed, "turn", lambda doing: nullcontext())
    monkeypatch.setattr(pe.media, "unload_llms", lambda: None)
    for n in ("mug", "sign"):
        for k in range(3):
            Image.new("RGBA", (40 + k, 40), (9, 9, 9, 255)).save(ed.at(f"try-{n}-{k + 1}.webp"))
    seen = iter(['{"name": "a cup"}', '{"why": "", "same": true}'])

    def see(m, q, pics, **k):
        if len(pics) < 3:
            return next(seen)
        return '{"seen": [], "good": [3, 1]}' if "a mug" in q else '{"seen": ["half is missing"], "good": []}'
    monkeypatch.setattr(pe.media, "see", see)
    assert ed.choose({"mug": "a mug", "sign": "a sign"}) == ["sign"]
    assert Image.open(ed.at("prop-mug.webp")).width == 42 and ed.drawn() == {"mug": "a mug"} and not ed.has("prop-sign.webp")
    seen = iter(['{"name": "a red egg"}', '{"why": "no dial", "same": false}', '{"name": "unclear"}', '{"same": false}'])                       # told what it should be, the model had passed an egg timer without a dial
    asked = []
    monkeypatch.setattr(pe.media, "see", lambda m, q, pics, **k: asked.append(q) or ('{"good": [1, 2]}' if len(pics) == 3 else next(seen)))
    assert ed.choose({"mug": "an egg timer"}) == ["mug"] and "egg timer" not in asked[1] and '"a red egg"' in asked[2]

    def hangs(m, q, pics, **k):
        raise pe.httpx.ReadTimeout("timed out")
    monkeypatch.setattr(pe.media, "see", hangs)
    assert ed.choose({"mug": "a mug"}) == ["mug"]                                      # left out, and the edit goes on


def test_a_thing_finds_a_place_on_the_chest_of_somebody_who_fills_the_picture():
    body = np.zeros((192, 108), bool)
    body[14:80, 30:80] = True                 # the head
    body[76:, 2:106] = True                   # the shoulders and all below
    assert pe.room(body, False) is None
    x, y, w = pe.room(pe.head(body), False)
    assert y - w * .45 >= 800 and y + w * .45 <= 1260                  # under the chin, over the caption


def test_no_module_gives_one_name_to_two_things():
    """Two prompts called BLIND: the second took the first one's place, and the picture check asked about story lines for a day."""
    import ast
    import glob
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    twice = []
    for p in glob.glob(os.path.join(root, "harness", "**", "*.py"), recursive=True):
        if os.sep + "tasks" + os.sep in p:
            continue
        with open(p, encoding="utf-8") as f:
            names = [t.id for n in ast.parse(f.read()).body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name) and t.id.isupper()]
        twice += [f"{os.path.basename(p)}: {x}" for x in {x for x in names if names.count(x) > 1}]
    assert twice == []


def test_a_big_word_is_as_wide_as_its_letters():
    assert .7 < pe.wide("HONORED") / 7 < .85 and pe.wide("HILL") / 4 < .6
    lay = pe.free({"text": "HONORED", "x": .5, "y": 420, "size": 214}, np.zeros((192, 108), bool), [(1.236, .388, .318)], 150)
    assert lay["x"] * pe.W + pe.wide("HONORED") * lay["size"] / 2 < pe.W / 1.236 - 30      # the camera stands at the left edge


def test_a_big_word_on_a_bright_window_is_not_white():
    b = {"text": "ON DUTY", "x": .5, "y": 420, "size": 214}
    room = np.full((1920, 1080), 90, np.uint8)
    assert not pe.pale(room, b)
    room[200:700, 420:] = 230                                              # a window behind most of the word
    assert pe.pale(room, b) and not pe.pale(room, {**b, "y": 1200})


def test_the_hook_stands_alone_in_shot_1_off_the_face_and_adds_to_the_voice():
    e, p = film(), calm()
    assert pe.rules(e, p, []) == [] and p["shots"][0]["big"] is None
    for wrong in ("", "no", "a hook with far too many words for anybody to read it in time", "Grandpa0 hates bear0"):
        assert "hook" in " ".join(pe.rules(e, {**calm(), "hook": wrong}, []))
    low, close, nobody = (np.zeros((192, 108), bool) for _ in range(3))
    low[70:190, 35:75] = close[25:190, 20:90] = True
    assert pe.over(low) == pe.over(nobody) == 190 and pe.over(close) == 150          # a face that fills the picture: over the hair, not on the mouth
    wide = np.zeros((192, 108), bool)
    wide[35:, 24:88] = True
    wide[110:] = True
    assert pe.over(wide, "never tell your mom what you got your girlfriend") in range(150, 261)       # not on his mouth
    talk = {**calm(), "hook": ' "Babe, stop buying childish stuff!" \n\n  Me: 🥹 '}
    assert "hook" not in " ".join(pe.rules(e, talk, [])) and talk["hook"] == '"Babe, stop buying childish stuff!"\nMe: 🥹'
    slash = {**calm(), "hook": '"It\'s just a teddy bear" / "Me: 😐'}
    assert "hook" not in " ".join(pe.rules(e, slash, [])) and slash["hook"] == '"It\'s just a teddy bear"\nMe: 😐'
    assert "hook" in " ".join(pe.rules(e, {**calm(), "hook": "a b c\nd e f\ng h i"}, []))
    e["shots"][0]["hook"] = {"text": "x", "y": 190, "to": 2.8}
    assert pe.timeline(e, lambda clip: 48)["data"]["shots"][0]["hook"]["to"] == 2.8


def test_a_story_that_jumps_in_time_shows_the_day_or_the_clock_in_every_shot_or_in_none():
    e, p = film(), calm()
    for o, at in zip(p["shots"], ("Monday", "TUESDAY", "2:14 am", "2:14 AM"), strict=True):
        o["stamp"] = at
    assert pe.rules(e, p, []) == [] and [o["stamp"] for o in p["shots"]] == ["MONDAY", "TUESDAY", "2:14 AM", "2:14 AM"]
    e["shots"][2]["stamp"] = "2:14 AM"
    assert [s.get("stamp") for s in pe.timeline(e, lambda clip: 48)["data"]["shots"]] == [None, None, "2:14 AM", None]
    for wrong in (["MONDAY"] * 4, ["MONDAY", "LATER", "DAY 2", "DAY 3"], ["MONDAY", None, "TUESDAY", "TUESDAY"]):
        for o, at in zip(p["shots"], wrong, strict=True):
            o["stamp"] = at
        pe.rules(e, p, [])
        assert not any(o["stamp"] for o in p["shots"])


@pytest.mark.skipif(not find_ffmpeg(), reason="no ffmpeg")
def test_what_somebody_says_in_the_picture_is_in_the_edit_at_its_place(tmp_path, monkeypatch):
    run, ff = tmp_path / "film" / "run", find_ffmpeg()
    run.mkdir(parents=True)
    tone = ["-f", "lavfi", "-i", "sine=300:d=3"]
    subprocess.run([ff, "-v", "error", *tone, str(run / "voice.wav")], check=True)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x96:r=24:d=3", *tone, "-shortest", str(run / "shot2.mp4")], check=True)
    (run / "brief.json").write_text(json.dumps({"brief": {"shots": [{"say": "She loves it."}, {"line": "I hate it."}, {"say": "The end."}]}}))
    (run / "voice.json").write_text(json.dumps({"lines": ["She loves it.", "The end."], "shots": [0, 2], "spans": [[0, 1], [1.5, 2.5]]}))
    heard = {"voice.wav": [["She", .1, .3], ["loves", .3, .6], ["it", .6, .9], ["The", 1.6, 1.8], ["end", 1.8, 2.2]], "shot2.wav": [["I", 1, 1.2], ["hate", 1.2, 1.6], ["it", 1.6, 2]]}
    real = subprocess.run
    monkeypatch.setattr(pe.subprocess, "run", lambda a, **k: type("P", (), {"stdout": json.dumps(heard[os.path.basename(a[-1])])})() if pe.HEAR in a else real(a, **k))
    monkeypatch.setattr("harness.hear._paths", lambda cfg: ("python", "models"))
    monkeypatch.setattr(pe.media, "config", lambda home: {})
    edit = pe.Edit(str(run), str(tmp_path))
    edit.ffmpeg = ff
    edit.start()
    e = edit.load("start.json")
    assert [s["clip"] for s in e["shots"]] == ["shot1", "said2", "shot3"] and "(says it into the camera) I hate it." in pe.lines(e)
    assert [w[0] for w in e["words"]] == ["She", "loves", "it.", "I", "hate", "it.", "The", "end."] and all(a[2] <= b[1] for a, b in zip(e["words"], e["words"][1:], strict=False))
    assert (run / "said2.mp4").is_file() and e["shots"][1]["after"] == .55                                              # the long pause stands before the last line


def test_a_first_word_starts_with_its_sound_and_not_with_the_silence_before_it():
    import numpy as np
    sound = np.concatenate([np.full(17000, .0002), np.sin(np.arange(8000) / 8) * .3]).astype(np.float32)
    assert 1.65 <= pe.begins(sound, 10000, 0, 2.2) <= 1.7 and pe.begins(sound[17000:], 10000, 0, .5) == 0


def test_a_chat_is_a_few_short_messages_with_a_side_each():
    p = calm()
    p["card"] = {"kind": "chat", "title": "Roberto", "after": 2, "lines": ["> Can I sit down?", "< No."]}
    assert pe.rules(film(), p, []) == []
    p["card"]["lines"] = ["Can I sit down?", "< No."]
    assert "begins with < or >" in pe.rules(film(), p, [])[0]


def test_the_product_stays_whole_when_the_camera_punches_in_and_no_hook_lies_on_it():
    m = np.zeros((192, 108), np.uint8)
    m[35:70, 20:45] = 255                                         # the head
    m[70:190, 0:70] = 255                                         # an arm at the edge
    bear = (.7, .59, .96, .77)
    z, x, _ = pe.punch(m, False, True, bear)
    left = min(1 - 1 / z, max(0, x - .5 / z))
    assert z > 1.1 and left <= 20 / 108 and left + 1 / z >= .96
    low = (.1, .62, .4, .9)                                       # a bear at the bottom keeps its feet, and the head stays in
    z, _, y = pe.punch(m, False, True, low)
    top = min(1 - 1 / z, max(0, y - .5 / z))
    assert z > 1.1 and top <= 35 / 192 and top + 1 / z >= .9
    body = m > 128
    y = pe.over(body, "don't send this to your girlfriend", bear)
    assert not pe.head(body)[y // 10 - 1:y // 10 + 20, 8:100].any() and y + 194 <= .59 * 1920


def test_the_plan_says_where_the_product_is_when_its_colour_cannot(tmp_path):
    """A red bear in a room with a red wall was not found, and four zooms cut it in half (12-28)."""
    from PIL import Image
    red, grey = Image.new("RGB", (90, 160), "#c01020"), Image.new("RGB", (90, 160), "#808080")
    red.save(tmp_path / "ware-1.png")
    red.save(tmp_path / "place.png")
    (tmp_path / "brief.json").write_text(json.dumps({"brief": {"props": [{"thing": "rose bear"}]}}))
    (tmp_path / "view.json").write_text(json.dumps([{"view": {"things": [{"thing": "sofa"}]}}, {"view": {"things": [{"thing": "rose bear", "box": [.6, .5, .8, .7]}]}}]))
    e = pe.Edit.__new__(pe.Edit)
    e.run = str(tmp_path)
    assert e.product(red, "shot2") == (.6, .5, .8, .7) and e.product(red, "said1") == ()
    grey.save(tmp_path / "place.png")
    assert e.product(grey, "shot2") == ()                    # the colour can tell: it is not in this picture


def test_a_caption_that_would_run_out_of_the_picture_is_two():
    """"Rating my boyfriend's" stood on one line and its last letter was cut off."""
    ws = [["Rating", 0, .4], ["my", .4, .6], ["boyfriend's", .6, 1.1], ["gifts.", 1.1, 1.5], ["Not", 2, 2.2], ["for", 2.2, 2.4], ["me.", 2.4, 2.6]]
    e = {"faster": 1, "accent": "", "key": "", "words": ws, "shots": [{"clip": "a", "line": [0, 7]}]}
    caps = pe.timeline(e, lambda c: 99)["data"]["caps"]
    assert [" ".join(w["word"] for w in c) for c in caps] == ["Rating my", "boyfriend's gifts.", "Not for me."]
    assert caps[0][-1]["to"] == caps[1][0]["at"]


def test_a_picture_whose_saving_was_cut_off_is_not_taken_for_a_finished_one(tmp_path):
    from PIL import Image

    class Cut(Image.Image):
        def save(self, path, *a, **k):
            with open(path, "wb") as f:
                f.write(b"half")
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        pe.whole(Cut(), str(tmp_path / "c001.webp"), 92)
    assert not (tmp_path / "c001.webp").exists()
    pe.whole(Image.new("RGBA", (4, 4)), str(tmp_path / "c001.webp"), 92)
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".webp"] == ["c001.webp"]


def test_an_answer_of_another_form_is_asked_for_again_and_what_cannot_be_drawn_is_not_kept(tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(pe, "remembered", lambda home: [])
    monkeypatch.setattr(pe, "lost", lambda *a: [])
    f = pe.Edit.__new__(pe.Edit)
    f.home, f.name, f.run, f.dir, f.say = str(tmp_path), "x", str(tmp_path), str(tmp_path), lambda text: None
    kept = {}
    for name, do in (("started", film), ("picture", lambda *a: Image.new("RGB", (9, 16))), ("save", lambda name, d: kept.update({name: d}))):
        monkeypatch.setattr(f, name, do)
    good, odd, half = calm(), {**calm(), "card": "none"}, {**calm(), "card": {"kind": "chat", "title": "x"}, "spot": "none", "score": {"points": [["a", "b", "c", "d"]]}}
    for answers, asked in (([odd, good], 3), ([half] * 4, 5)):        # the first question is the one for the joke
        left = ["no joke", *map(json.dumps, answers)]
        monkeypatch.setattr(pe.media, "see", lambda *a, left=left, **k: left.pop(0))
        p = f.plan()
        assert len(left) == 1 + len(answers) - asked and p["card"] is None and not p.get("spot") and not p.get("score") and kept["plan.json"] == p


@pytest.mark.parametrize("cut", [False, True])
def test_interrupted_edit_save_keeps_the_previous_plan(tmp_path, monkeypatch, cut):
    from harness import clip_edit
    monkeypatch.setattr(pe.media, "config", lambda home: {})
    e = clip_edit.Cut(str(tmp_path), str(tmp_path), "a wish", []) if cut else pe.Edit(str(tmp_path), str(tmp_path))
    e.save("edit.json", {"shots": ["first"]})

    class Interrupted(list):
        def __iter__(self):
            raise OSError("interrupted")

    with pytest.raises(OSError):
        e.save("edit.json", {"shots": Interrupted(["new"])})
    assert e.load("edit.json") == {"shots": ["first"]}
