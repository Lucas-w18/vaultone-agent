"""A reel sent from the phone: taken apart, watched, and turned into a plan of our own."""
import base64
import json
import os

import pytest

from harness import crew, reel
from harness.gateway import studio
from tests.test_gateway import project, server  # noqa: F401  (fixtures)
from tests.test_studio import BRIEF

READ = {"shots": [{"start": 0, "end": 2.4, "assets": {"sheet": "shots/1.jpg"}}, {"start": 2.4, "end": 6, "assets": {"sheet": "shots/2.jpg"}}],
        "speech": {"lines": [{"start": .5, "end": 1.4, "text": "Allo  baby"}]}, "audio": {"music": {"present": True, "tempo_bpm": 84.7}, "beat_synced_edit": True}}
SEEN = {"hook": "a slammed panel", "works": "the pause", "look": "35mm", "light": "low sun", "shots": [
    {"n": 1, "size": "close-up", "angle": "eye level", "move": "push in", "seen": "a man on the phone", "job": "the question"},
    {"n": 2, "size": "wide shot", "angle": "low angle", "move": "static", "seen": "a car turns", "job": "the answer"}]}
MP4 = base64.b64encode(b"\0\0\0\x18ftypmp42" + b"x" * 20_000).decode()


def test_the_question_carries_the_shape_and_not_the_words(tmp_path):
    (tmp_path / "shots").mkdir()
    for n in "12":
        (tmp_path / "shots" / f"{n}.jpg").write_bytes(b"pic")
    f = reel.look(reel.facts(READ), str(tmp_path), lambda q, pics: "Sure. " + json.dumps(SEEN) if len(pics) == 2 else "")
    assert f["bpm"] == 85 and f["on_beat"] and f["shots"][1]["seconds"] == 3.6 and f["said"][0]["text"] == "Allo baby"
    asked = reel.question(f, "a woman and her guitar")
    assert "a woman and her guitar" in asked and "close-up, eye level, push in" in asked and "the answer" in asked and "Shots: 2" in asked
    assert "Allo" not in asked and "Allo" not in reel.sheet(f)


def test_without_eyes_the_measurements_still_stand(tmp_path):
    f = reel.look(reel.facts(READ), str(tmp_path), lambda q, pics: pytest.fail("no pictures to look at"))
    assert "2 shots in 6 s, music at 85" in reel.sheet(f)
    escape = {"shots": [{"start": 0, "end": 1, "assets": {"sheet": "../../secret.jpg"}}]}
    reel.look(reel.facts(escape), str(tmp_path / "in"), lambda q, pics: pytest.fail("left its folder"))
    with pytest.raises(KeyError):
        reel.facts({"shots": []})


def test_a_reel_from_the_phone_comes_back_as_a_plan(server, monkeypatch):
    from harness import paths, previz
    gw = server.gw
    monkeypatch.setattr(gw.studio, "_wake", type("W", (), {"set": lambda self: None})())
    r = server.authed("POST", "/api/studio/reel", {"video": MP4, "idea": "a waitress"})
    assert r.status == 200, r.body
    job = gw.studio.jobs[-1]
    assert job["kind"] == "reel" and os.path.getsize(job["photos"][0]) > 20_000
    assert server.authed("POST", "/api/studio/reel", {"video": base64.b64encode(b"MZ" + b"x" * 20_000).decode()}).status == 400
    monkeypatch.setattr(paths, "find_ffmpeg", lambda cfg=None: "ffmpeg")
    monkeypatch.setattr(previz, "probe", lambda ff, clip: (1080, 1920, 6.0))
    monkeypatch.setattr(reel, "take_apart", lambda video, folder, ff: reel.facts(READ))
    said = ["not a plan", json.dumps(BRIEF)]
    gw.studio._ask = lambda prompt, images: said.pop(0)
    assert gw.studio._make_reel(job) == [] and not said
    assert job["brief"]["title"] == "Night shift" and "2 shots" in job["study"]
    monkeypatch.setattr(previz, "probe", lambda ff, clip: (1080, 1920, 900.0))
    with pytest.raises(studio.StudioError, match="at most 3 minutes"):
        gw.studio._make_reel(job)


def test_a_film_with_music_also_comes_without(tmp_path, monkeypatch):
    from harness import film
    film.Film.begin(str(tmp_path / "f"), crew.read(json.dumps(BRIEF)), True)
    monkeypatch.setattr(film, "length", lambda ff, clip: 4.0)
    monkeypatch.setattr(film.Film, "_sound", lambda self, name, want: None)
    ran = []
    monkeypatch.setattr(film.Film, "_ff", lambda self, *a: ran.append(a))
    f = film.Film(str(tmp_path / "f"), {}, "ffmpeg")
    f.cut()
    assert [os.path.basename(a[-1]) for a in ran] == ["film.mp4"]
    f.write("music.mp3", b"la")
    ran.clear()
    f.cut()
    assert [os.path.basename(a[-1]) for a in ran] == ["film.mp4", "film-nomusic.mp4"]
    assert any("music.mp3" in str(x) for x in ran[0]) and not any("music.mp3" in str(x) for x in ran[1])


STORY = {"title": "The lift", "logline": "x", "hooks": ["Never hold the lift.", "b", "c"], "stake": "the cat, line 2", "why": "w",
         "lines": [{"say": s, "see": "a lift"} for s in ("Never hold the lift.", "She did.", "For a stranger.", "And his box.", "And his other box.", "", "It was the cat.", "Hers.")]}


def test_a_drawn_reel_becomes_a_story_in_its_own_style_and_a_weak_one_goes_back_once():
    f = {"shots": [{"seconds": 2.0, "start": 0, "sheet": ""}] * 9, "said": [], "bpm": 0, "on_beat": False, "made": "simple 3d toy world", "story": {"turn": "at 9 s"}}
    greeting = {**STORY, "lines": [{"say": "Hello everybody, today I want to tell you about a lift", "see": "x"}, *STORY["lines"][1:5]]}
    ideas = json.dumps({"ideas": [{"ending": "e1", "story": "s1", "stop": 9, "wait": 2, "send": 1}, {"ending": "It was her cat.", "story": "s2", "stop": 7, "wait": 7, "send": 8}, {"story": "x"}]})
    asked, answers = [], [ideas, json.dumps(greeting), "```json\n" + json.dumps(STORY) + "\n```"]
    d = reel.write(f, lambda q: asked.append(q) or answers.pop(0), "a lift")
    assert d["lines"][0]["say"] == "Never hold the lift." and not reel.weak(d) and len(reel.weak(greeting)) == 4
    assert "simple 3d toy world" in asked[0] and "All six are about: a lift." in asked[0] and "ending: It was her cat." in asked[1] and "worn-out opening" in asked[2]
    assert any("lesson" in x for x in reel.weak({**STORY, "lines": [*STORY["lines"], {"say": "And he learned to wait.", "see": "x"}]}))
    order = reel.order(d)
    assert "6. SAY: (silence)" in order and "word for word" in order and len(order) < 4000
    with pytest.raises(ValueError):
        reel.script("no idea")


def test_every_drawn_way_of_making_a_video_has_a_style_the_app_knows():
    from harness.gateway import studio
    assert {x for x in reel.MADE.values() if x} <= set(studio.STYLES_CODE) and reel.MADE["filmed"] == ""


def test_a_long_reel_is_watched_to_its_end(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"pic")
    f = {"shots": [{"start": i, "seconds": 1.0, "sheet": "a.jpg"} for i in range(14)], "said": [], "bpm": 0, "on_beat": False}
    f = reel.look(f, str(tmp_path), lambda q, pics: json.dumps({**SEEN, "made": "Simple 3D toy world"}) if len(pics) == 8 else "")
    assert [s["start"] for s in f["shots"]][0::7] == [0, 13] and "14 shots in 14 s" in reel.sheet(f) and reel.length(f) == 14 and f["made"] == "simple 3d toy world"


def test_a_pasted_link_is_found_and_only_video_sites_are_opened():
    assert reel.link("Look at this! https://vm.tiktok.com/ZMabc123/ sent from my phone") == "https://vm.tiktok.com/ZMabc123/"
    assert reel.link("https://www.instagram.com/reel/abc/?igsh=x").startswith("https://www.instagram.com/")
    for bad in ("http://127.0.0.1:8765/x", "https://tiktok.com.evil.example/a", "https://eviltiktok.com/a", "file:///C:/x.mp4", "https://tiktok.com:8080/a", f"https://a{chr(64)}tiktok.com/x", "https://[tiktok.com/x", "no link"):
        assert reel.link(bad) == "", bad


def test_a_link_is_fetched_without_an_account_and_says_why_when_it_cannot(tmp_path, monkeypatch):
    to, ran = str(tmp_path / "100%.mp4"), []
    monkeypatch.setattr(reel.importlib.util, "find_spec", lambda name: True)

    def run(cmd, **k):
        ran.append(cmd)
        return type("P", (), {"stdout": "", "stderr": "ERROR: Log in for access"})()
    monkeypatch.setattr(reel.subprocess, "run", run)
    with pytest.raises(ValueError, match="logged in.*send the file"):
        reel.fetch("https://www.tiktok.com/@a/video/1", to, "ffmpeg")
    assert ran[0][-2:] == ["--", "https://www.tiktok.com/@a/video/1"] and "--no-playlist" in ran[0] and "--ignore-config" in ran[0]
    assert not any("cookies" in x or "username" in x for x in ran[0]) and ran[0][ran[0].index("-o") + 1].endswith("100%%.mp4")


def test_a_link_from_the_phone_is_queued_and_fetched_by_the_worker(server, monkeypatch):
    from harness import paths, previz
    gw = server.gw
    monkeypatch.setattr(gw.studio, "_wake", type("W", (), {"set": lambda self: None})())
    assert server.authed("POST", "/api/studio/reel", {"link": "http://192.168.1.1/a"}).status == 400
    r = server.authed("POST", "/api/studio/reel", {"link": "see https://youtu.be/abc", "idea": "a waitress"})
    assert r.status == 200, r.body
    job, got = gw.studio.jobs[-1], []
    assert job["opts"]["link"] == "https://youtu.be/abc" and not os.path.exists(job["photos"][0])
    monkeypatch.setattr(paths, "find_ffmpeg", lambda cfg=None: "ffmpeg")
    monkeypatch.setattr(reel, "fetch", lambda url, to, ff: got.append(url))
    monkeypatch.setattr(previz, "probe", lambda ff, clip: (1080, 1920, 6.0))
    monkeypatch.setattr(reel, "take_apart", lambda video, folder, ff: reel.facts(READ))
    gw.studio._ask = lambda prompt, images: json.dumps(BRIEF)
    gw.studio._make_reel(job)
    assert got == ["https://youtu.be/abc"] and job["brief"]["title"] == "Night shift"


@pytest.mark.studio_queue
def test_the_worker_hands_a_link_to_the_reel_maker_and_a_failed_one_can_go_again(server, monkeypatch):
    from tests.test_studio import _wait
    met = []

    def fetched(url, to, ff):
        met.append(url)
        raise ValueError("the site did not hand over that video. Save it on your phone and send the file instead")
    monkeypatch.setattr("harness.paths.find_ffmpeg", lambda cfg=None: "ffmpeg")
    monkeypatch.setattr(reel, "fetch", fetched)
    assert server.authed("POST", "/api/studio/reel", {"link": "https://www.tiktok.com/t/abc/", "idea": "a waitress"}).status == 200
    job = _wait(server.gw, "error")
    assert job["error"].startswith("the site did not hand over") and met == ["https://www.tiktok.com/t/abc/"]
    assert server.authed("POST", "/api/studio/again", {"job": job["id"]}).status == 200
    _wait(server.gw, "error")
    assert len(met) == 2


def test_a_real_topic_is_looked_up_first_and_keeps_the_look_of_the_reel(server, monkeypatch, tmp_path):
    from harness import paths, previz
    room, home = server.gw.studio, server.gw.studio.home
    eyes = {"hook": "a question", "made": "paper or collage", "real": "yes", "look": "red and black, torn paper", "shots": []}
    read = reel.facts(READ)
    story = {"title": "Six million pages", "logline": "l", "stake": "s", "lines": [{"say": f"Fact number {i}.", "see": "PAPER"} for i in range(8)]}
    job = {"id": "20261230-000000-abcd", "kind": "reel", "status": "running", "created": 1, "to": "_", "photos": ["x.mp4"], "prompt": "the paper trail", "opts": {}, "videos": []}
    room.jobs.append(job)
    shots = os.path.join(home, "studio", job["id"] + "-reel", "shots")
    os.makedirs(shots)
    for i in range(20):
        with open(os.path.join(shots, f"shot_{i:03}_last.jpg"), "wb") as f:
            f.write(b"x")
    asked, tasks = [], []
    monkeypatch.setattr(paths, "find_ffmpeg", lambda cfg=None: "ffmpeg")
    monkeypatch.setattr(previz, "probe", lambda ff, clip: (1080, 1920, 6.0))
    monkeypatch.setattr(reel, "take_apart", lambda *a: read)
    monkeypatch.setattr(reel, "look", lambda f, folder, ask: {**f, **eyes, "real": True})
    monkeypatch.setattr(room, "_plan", lambda q: asked.append(q) or json.dumps(story))
    monkeypatch.setattr(room, "_agent", lambda ws, task: tasks.append((ws, task)) or "3.5 million pages are public | | https://example.org")
    room._make_reel(job)
    assert "the paper trail" in tasks[0][1] and "3.5 million pages are public" in asked[0] and "small, true, human situation" not in asked[0]
    assert "red and black, torn paper" in job["story"]["order"]
    with pytest.raises(studio.StudioError):
        room._quick_opts("animation", {"like": "nothing"})
    opts = room._quick_opts("animation", {"like": job["id"], "style": "paper cut-out", "seconds": 40})
    with pytest.raises(studio.StudioError):                        # the agent is a stand-in: no video comes
        room._make_animation({"id": "a1", "to": "_", "prompt": job["story"]["order"], "title": "t", "opts": opts})
    folder, task = tasks[1]
    assert "the pictures win" in task and 4 <= len(os.listdir(os.path.join(folder, "reference"))) <= 8


def test_a_product_is_in_the_story_as_itself(server, monkeypatch, tmp_path):
    from PIL import Image

    from harness import placement
    home = server.gw.studio.home
    d = placement.folder(home, "Rose Bear")
    os.makedirs(d)
    Image.new("RGB", (900, 900), "red").save(os.path.join(d, "photo.png"))
    with open(os.path.join(d, "product.json"), "w") as f:
        json.dump({"thing": "rose bear", "look": "a bear of roses", "filmed": "roses all round", "size": [.2, .25, .18], "parts": [[0, .3, 0, .3, .3, .3], [0, .7, 0, .3, .2, "x"], [0, 1]]}, f)
    assert placement.listed(home) == ["rose-bear"] and placement.load(home, "../x") is None
    without = json.loads(json.dumps(BRIEF))
    having = json.loads(json.dumps(BRIEF))
    having["set"] = [*(having.get("set") or []), {"thing": "red rose bear", "x": 0, "z": 0, "w": 2, "h": 2, "d": 2, "y": 1, "colour": "#cc0000"}]
    asked = []
    monkeypatch.setattr(server.gw.studio, "_plan", lambda q: asked.append(q) or json.dumps(having if sum("Take it out" in x for x in asked) > 1 else without))
    b = server.gw.studio.brief({"idea": "a late gift", "product": "rose-bear"})["brief"]
    block = next(x for x in b["set"] if x["thing"] == "rose bear")
    assert (block["w"], block["h"], block["d"]) == (.2, .25, .18) and block["parts"] == [[0, .3, 0, .3, .3, .3]] and crew.read(json.dumps(b))["set"][-1]["parts"] and b["props"][0]["look"] == "a bear of roses" and crew.read(json.dumps(b))["props"][0]["filmed"] == "roses all round" and "Take it out and there is no story" in asked[0]
    assert placement.put(home, b, str(tmp_path)) and Image.open(tmp_path / "prop-1.png").getpixel((5, 5)) == (255, 0, 0)
    assert not placement.put(home, {**b, "product": "gone"}, str(tmp_path))
    assert server.authed("POST", "/api/studio/reel", {"link": "https://youtu.be/abc", "product": "nothing"}).status == 400


def test_a_product_sheet_is_made_of_the_photo_and_says_when_the_back_is_a_guess(tmp_path):
    import io

    from PIL import Image, ImageDraw

    from harness import placement
    from harness.previz import GREY
    home = str(tmp_path)
    d = placement.folder(home, "bear")
    os.makedirs(d)
    im, mask = Image.new("RGB", (400, 400), "white"), Image.new("L", (400, 400), 0)
    for x, c in ((im, (200, 0, 0)), (mask, 255)):
        ImageDraw.Draw(x).rectangle([100, 80, 300, 360], fill=c)
    im.save(os.path.join(d, "photo.png"))
    with open(os.path.join(d, "product.json"), "w") as f:
        f.write('{"thing": "bear", "look": "red", "size": [0.2, 0.25, 0.2]}')
    png, drawn = (lambda x: (b := io.BytesIO(), x.save(b, "PNG"))[0].getvalue()), []

    def run(g):
        if any(n["class_type"] == "RemoveBackground" for n in g.values()):
            return png(mask)
        drawn.append(g)
        return png(im if len(drawn) < 2 else Image.linear_gradient("L").resize((400, 400)))
    with pytest.raises(OSError):
        placement.sheet(home, "bear", lambda g: run(g) if not any(n["class_type"] == "RemoveBackground" for n in g.values()) else b"no picture", lambda b, n: n)
    assert not os.path.exists(os.path.join(d, "sheet.png"))                                   # an empty one was taken for finished ever after
    drawn.clear()
    os.remove(os.path.join(d, "back.guess.png"))
    s = Image.open(placement.sheet(home, "bear", run, lambda b, n: n)).convert("RGB")
    assert s.size == (1536, 864) and s.getpixel((330, 430)) == (200, 0, 0) == s.getpixel((890, 430)) and s.getpixel((690, 5)) == GREY != s.getpixel((1320, 430))
    assert len(drawn) == 2 and os.path.isfile(os.path.join(d, "back.guess.png")) and not os.path.isfile(os.path.join(d, "back.png"))
    placement.sheet(home, "bear", run, lambda b, n: n)
    assert len(drawn) == 2                                                                    # the front once more was thrown away; then made once
    im.save(os.path.join(d, "back.png"))
    os.utime(os.path.join(d, "back.png"), (4e9, 4e9))
    placement.sheet(home, "bear", run, lambda b, n: n)
    assert len(drawn) == 2                                                                    # a real back is never drawn
    b = {"product": "bear", "props": [{"thing": "bear", "look": "red"}]}
    assert placement.put(home, b, home) and Image.open(tmp_path / "ware-1.png").size == (1536, 864) and Image.open(tmp_path / "prop-1.png").size == (400, 400)


def test_a_product_keeps_its_real_size_and_is_never_called_large():
    from harness import placement
    b = {"shots": [{"start": "the rose bear sits large in the big green armchair", "action": "the bear still sits large on the table"}, {"start": "a large window", "seconds": 4}],
         "constant": ["the rose bear stays large in the picture whenever it is there"]}
    placement.true_size(b, "rose bear")
    assert b["shots"][0] == {"start": "the rose bear sits in the big green armchair", "action": "the bear still sits on the table"}
    assert b["shots"][1] == {"start": "a large window", "seconds": 4} and b["constant"] == ["the rose bear stays whenever it is there"]
    assert placement.measure(.25) == "25 cm tall, as tall as a person's head" and placement.measure(1.8) == "180 cm tall"


def test_a_broken_breakdown_is_measured_again(tmp_path, monkeypatch):
    from types import SimpleNamespace
    done = tmp_path / "breakdown.json"
    done.write_text('{"shots":null}')

    def measure(*args, **kw):
        done.write_text(json.dumps(READ), encoding="utf-8")
        return SimpleNamespace(stderr="", stdout="")
    monkeypatch.setattr(reel, "program", lambda: "reader")
    monkeypatch.setattr(reel.subprocess, "run", measure)
    assert reel.take_apart("a.mp4", str(tmp_path), "ffmpeg") == reel.facts(READ)


def test_a_failed_reel_fetch_cannot_count_as_a_finished_download(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    to = tmp_path / "reel.mp4"

    def failed(cmd, **kwargs):
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"partial")
        return SimpleNamespace(stderr="failed", stdout="", returncode=1)
    monkeypatch.setattr(reel.importlib.util, "find_spec", lambda name: True)
    monkeypatch.setattr(reel.subprocess, "run", failed)
    with pytest.raises(ValueError, match="send the file"):
        reel.fetch("https://youtu.be/abc", str(to), "ffmpeg")
    assert not to.exists()
