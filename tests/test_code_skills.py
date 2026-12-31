"""The scripts of the code-video and web-games skills, run on small pages in a real browser."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[1] / "harness" / "builtin_skills"
GAME = """<!doctype html><title>t</title><style>body{margin:0;background:#123}</style><canvas id=c width=1280 height=720></canvas>
<script>const x=c.getContext("2d");window.game={state:{score:0,over:false}};let px=100,right=false;
onkeydown=e=>{if(e.code=="ArrowRight")right=true};onkeyup=e=>{right=false};
(function f(){if(right){px+=9;game.state.score=px}x.fillStyle="#123";x.fillRect(0,0,1280,720);x.fillStyle="#fc3";
x.fillRect(px,300,120,120);requestAnimationFrame(f)})()</script>"""
SCENE = """<!doctype html><style>body{margin:0;background:#123;color:#fff;font:60px sans-serif}</style><div id=d>Hello</div>
<script>window.DURATION=1;window.seek=t=>{d.style.transform=`translateX(${t*200}px)`}</script>"""


@pytest.fixture(autouse=True)
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("local Chromium unavailable")


def _run(skill, script, *args):
    p = subprocess.run([sys.executable, str(SKILLS / skill / "scripts" / script), *map(str, args)], capture_output=True, text=True,
                       timeout=120)
    return p.returncode, p.stdout + p.stderr


def test_a_game_that_works_is_played_and_its_state_reported(tmp_path):
    (tmp_path / "index.html").write_text(GAME)
    code, said = _run("web-games", "play.py", tmp_path / "index.html", tmp_path / "s.jpg", "--seconds", 3, "--keys", "ArrowRight@0.5:1.5")
    assert code == 0 and "'over': False" in said and "'score': 0" not in said, said
    assert (tmp_path / "s.jpg").stat().st_size > 1000


def test_a_broken_game_is_told_what_a_player_would_see(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><script src=gone.js></script><script src=https://x.test/a.js></script>"
                                         "<script>nothere()</script>")
    code, said = _run("web-games", "play.py", tmp_path / "index.html", tmp_path / "s.jpg", "--seconds", 2)
    assert code == 1
    for part in ("missing file: gone.js", "loads from the internet", "nothere is not defined", "blank", "nothing changes", "state"):
        assert part in said, said


def test_a_scene_is_drawn_at_exact_moments_and_cut_off_text_is_found(tmp_path):
    (tmp_path / "a.html").write_text(SCENE)
    code, said = _run("code-video", "render.py", tmp_path / "a.html", tmp_path / "a.jpg", "--sheet", 4, "--size", "640x360")
    assert code == 0 and "no problems found" in said, said
    (tmp_path / "b.html").write_text(SCENE.replace("t*200", "t*-400"))
    code, said = _run("code-video", "render.py", tmp_path / "b.html", tmp_path / "b.jpg", "--sheet", 4, "--size", "640x360")
    assert code == 1 and "text cut off: 'Hello'" in said, said


def test_a_narrator_gives_the_times_the_pictures_hang_on(tmp_path, monkeypatch):
    from harness import ads
    from harness.models.types import ToolCall
    from harness.tools import Dispatcher

    def speak(tools, lines, path, voice=""):
        with open(path, "wb") as f:
            f.write(b"RIFF" + voice.encode())
        return [(i * 2.0, i * 2.0 + 1.5) for i in range(len(lines))]
    monkeypatch.setattr(ads, "speak", speak)
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1}, ads={"ffmpeg": "f"}, allowed_tools=("generate_voice",))
    r = d.execute(ToolCall("generate_voice", {"lines": ["You would not  feel it.", " ", "Not at first."], "voice": "a calm man"}))
    assert "2.00 to 3.50 s: Not at first." in r.content and "0.00 to 1.50 s: You would not feel it." in r.content
    assert next((tmp_path / "media").glob("*.wav")).read_bytes() == b"RIFFa calm man"
    assert d.execute(ToolCall("generate_voice", {"lines": [" "]})).is_error


def test_a_toy_town_story_becomes_a_timed_page_with_sound_on_the_steps(tmp_path):
    import json
    import wave
    np = pytest.importorskip("numpy")

    def wav(path, x):
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 48000, 0, "NONE", ""))
            w.writeframes((x * 32000).astype(np.int16).tobytes())
    wav(tmp_path / "voice.wav", np.sin(np.arange(96000) * .03) * .5)
    wav(tmp_path / "step.wav", np.r_[np.zeros(4800), np.ones(200), np.zeros(4800)])
    me = [{"who": "me", "at": [0, 0, 2, 0], "face": 90, "do": "run"}]
    cam = [[0, 1.4, 5], [0, 1, 0], 35, "push"]
    (tmp_path / "story.json").write_text(json.dumps({"cast": {"me": {"hat": "#e2574c"}}, "steps": "step.wav", "shots": [
        {"say": "In this town, nobody runs.", "place": "street", "on": [{**me[0], "do": "idle"}], "cam": cam},
        {"huss": 3, "place": "street", "on": me, "cam": cam, "sounds": [["gone.wav", 0, 1]]}]}))
    kit = SKILLS / "code-video" / "scripts"
    run = lambda *a: subprocess.run([sys.executable, str(kit / "toytown.py"), "story.json", *a], cwd=tmp_path, capture_output=True, text=True)   # noqa: E731
    assert json.loads(run("--lines").stdout) == ["In this town, nobody runs."]
    assert "1 spoken shots but 2 times" in run("voice.wav", "0-1,1-2").stderr
    r = run("voice.wav", "0.0-1.9")
    assert "2 shots, 8 captions" in r.stdout and "no sound file gone.wav" in r.stdout, r.stdout + r.stderr
    code, said = _run("code-video", "render.py", tmp_path / "toytown.html", tmp_path / "s.jpg", "--sheet", 4, "--size", "360x640")
    assert code == 0 and "no problems found" in said, said


def test_the_host_show_follows_the_voice(tmp_path):
    import json
    import wave
    np = pytest.importorskip("numpy")
    kit = SKILLS / "code-video" / "scripts"
    story = json.loads((kit / "hostshow.example.json").read_text(encoding="utf-8"))
    lines = [s["say"] for s in story["shots"] if s.get("say")]
    with wave.open(str(tmp_path / "voice.wav"), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes((np.sin(np.arange(48000 * len(lines)) * .03) * (np.arange(48000 * len(lines)) % 9600 < 4800) * 9000).astype(np.int16).tobytes())
    (tmp_path / "story.json").write_text(json.dumps(story))
    spans = ",".join(f"{i}.0-{i}.9" for i in range(len(lines)))
    r = subprocess.run([sys.executable, str(kit / "toytown.py"), "story.json", "voice.wav", spans], cwd=tmp_path, capture_output=True, text=True)
    assert "render.py hostshow.html" in r.stdout, r.stdout + r.stderr
    mouth = json.loads((tmp_path / "story.js").read_text(encoding="utf-8")[len("const STORY="):-1])["mouth"]
    assert min(mouth) == 0 and max(mouth) > .8
    code, said = _run("code-video", "render.py", tmp_path / "hostshow.html", tmp_path / "s.jpg", "--sheet", 6, "--size", "540x960")
    assert code == 0 and "no problems found" in said, said


def test_the_mock_up_camera_finds_everybody_it_should_see(tmp_path):
    import json

    from harness import crew
    who = [{"who": "a", "x": -.3, "z": -.9, "face": 0}, {"who": "b", "x": .4, "z": .9, "y": .3, "face": 180, "pose": "sit"}]
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}, {"id": "b", "look": "y"}], "place": {"look": "a bar"},
                              "set": [{"thing": "counter", "w": 5, "h": 1.05, "d": .7}, {"thing": "wall", "z": -2.2, "w": 9, "h": 3, "d": .15}],
                              "shots": [{"size": z, "angle": g, "who": w, "focus": (w or [""])[0], "action": "x", "marks": who, "move": "arc 180", "seconds": 2} for z, g, w in (
                                  ("wide shot", "eye level", ["a", "b"]), ("medium shot", "over the shoulder", ["a", "b"]),
                                  ("close-up", "eye level", ["b"]), ("wide shot", "overhead", ["a"]), ("wide shot", "eye level", []))]}))
    (tmp_path / "b.json").write_text(json.dumps(b))
    code, said = _run("code-video", "mockup.py", tmp_path / "b.json", tmp_path, "--size", "640x360")
    assert code == 0, said
    shots = json.loads(said.strip().splitlines()[-1])
    assert all(next(p for p in s["people"] if p["who"] == x["marks"][0]["who"])["in"] for s, x in zip(shots, b["shots"], strict=True) if x["marks"]), shots
    assert all(p["in"] for p in shots[1]["people"]) and (tmp_path / "mock5.png").is_file() and (tmp_path / "mock1.mp4").stat().st_size > 5000 and (tmp_path / "outside5.mp4").stat().st_size > 5000


def test_the_camera_stays_on_one_side_and_faces_look_past_it_at_each_other(tmp_path):
    """Two people across a counter, each alone in a close-up, over both shoulders and from the side; then a picture of hands."""
    import json
    import math

    from harness import crew
    a, b = {"who": "a", "x": -.3, "z": -.85, "face": 15}, {"who": "b", "x": .4, "z": .8, "y": .3, "face": 180, "pose": "sit"}
    shots = [("close-up", "eye level", ["b"], ""), ("close-up", "eye level", ["a"], ""), ("medium shot", "over the shoulder", ["a", "b"], "a"),
             ("medium shot", "over the shoulder", ["a", "b"], "b"), ("medium shot", "side view", ["a", "b"], ""), ("extreme close-up", "eye level", ["a"], "hands")]
    brief = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}, {"id": "b", "look": "y"}], "place": {"look": "a bar"}, "shots": [
        {"size": "wide shot", "who": ["a", "b"], "action": "x", "marks": [a, b], "seconds": 2},
        *({"size": z, "angle": g, "who": w, "focus": f, "action": "x", "seconds": 2} for z, g, w, f in shots)]}))
    (tmp_path / "b.json").write_text(json.dumps(brief))
    for size in ("640x360", "360x640"):
        code, said = _run("code-video", "mockup.py", tmp_path / "b.json", tmp_path, "--size", size, "--still")
        assert code == 0, said
        view = json.loads(said.strip().splitlines()[-1])
        at = [(s["camera"]["at"][0], s["camera"]["at"][2]) for s in view]
        side = [(b["x"] - a["x"]) * (z - a["z"]) - (b["z"] - a["z"]) * (x - a["x"]) for x, z in at]
        assert all(v > 0 for v in side[:6]), side
        for n, m in ((1, b), (2, a)):                    # a close-up: 1.2 m away, seen a little from the side, b looking one way and a the other
            assert math.dist(at[n], (m["x"], m["z"])) > 1 and view[n]["camera"]["lens"] > 45
        assert [view[n]["people"][0]["sees"].split()[-1] for n in (1, 2)] == ["left", "right"]
        assert not view[6]["people"][0]["in"]            # the picture of hands has no face


def _set_brief():
    """Two people in a diner; every camera move once, over every size and angle, one picture of hands, one of nobody."""
    import json

    from harness import crew
    m, r = {"who": "a", "x": -.2, "z": -.85, "face": 10}, {"who": "b", "x": .6, "z": .85, "y": .3, "face": 180, "pose": "sit"}
    marks = [[m], [{**m, "to": {"x": -1.6, "face": -90}}, r], [m, {**r, "to": {"pose": "stand", "y": 0}}], [r]]
    shots = [{"size": crew.SIZES[i * 5 % 6], "angle": crew.ANGLES[i % 7], "move": v, "who": [x["who"] for x in marks[i % 4]], "marks": marks[i % 4], "seconds": 2,
              "action": "her hands open" if i == 5 else "x"} for i, v in enumerate(crew.MOVES)]
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}, {"id": "b", "look": "y"}], "place": {"look": "a diner"}, "camera": {"lens": "35mm"}, "set": [
        {"thing": "back wall", "z": -2.6, "w": 8, "h": 3, "d": .15, "colour": "#5b6d74"}, {"thing": "counter", "w": 4, "h": 1.05, "d": .7, "colour": "#b5452f"},
        {"thing": "stool", "x": .6, "z": .85, "w": .4, "h": .75, "d": .4, "round": True}, {"thing": "lamp", "w": .4, "h": .3, "d": .4, "y": 2.2, "colour": "#f0c96a"}],
        "shots": [*shots, {"size": "wide shot", "action": "nobody"}]}))
    for s, v in zip(b["shots"], [*crew.MOVES, "static"], strict=True):
        s["move"] = v                                    # as asked: the editor's rules about moves in a row are not the matter here
    return b


def test_a_camera_placed_by_hand_is_obeyed(tmp_path):
    from playwright.sync_api import sync_playwright
    b = _set_brief()
    here = {"at": [2, 1.5, 3], "aim": [0, 1.4, -.8]}
    b["shots"] = [{**b["shots"][0], "move": "static", "lens": 50, "camera": here}, {**b["shots"][0], "camera": {**here, "to": {"at": [-3, 2, 2], "aim": [0, 1.2, -.8]}}},
                  {**b["shots"][0], "move": "crane down", "camera": here}, {**b["shots"][0], "move": "push in", "camera": here}]
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--allow-file-access-from-files", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 320, "height": 180})
        page.goto((SKILLS / "code-video" / "scripts" / "mockup.html").as_uri())
        page.wait_for_function("window.ready", timeout=30000)
        way = page.evaluate("""async b => { const {board, filmset} = await import('./filmset.js'), set = filmset(board({}), 320, 180);
            return b.shots.map((s, n) => { const f = set(b, n); return {lens: f.said.camera.lens, way: [0, .5, 1].map(k => f.move(k)[0].toArray()), called: f.called(...f.move(0))} }) }""", b)
        browser.close()
    near = lambda a, c: all(abs(x - y) < .01 for x, y in zip(a, c, strict=True))         # noqa: E731
    assert way[0]["lens"] == 50 and all(near(at, here["at"]) for at in way[0]["way"])
    assert all(near(w["way"][0], here["at"]) for w in way) and near(way[1]["way"][2], [-3, 2, 2])          # each starts where it was put, also a move that comes from above
    middle = way[1]["way"][1]
    assert (middle[0] ** 2 + (middle[2] + .8) ** 2) ** .5 > 3.8                          # round the person, not through the middle
    assert way[2]["way"][2][1] < 1.5 and way[3]["way"][2][2] < 3 and way[0]["called"]["angle"] == "eye level"


@pytest.mark.parametrize("page", ["embroidery.html"])
def test_the_painted_looks_draw(tmp_path, page):
    import shutil
    for f in (page, "three.module.js", "three.core.js"):
        shutil.copy(SKILLS / "code-video" / "scripts" / f, tmp_path / f)
    code, said = _run("code-video", "render.py", tmp_path / page, tmp_path / "s.jpg", "--sheet", 3, "--size", "360x640")
    assert code == 0 and "no problems found" in said and (tmp_path / "s.jpg").stat().st_size > 15000, said


def test_a_finished_still_is_thrown_onto_the_set_and_moves_with_it(tmp_path):
    import json

    from PIL import Image

    from harness import crew
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a bar"}, "set": [{"thing": "wall", "z": -2, "w": 12, "h": 6, "d": .2}],
                              "shots": [{"size": "medium shot", "who": ["a"], "action": "x", "move": "push in", "seconds": 2}]}))
    (tmp_path / "b.json").write_text(json.dumps(b))
    Image.new("RGB", (640, 360), (20, 200, 60)).save(tmp_path / "still.png")
    code, said = _run("code-video", "mockup.py", tmp_path / "b.json", tmp_path, "--size", "640x360", "--clothe", f"1={tmp_path / 'still.png'}")
    assert code == 0, said
    from harness.paths import find_ffmpeg
    ff = find_ffmpeg({})
    subprocess.run([ff, "-v", "error", "-y", "-ss", "1.5", "-i", str(tmp_path / "guide1.mp4"), "-frames:v", "1", str(tmp_path / "f.png")], check=True)
    r, g, blue = Image.open(tmp_path / "f.png").convert("RGB").resize((1, 1)).getpixel((0, 0))
    assert g > 150 and r < 60 and blue < 100, (r, g, blue)          # the still's green everywhere, no block colours
    # the actor's own outline: a red coat in the middle of the picture is worn, and nothing round it is carried along
    still, mask = Image.new("RGB", (640, 360), (20, 200, 60)), Image.new("L", (640, 360), 0)
    still.paste((220, 20, 20), (300, 120, 340, 360))
    mask.paste(255, (300, 120, 340, 360))
    still.save(tmp_path / "still.png")
    mask.save(tmp_path / "mask.png")
    red = []
    for cut in ([], ["--cut", f"1={tmp_path / 'mask.png'}"]):
        code, said = _run("code-video", "mockup.py", tmp_path / "b.json", tmp_path, "--size", "640x360", "--clothe", f"1={tmp_path / 'still.png'}", *cut)
        assert code == 0, said
        subprocess.run([ff, "-v", "error", "-y", "-i", str(tmp_path / "guide1.mp4"), "-frames:v", "1", str(tmp_path / "f.png")], check=True)
        px = Image.open(tmp_path / "f.png").convert("RGB").resize((64, 36)).tobytes()
        red.append(sum(px[i] > 150 and px[i + 1] < 90 for i in range(0, len(px), 3)))
    assert 0 < red[1] <= red[0], red


@pytest.mark.parametrize("name", ["film-map", "film-moon", "film-water", "film-frame", "film-dolls", "film-poster"])
def test_a_finished_film_is_taken_whole_and_has_nothing_to_fix(tmp_path, name):
    code, said = _run("code-video", "scene.py", "take", name, tmp_path / "f")
    assert code == 0 and "rewrite it" in said, said
    code, said = _run("code-video", "render.py", tmp_path / "f" / "scene.html", tmp_path / "s.jpg", "--sheet", 3, "--no-blur")
    assert code == 0 and "no problems found" in said, said


def test_the_cuts_of_a_one_frame_film_follow_the_voice(tmp_path):
    assert _run("code-video", "scene.py", "take", "film-frame", tmp_path / "f")[0] == 0
    data = tmp_path / "f" / "film-frame.data.js"
    code, said = _run("code-video", "frame.py", data, "0-2,2.5-4.5")
    assert code == 0 and '--at "0.12,3.44"' in said, said                       # 2 s of voice and 1.2 s to look
    now = data.read_text(encoding="utf-8")
    assert "{ at: 3.32, num: \"1927\"" in now and "{ at: 3.74, num: \"1903\"" in now       # the second line runs on over the quick beat
    assert "{ at: 6.44, stop: true } ], seconds: 8.84" in now
    code, again = _run("code-video", "frame.py", data, "0-2,2.5-4.5")
    assert again == said and data.read_text(encoding="utf-8") == now
    code, said = _run("code-video", "frame.py", data, "0-2,2.5-4.5,5-6")
    assert code != 0 and "3 lines in the recording, 2 in the film" in said


def test_the_cuts_of_a_doll_film_follow_the_voice(tmp_path):
    assert _run("code-video", "scene.py", "take", "film-dolls", tmp_path / "f")[0] == 0
    data = tmp_path / "f" / "film-dolls.data.js"
    spans = ",".join(f"{i * 3}-{i * 3 + 2}" for i in range(14))
    code, said = _run("code-video", "frame.py", data, spans)
    assert code == 0 and '--at "0.3,3.05,' in said, said                        # 2 s of voice, .5 after it, .25 before the next
    assert "voice: [39, 41], before: 0.25" in data.read_text(encoding="utf-8")
    assert _run("code-video", "frame.py", data, "0-2,3-5")[0] != 0


def test_a_music_bed_is_as_long_as_the_film_and_stops_where_it_is_told(tmp_path):
    import wave
    np = pytest.importorskip("numpy")
    for kind in ("pulse", "clock", "wonder", "room"):
        code, said = _run("code-video", "bed.py", kind, 4, tmp_path / "b.wav", "--stop", 2, 3)
        assert code == 0, said
        with wave.open(str(tmp_path / "b.wav")) as w:
            x = np.abs(np.frombuffer(w.readframes(-1), "<i2").reshape(-1, 2) / 32768.0)
        assert len(x) == 4 * 48000 and .001 < x[:90000].mean() < .3
        assert kind == "room" or x[105000:140000].max() < .01


def test_a_finished_scene_is_copied_out_and_drawn(tmp_path, monkeypatch):
    kit = tmp_path / "kit"
    for f, text in {"styles/red-dot/style.json": '{"titleEn": "Red dot", "taglineEn": "a dot crosses the sky", "duration": 1}',
                    "styles/red-dot/demo/index.html": SCENE.replace("window.seek=", "window.DUR=1;window.seekTo="),
                    "node_modules/three/build/three.module.js": "", "core/runtime/stage.js": "", "LICENSE": "MIT"}.items():
        (kit / f).parent.mkdir(parents=True, exist_ok=True)
        (kit / f).write_text(text, encoding="utf-8")
    monkeypatch.setenv("EXPLAINER_DIR", str(kit))
    code, said = _run("code-video", "scene.py", "list", "sky")
    assert code == 0 and said.startswith("red-dot"), said
    code, said = _run("code-video", "scene.py", "take", "red-dot", tmp_path / "mine")
    assert code == 0 and (tmp_path / "mine" / "LICENSE-explainer-video.txt").exists(), said
    code, said = _run("code-video", "render.py", tmp_path / "mine" / "scene.html", tmp_path / "a.jpg", "--sheet", 4, "--size", "640x360")
    assert code == 0 and "no problems found" in said, said
    code, said = _run("code-video", "scene.py", "take", "red-dot", tmp_path / "mine")
    assert code == 1 and "there already" in said, said


def test_somebody_at_the_back_stands_out_from_the_wall_in_the_picture_of_distances(tmp_path):
    import io
    import json

    from PIL import Image
    from playwright.sync_api import sync_playwright

    from harness import crew
    b = crew.read(json.dumps({"cast": [{"id": "dan", "look": "a man"}], "place": {"look": "a workshop"},
                              "set": [{"thing": "bench", "w": 2, "h": .85, "d": .7, "x": -1, "z": 1.5}, {"thing": "back wall", "w": 7, "h": 2.8, "d": .15, "z": -2.3}],
                              "shots": [{"size": "wide shot", "who": ["dan"], "action": "x", "seconds": 3, "marks": [{"who": "dan", "x": 0, "z": -1.3, "face": 0}]}]}))
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--allow-file-access-from-files", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 640, "height": 360})
        page.goto((SKILLS / "code-video" / "scripts" / "mockup.html").as_uri())
        page.wait_for_function("window.ready", timeout=30000)
        seen = page.evaluate("([b, n]) => shoot(b, n)", [b, 0])["people"][0]
        page.evaluate("() => depth()")
        im = Image.open(io.BytesIO(page.screenshot())).convert("L")
        browser.close()
    x, y = seen["x"] * 640, seen["y"] * 360
    assert im.getpixel((int(x), int(y))) - im.getpixel((int(x + 60), int(y))) > 12


def test_a_window_is_not_in_the_guide_of_the_video_model():
    """The picture of the place has it on the left, the plan at the back: a cloth hung behind the man."""
    import json

    from playwright.sync_api import sync_playwright

    from harness import crew
    b = crew.read(json.dumps({"cast": [{"id": "dan", "look": "a man"}], "place": {"look": "a room"},
                              "set": [{"thing": "back wall", "w": 7, "h": 2.8, "d": .15, "z": -2.3}, {"thing": "window", "w": 1.4, "h": 1.4, "d": .5, "x": 1.2, "y": 1, "z": -2}],
                              "shots": [{"size": "wide shot", "who": ["dan"], "action": "x", "seconds": 3, "marks": [{"who": "dan", "x": 0, "z": -1.3, "face": 0}]}]}))
    bare = {**b, "set": [x for x in b["set"] if x["thing"] != "window"]}
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--allow-file-access-from-files", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 640, "height": 360})
        page.goto((SKILLS / "code-video" / "scripts" / "mockup.html").as_uri())
        page.wait_for_function("window.ready", timeout=30000)
        seen = {}
        for name, brief in (("with", b), ("bare", bare)):
            for how in ("depth()", "deep(0)"):
                page.evaluate("([b, n]) => { shoot(b, n) }", [brief, 0])
                page.evaluate(f"() => {{ {how} }}")
                seen[name, how] = page.screenshot()
        browser.close()
    assert seen["with", "deep(0)"] == seen["bare", "deep(0)"] and seen["with", "depth()"] != seen["bare", "depth()"]      # the picture of the place is still drawn with it


@pytest.mark.parametrize("film", ["film-turn", "film-air", "film-ask", "film-blank"])
def test_our_own_films_are_taken_without_the_big_scenes_and_drawn_clean(tmp_path, monkeypatch, film):
    monkeypatch.setenv("EXPLAINER_DIR", str(tmp_path / "nothing"))
    code, said = _run("code-video", "scene.py", "take", film, tmp_path / "f")
    assert code == 0 and (tmp_path / "f" / "fonts.LICENSE").exists(), said
    code, said = _run("code-video", "render.py", tmp_path / "f" / "scene.html", tmp_path / "s.jpg", "--sheet", 4)
    assert code == 0 and "no problems found" in said, said


def test_amateur_work_is_named(tmp_path):
    (tmp_path / "a.html").write_text("""<!doctype html><style>body{margin:0;background:#eee}p{position:absolute;margin:0}</style><p id=a style="top:300px;font:20px a">tiny words</p>
<p id=b style="top:500px;font:80px a;color:#ddd">faint words</p><p id=c style="top:900px;font:80px a">slides in</p>
<script>window.DURATION=3;window.seek=t=>{c.style.transform=`translateX(${Math.min(400,Math.max(0,(t-1)*400))}px)`}</script>""")
    code, said = _run("code-video", "render.py", tmp_path / "a.html", tmp_path / "a.jpg", "--sheet", 3)
    assert code == 1 and all(x in said for x in ("too small", "hard to read", "no easing: 'slides in'")), said


def test_a_wrong_call_says_what_is_right(tmp_path):
    _run("code-video", "scene.py", "take", "film-blank", tmp_path / "f")
    page = tmp_path / "f" / "scene.html"
    page.write_text(page.read_text(encoding="utf-8").replace('move("#a"', 'move("#gone"').replace('ease: "glide"', 'ease: "easy"'), encoding="utf-8")
    code, said = _run("code-video", "render.py", page, tmp_path / "s.jpg", "--sheet", 2)
    assert code == 1 and 'nothing on the page matches "#gone"' in said and 'no ease called "easy"' in said, said


def test_a_film_becomes_a_video_of_the_right_length(tmp_path):
    (tmp_path / "a.html").write_text(SCENE)
    code, said = _run("code-video", "render.py", tmp_path / "a.html", tmp_path / "a.mp4", "--size", "640x360")
    assert code == 0 and (tmp_path / "a.mp4").stat().st_size > 1000, said


def test_a_narration_lies_on_its_scenes_and_a_line_that_runs_into_the_next_is_named(tmp_path):
    from harness.paths import find_ffmpeg
    ff = find_ffmpeg({})
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=6", "-c:v", "libx264", str(tmp_path / "f.mp4")], check=True)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "sine=f=500:d=2.5:r=48000", str(tmp_path / "v.wav")], check=True)
    code, said = _run("code-video", "narrate.py", tmp_path / "f.mp4", tmp_path / "v.wav", tmp_path / "o.mp4", "--lines", "0-1,1.5-2.5", "--at", "1,4")
    assert code == 0, said
    err = subprocess.run([ff, "-hide_banner", "-i", str(tmp_path / "o.mp4"), "-af", "silencedetect=n=-45dB:d=0.4", "-f", "null", "-"], capture_output=True, text=True).stderr
    starts = [float(x.split()[0]) for x in err.split("silence_end: ")[1:]]
    assert abs(starts[0] - 1) < .1 and abs(starts[1] - 4) < .1, starts
    code, said = _run("code-video", "narrate.py", tmp_path / "f.mp4", tmp_path / "v.wav", tmp_path / "o.mp4", "--lines", "0-1,1.5-2.5", "--at", "1,1.5")
    assert code == 1 and "line 1 ends at 2.0 s" in said


def test_a_toy_road_story_has_passengers_pairs_of_words_and_says_what_is_weak(tmp_path):
    import json
    import wave
    kit = SKILLS / "code-video" / "scripts"
    story = json.loads((kit / "toyroad.example.json").read_text(encoding="utf-8"))
    for s in story["shots"]:
        s.pop("sounds", None)
    story["shots"][0]["say"] = "Hello and welcome to my long story about a van that is slow"
    (tmp_path / "story.json").write_text(json.dumps(story))
    with wave.open(str(tmp_path / "v.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(os.urandom(2 * 24000 * 20))
    n = sum(bool(s.get("say")) for s in story["shots"])
    p = subprocess.run([sys.executable, str(kit / "toytown.py"), "story.json", "v.wav", ",".join(f"{i * 1.5:.2f}-{i * 1.5 + 1.4:.2f}" for i in range(n))], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0 and "STORY: the hook has 13 words" in p.stdout, p.stdout + p.stderr
    words = json.loads((tmp_path / "story.js").read_text(encoding="utf-8").removeprefix("const STORY=").rstrip().rstrip(";"))["words"]
    assert any(" " in w[2] for w in words) and all(len(w[2]) < 14 for w in words)
    code, said = _run("code-video", "render.py", tmp_path / "toytown.html", tmp_path / "s.jpg", "--sheet", 5)
    assert (tmp_path / "s.jpg").exists() and "rror" not in said, said
