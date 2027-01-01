"""The 3D plan of a film on a phone: fingers on the real page, served by a gateway of its own with a temporary home."""
import json
import re
import shutil
import time
from pathlib import Path

import pytest

from harness import crew, film
from harness.gateway import studio
from tests.test_gateway import project, server  # noqa: F401  (fixtures)

STATIC = Path(studio.__file__).parent / "static"
MIA, RAY = {"who": "mia", "x": -.2, "z": -.85, "face": 10}, {"who": "ray", "x": .6, "z": .85, "y": .3, "face": 180, "pose": "sit"}


def _brief():
    shot = lambda size, who, marks, **k: {"size": size, "angle": "eye level", "move": "push in", "who": who, "marks": marks, "seconds": 2, "action": "Mia looks up", **k}      # noqa: E731
    return crew.read(json.dumps({
        "title": "Night shift", "cast": [{"id": "mia", "look": "a waitress"}, {"id": "ray", "look": "a trucker"}], "place": {"look": "a diner", "light": "a lamp"}, "camera": {"lens": "35mm"},
        "set": [{"thing": "back wall", "z": -2.6, "w": 8, "h": 3, "d": .15}, {"thing": "counter", "w": 4, "h": 1.05, "d": .7}, {"thing": "coffee machine", "x": 1.2, "w": .5, "h": .45, "d": .4, "y": 1.05},
                {"thing": "stool", "x": .6, "z": .85, "w": .38, "h": .75, "d": .38, "round": True}, {"thing": "lamp", "y": 2.2, "w": .4, "h": .3, "d": .4}],
        "shots": [shot("medium close-up", ["mia"], [MIA]), shot("wide shot", ["mia", "ray"], [{**MIA, "to": {"x": -1.6}}, RAY], move="static", action="Mia walks along the counter"),
                  shot("medium shot", ["mia", "ray"], [{**MIA, "x": -1.6}, RAY])]}))


class Phone:
    """A phone with fingers in front of the app."""
    def __init__(self, pw, server):
        self.browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        name, value = server.cookie.split("=", 1)
        ctx.add_cookies([{"name": name, "value": value, "url": server.origin}])
        self.page, self.errors = ctx.new_page(), []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        self.cdp = ctx.new_cdp_session(self.page)
        self.page.goto(server.origin)
        self.page.evaluate("showTab('media')")

    def open(self, brief, job=None):
        self.page.evaluate("async ([b, job]) => { window.kept = null; window.P = (await import('/plan.js')).openPlan({brief: b, tall: true, job, done: x => { window.kept = x }}) }", [brief, job])
        self.page.wait_for_timeout(700)

    def touch(self, kind, *points):
        self.cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]})

    def drag(self, a, dx, dy):
        self.touch("touchStart", a)
        for i in range(1, 6):
            self.touch("touchMove", (a[0] + dx * i / 5, a[1] + dy * i / 5))
            self.page.wait_for_timeout(20)
        self.touch("touchEnd")
        self.page.wait_for_timeout(150)

    def pinch(self, wider):
        self.touch("touchStart", (150, 300))
        self.touch("touchStart", (150, 300), (230, 300))
        for i in range(1, 6):
            self.touch("touchMove", (150 - wider * i / 5, 300), (230 + wider * i / 5, 300))
            self.page.wait_for_timeout(20)
        self.touch("touchEnd")
        self.page.wait_for_timeout(150)

    def tap(self, name):
        self.page.locator(".plan").get_by_role("button", name=name).first.tap()
        self.page.wait_for_timeout(150)

    def at(self, code):
        """Where on the glass a place of the set is."""
        return self.page.evaluate("() => { const s = P.screen(PLACE), r = document.querySelector('.stage').getBoundingClientRect(); return [s.x + r.left, s.y + r.top] }".replace("PLACE", code))

    def until(self, code):
        for _ in range(200):                             # wait_for_function needs eval, which the page's security policy forbids
            if self.page.evaluate(code):
                return
            self.page.wait_for_timeout(20)
        raise AssertionError(code)

    def grip(self, key):
        b = self.page.locator(f'[data-grip="{key}"]').bounding_box()
        assert b["width"] >= 44 and b["height"] >= 44
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    @property
    def plan(self):
        return self.page.evaluate("P.plan")


@pytest.fixture()
def phone(server):  # noqa: F811
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("local Chromium unavailable")
        p = Phone(pw, server)
        yield p
        assert not p.errors                              # also what the content security policy would have stopped
        p.browser.close()


BODY = "P.film.folk[{}].position.clone().setY(1.1)"


def test_a_finger_moves_people_things_and_the_camera_and_undo_takes_it_back(phone):
    b = _brief()
    phone.open(b)
    first = phone.plan
    small = phone.page.evaluate("[...document.querySelectorAll('.plan button')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.width < 44 || r.height < 44) }).map(e => e.outerHTML)")
    assert not small
    phone.drag(phone.at(BODY.format(0)), 50, 20)         # Mia: here, and in shot 2 up to where her walk ends
    one, two, three = (s["marks"][0] for s in phone.plan["shots"])
    assert abs(one["x"] + .2) + abs(one["z"] + .85) > .1 and (two["x"], two["z"]) == (one["x"], one["z"]) and two["to"]["x"] == -1.6 and three["x"] == -1.6
    phone.tap("Undo")
    assert phone.plan == first
    before = phone.page.evaluate("P.film.c.position.toArray()")
    phone.tap("Back to the shot")
    phone.drag(phone.grip("cam0"), -30, 40)
    s = phone.plan["shots"][0]
    assert s["own"] and s["camera"]["to"] and s["camera"]["at"][0] != pytest.approx(before[0], abs=.05) and s["camera"]["at"][1] == pytest.approx(before[1], abs=.01)
    assert phone.page.evaluate("P.film.c.position.toArray()") == pytest.approx(s["camera"]["at"], abs=.001)
    phone.drag(phone.grip("lift"), 0, -40)
    assert phone.plan["shots"][0]["camera"]["at"][1] > before[1] + .1
    phone.tap("Make the film picture big")               # its picture is a handle too
    aim, at = (phone.plan["shots"][0]["camera"][k] for k in ("aim", "at"))
    phone.drag((130, 300), 0, 40)
    now = phone.plan["shots"][0]["camera"]
    assert now["at"] == at and now["aim"][1] > aim[1]
    phone.pinch(40)
    far = lambda c: sum((p - q) ** 2 for p, q in zip(c["at"], c["aim"], strict=True)) ** .5                       # noqa: E731
    assert far(phone.plan["shots"][0]["camera"]) < far(now) * .8
    phone.tap("Face")                                    # asking for a size gives the camera back to the crew
    assert "camera" not in phone.plan["shots"][0] and phone.plan["shots"][0]["size"] == "close-up"


def test_walks_poses_turns_and_furniture(phone):
    phone.open(_brief())
    phone.tap("Next shot")
    phone.page.touchscreen.tap(*phone.at(BODY.format(0)))
    phone.page.wait_for_timeout(200)
    phone.drag(phone.grip("to"), 25, 60)
    one, two, three = (s["marks"][0] for s in phone.plan["shots"])
    assert (one["x"], one["z"]) == (-.2, -.85) and two["to"]["z"] != -.85 and (three["x"], three["z"]) == (two["to"]["x"], two["to"]["z"])
    phone.tap("Back to the shot")
    phone.page.touchscreen.tap(*phone.at("P.film.folk[1].position.clone().setY(1.2)"))
    phone.page.wait_for_timeout(200)
    phone.tap("Stands")                                  # off the stool, in the next shot as well
    assert [(s["marks"][1]["pose"], s["marks"][1]["y"]) for s in phone.plan["shots"][1:]] == [("stand", 0)] * 2
    phone.tap("Sits")
    assert phone.plan["shots"][1]["marks"][1]["y"] == .3
    phone.drag(phone.grip("turn"), 60, 40)
    assert phone.plan["shots"][1]["marks"][1]["face"] != 180
    phone.tap("Walk None")
    phone.tap("Walks somewhere")                         # he gets up, and not through the counter
    ray = phone.plan["shots"][1]["marks"][1]
    assert ray["to"]["pose"] == "stand" and abs(ray["to"].get("z", ray["z"])) > .35
    phone.tap("Back to the shot")
    was = phone.plan["set"]
    counter = phone.at("P.film.blocks[1].position.clone().setX(-1.2)")
    phone.drag(counter, -20, 25)
    now = phone.plan["set"]
    gone = [(round(q["x"] - p["x"], 3), round(q["z"] - p["z"], 3)) for p, q in zip(was, now, strict=True)]
    assert gone[1] != (0, 0) and gone[2] == gone[1] and gone[0] == gone[3] == (0, 0)      # the coffee machine stands on it
    phone.tap("Turn right")
    assert phone.plan["set"][1]["turn"] == 15


def test_looking_around_changes_nothing_and_what_is_not_saved_comes_back(phone):
    b = _brief()
    phone.open(b)
    first, yaw, far = phone.plan, *phone.page.evaluate("[P.view.yaw, P.view.far]")
    phone.drag((330, 560), -80, 0)
    phone.pinch(40)
    assert phone.page.evaluate("P.view.yaw") > yaw + 20 and phone.page.evaluate("P.view.far") < far and phone.plan == first
    phone.page.locator(".plan input[type=range]").fill("0.5")
    phone.until("P.k === .5 && document.querySelector('.clock').textContent === '1.0 s'")
    assert phone.plan == first
    phone.tap("Play the shot")
    phone.until("P.k > .6 && P.k < 1")
    phone.tap("Pause")
    assert phone.page.locator(".save").is_disabled()
    phone.page.locator(".plan").get_by_role("button", name=re.compile("^Lens")).tap()
    phone.tap("Very wide")
    phone.page.evaluate("P.close()")                     # as when the app loads itself again
    phone.open(b)
    assert phone.plan["shots"][0]["lens"] == 18 and phone.page.get_by_text("Your unsaved changes are back.").is_visible()
    phone.tap("Save")
    phone.until("!!kept")
    assert phone.page.evaluate("kept.shots[0].lens") == 18 and phone.page.locator(".plan").count() == 0
    phone.open(b)
    assert phone.plan["shots"][0].get("lens") is None


def test_the_app_knows_every_size_angle_move_and_pose_of_the_crew():
    text = (STATIC / "plan.js").read_text(encoding="utf-8")
    for const, names in (("SIZE", crew.SIZES), ("ANGLE", crew.ANGLES), ("MOVE", crew.MOVES), ("POSE", crew.POSES)):
        block = re.search(rf"const {const} = {{(.*?)}};", text, re.S)[1]
        assert {a or b for a, b in re.findall(r'(?:"([^"]+)"|(\w+)): "', block)} == set(names), const


def test_the_plan_is_checked_and_kept_by_the_gateway(server, tmp_path):  # noqa: F811
    gw, b = server.gw, _brief()
    assert server.req("POST", "/api/studio/plan", {"brief": b}, {"Origin": server.origin}).status == 401
    assert server.authed("POST", "/api/studio/plan", {"brief": b}, **{"X-CSRF-Token": "no"}).status == 403
    for f in ("/plan.js", "/filmset.js", "/three.module.js", "/three.core.js"):
        r = server.req("GET", f)
        assert r.status == 200 and r.getheader("Content-Type").startswith("text/javascript") and "script-src 'self';" in r.getheader("Content-Security-Policy")
    r = json.loads(server.authed("POST", "/api/studio/plan", {"brief": b}).body)
    assert r["brief"] == b and isinstance(r["notes"], list)
    job = {"id": "f1", "kind": "film", "status": "running", "created": time.time(), "to": "_", "title": "x", "prompt": "x", "opts": {"brief": b, "tall": True, "step": "stills"}, "videos": [], "error": ""}
    gw.studio._make_quick = lambda job: job["videos"]
    gw.studio.jobs.append(job)
    new = json.loads(json.dumps(b))
    new["shots"][0]["size"], new["shots"][0]["own"] = "close-up", True
    post = lambda brief, **k: server.authed("POST", "/api/studio/plan", {"job": "f1", "brief": brief, "save": True, **k})                     # noqa: E731
    assert post(new).status == 400 and job["opts"]["brief"] == b             # being made right now
    job["status"] = "done"
    jump = json.loads(json.dumps(b))
    jump["shots"][2]["marks"][0]["x"] = 3
    r = post(jump)
    assert r.status == 400 and b"mia jumps between shot 2 and shot 3" in r.body and job["opts"]["brief"] == b
    assert post(new, save=False).status == 200 and job["opts"]["brief"] == b                    # only looked at
    assert post(new).status == 200 and job["opts"]["brief"]["shots"][0]["size"] == "close-up" and job["opts"]["step"] == "plan" and job["opts"]["replan"]
    job.update(status="done")
    job["opts"]["filmed"] = True
    assert post(new).status == 400


def test_only_the_stills_whose_first_frame_changed_are_drawn_again(tmp_path):
    from PIL import Image

    from harness.film import Film
    b = _brief()
    b["shots"][2]["join"] = "continue"
    Film.begin(str(tmp_path), b, True)
    for i in (1, 2, 3):
        Image.new("RGB", (90, 160), (10 * i, 0, 0)).save(tmp_path / f"mock{i}.png")
        for f in (f"mock{i}.mp4", f"depth{i}.png", f"outside{i}.mp4", f"still{i}.png", f"shot{i}.mp4"):
            (tmp_path / f).write_bytes(b"old")
    for f in ("plan.mp4", "set.mp4", "view.json", "place.png", "cast-mia.png"):
        (tmp_path / f).write_bytes(b"old")
    (tmp_path / "placed.json").write_text("[0, 1]")
    new = json.loads(json.dumps(b))
    new["shots"][1]["size"] = "medium shot"
    f = Film(str(tmp_path), {}, "ffmpeg")
    f.replan(new)
    left = {p.name for p in tmp_path.iterdir()}
    assert left == {"brief.json", "place.png", "cast-mia.png", "placed.json", "was1.png", "was2.png", "was3.png", "still1.png", "still2.png", "still3.png", "shot1.mp4", "shot2.before.mp4", "shot3.before.mp4"}       # shot 3 goes on from shot 2
    assert Film(str(tmp_path), {}, "ffmpeg").b == new
    shutil.copy(tmp_path / "was1.png", tmp_path / "mock1.png")
    shutil.copy(tmp_path / "was3.png", tmp_path / "mock3.png")
    Image.new("RGB", (90, 160), (200, 0, 0)).save(tmp_path / "mock2.png")
    for i in (1, 2):
        (tmp_path / f"still{i}.own.png").write_bytes(b"old")
    f.settle()
    assert f.has("still1.own.png") and not f.has("still2.own.png")          # the new picture of shot 2 gets the room of the others again
    assert f.has("still1.png") and not f.has("still2.png") and f.has("still2.before.png") and f.has("still3.png") and f.placed() == [0] and not f.has("was1.png")


def test_a_thing_the_shot_speaks_of_is_in_the_picture(tmp_path):
    """The automatic camera only looked for faces: the thing a story was about stood outside two shots of five."""
    pytest.importorskip("playwright.sync_api")
    import subprocess
    import sys

    man = {"who": "walter", "x": -1, "z": 0, "face": 90, "pose": "sit"}
    shot = lambda **k: {"size": "medium shot", "angle": "side view", "move": "push in", "who": ["walter"], "marks": [man], "focus": "walter", "action": "Walter looks at the red box", **k}  # noqa: E731
    b = crew.read(json.dumps({
        "title": "The box", "cast": [{"id": "walter", "look": "an old man"}], "place": {"look": "a kitchen", "light": "a window"},
        "props": [{"thing": "red box", "look": "a red box"}],
        "set": [{"thing": "back wall", "z": -1.9, "w": 5, "h": 2.7, "d": .1}, {"thing": "table", "y": .7, "w": 1.5, "h": .05, "d": .8}, {"thing": "red box", "x": .5, "y": .75, "w": .2, "h": .25, "d": .2, "only": [1, 2]}],
        "shots": [shot(), shot(size="wide shot"), shot(own=True, camera={"at": [-1, 1.2, 1.2], "aim": [-1, 1.2, 0]}), shot(size="close-up")]}))
    (tmp_path / "set.json").write_text(json.dumps(b))
    said = subprocess.run([sys.executable, str(Path(film.KIT) / "mockup.py"), str(tmp_path / "set.json"), str(tmp_path), "--still", "--size", "270x480"], capture_output=True, text=True, timeout=120)
    seen = json.loads(said.stdout.strip().splitlines()[-1])
    inside = [[t["thing"] for t in s["view"]["things"]] for s in seen]
    assert "red box" in inside[0] and "red box" in inside[1] and seen[0]["gone"] == seen[1]["gone"] == [], said.stderr
    assert all(p["in"] for s in seen[:2] for p in s["people"])
    assert "red box" not in inside[2] and "red box" not in inside[3]                      # not there yet, or not any more


def test_a_puppet_is_built_like_a_puppet():
    """Over a person's bones a round felt man was drawn with stilts for legs, or as two bodies."""
    b = lambda medium, **k: crew.read(json.dumps({"title": "x", "medium": medium, "cast": [{"id": "otto", "look": "a felt man", **k}], "place": {"look": "a fridge"},  # noqa: E731
                                                  "shots": [{"who": ["otto"], "action": "Otto looks up"}]}))["cast"][0].get("heads")
    assert b("stop motion") == 2.7 and b("stop motion", heads=3.5) == 3.5 and b("stop motion", heads="round") == 2.7
    assert b("film") is None and b("film", heads=2) is None                              # a real person has a person's body


def test_the_chart_of_a_puppet_loses_its_whole_head():
    import io

    from PIL import Image, ImageDraw

    from harness import previz
    im, mask = Image.new("RGB", (400, 800), (128, 128, 128)), Image.new("L", (400, 800), 0)
    for d, head, body in ((ImageDraw.Draw(im), (255, 0, 0), (0, 0, 255)), (ImageDraw.Draw(mask), 255, 255)):
        d.ellipse([80, 60, 320, 320], fill=head)
        d.rectangle([110, 320, 290, 760], fill=body)
    png = lambda i: (o := io.BytesIO(), i.save(o, "PNG"))[0].getvalue()              # noqa: E731
    page = Image.open(io.BytesIO(previz.lay_out(png(im), png(im), png(im), masks=(png(mask),) * 3, heads=2.7)))
    red = lambda box: sum(1 for r, g, b in page.crop(box).getdata() if r > 200 and g < 60) / ((box[2] - box[0]) * (box[3] - box[1]))  # noqa: E731
    assert red((0, 0, 676, 864)) > .4 and red((676, 0, 1106, 864)) < .01 and red((1106, 0, 1536, 864)) > .05


def test_every_moment_of_a_shot_moves_smoothly():
    """The guide of the finished film: a tracking camera used to jump when somebody had walked 20 cm, people turned round in one frame, and nobody looked (12-24)."""
    sync = pytest.importorskip("playwright.sync_api")
    kit = STATIC.parents[1] / "builtin_skills" / "code-video" / "scripts"
    shot = lambda mark, **k: {"size": "medium shot", "angle": "eye level", "move": "static", "who": ["mia"], "seconds": 4, "action": "x", "marks": [{"who": "mia", "x": 0, "z": 0, **mark}], **k}      # noqa: E731
    b = crew.read(json.dumps({"cast": [{"id": "mia", "look": "a waitress"}], "place": {"look": "a yard"}, "set": [{"thing": "crate", "x": 6, "w": 1, "h": 1.2, "d": 1}], "shots": [
        shot({"face": 0, "pose": "walk", "to": {"x": 2.4, "face": 0}}, move="side tracking"),
        shot({"face": 90, "pose": "run", "to": {"x": 1.6, "pose": "fall"}, "path": [{"k": .5, "x": 1.4, "pose": "run"}, {"k": .75, "x": 1.6, "pose": "fall"}]}, size="wide shot", camera={"at": [1.5, 1.6, 7], "aim": [1.5, 0.8, 0]}),
        shot({}), shot({"x": 6}), shot({}, move="push in", size="medium close-up"),
        shot({}, camera={"at": [.95, 1.5, 3], "aim": [.95, 1.4, 0]}), shot({"y": -.4, "pose": "stand"}, size="wide shot"), shot({"y": -.4, "pose": "sit"}, size="wide shot")]}))
    assert b["shots"][7]["marks"][0] | {"y": 0, "pose": "floor"} == b["shots"][7]["marks"][0]     # a seat of no height is the floor
    b["shots"][2]["move"] = "static"                                                             # the crew does not leave it like that
    assert b["shots"][1]["marks"][0]["path"][1]["pose"] == "fall" and "path" not in b["shots"][2]["marks"][0]
    with sync.sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--allow-file-access-from-files"])
        page = browser.new_page(viewport={"width": 272, "height": 480})
        page.goto((kit / "mockup.html").as_uri())
        page.wait_for_function("window.ready")
        said = [page.evaluate("([b, n]) => { shoot(b, n); return check(24) }", [b, n]) for n in range(8)]
        browser.close()
    assert said[0] == [] and said[1] == [], said
    assert said[2] == ["nothing moves in this shot"] and any("inside the crate" in x for x in said[3]) and said[4] == [] and any("cut off by the edge" in x for x in said[5])
    assert any("body is inside the floor" in x for x in said[6]) and not any("floor" in x for x in said[7]), said[6:]


def test_an_animal_stands_on_its_feet_in_every_pose():
    """A cat, a dog and a mouse take the poses people take, on the floor and not in it, and a change of pose is a smooth one."""
    sync = pytest.importorskip("playwright.sync_api")
    kit = STATIC.parents[1] / "builtin_skills" / "code-video" / "scripts"
    shot = lambda who, pose, **k: {"size": "medium shot", "angle": "eye level", "move": "static", "who": [who], "seconds": 4, "action": "walks and sits down", "camera": {"at": [1.2, .5, 2.4], "aim": [.2, .15, 0]},     # noqa: E731
                                   "marks": [{"who": who, "x": 0, "z": 0, "face": 90, "pose": pose, **k}]}
    b = crew.read(json.dumps({"cast": [{"id": k, "body": k, "look": f"a {k}"} for k in crew.BODIES] + [{"id": "mia", "body": "horse", "look": "a waitress"}], "place": {"look": "a room"}, "shots": [
        *(shot(k, p) for k in crew.BODIES for p in ("stand", "sit", "lie", "reach")), shot("cat", "stand", to={"pose": "sit"}), shot("cat", "walk", to={"x": .9}), shot("mia", "stand")]}))
    assert [c.get("body") for c in b["cast"]] == ["cat", "dog", "mouse", None]
    with sync.sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--allow-file-access-from-files"])
        page = browser.new_page(viewport={"width": 272, "height": 272})
        page.goto((kit / "mockup.html").as_uri())
        page.wait_for_function("window.ready")
        boxes = page.evaluate("""async b => {const {T, filmset, board} = await import('./filmset.js'), R = board(); R.setSize(64, 64);
            return b.shots.map((_, n) => {const g = filmset(R, 64, 64)(b, n, true).folk[0], x = new T.Box3().setFromObject(g, true); return [x.min.y, x.max.y]})}""", b)
        moves = [page.evaluate("([b, n]) => { shoot(b, n); return check(24) }", [b, n]) for n in (12, 13)]
        browser.close()
    for i, (kind, tall) in enumerate((("cat", .4), ("dog", .8), ("mouse", .05))):
        for low, high in boxes[i * 4:i * 4 + 4]:
            assert abs(low) < tall * .08 and high < tall * 1.35, (kind, boxes[i * 4:i * 4 + 4])
        stand, _, lie, _ = (x[1] for x in boxes[i * 4:i * 4 + 4])
        assert lie < stand * (1.05 if kind == "mouse" else .85), kind      # a mouse has its belly near the floor anyway
    assert boxes[-1][1] > 1.6 and moves == [[], []], (boxes[-1], moves)


def test_the_thing_a_shot_is_about_stays_in_the_picture_until_the_last_frame():
    """The camera pushed in on the face, and the product slid out below (12-27)."""
    sync = pytest.importorskip("playwright.sync_api")
    kit = STATIC.parents[1] / "builtin_skills" / "code-video" / "scripts"
    box = {"y": 0, "d": .6, "turn": 0, "colour": "#445566"}
    b = crew.read(json.dumps({"cast": [{"id": "man", "look": "a man of 50"}], "place": {"look": "a room"}, "props": [{"thing": "rose bear", "look": "a bear of roses"}],
                              "set": [{"thing": "stool", "x": -.7, "z": 0, "w": .5, "h": .45, **box}, {"thing": "bench", "x": 0, "z": 0, "w": .8, "h": .45, **box}, {"thing": "rose bear", "x": 0, "z": 0, "w": .2, "h": .25, **box, "y": .45, "d": .2}],
                              "shots": [{"size": "medium close-up", "move": "push in", "seconds": 3, "action": "man looks at the rose bear", "who": ["man"], "marks": [{"who": "man", "x": -.7, "z": 0, "face": 40, "pose": "sit"}]}]}))
    b["product"] = "rose-bear"
    b = crew.staged(b)
    with sync.sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--allow-file-access-from-files"])
        page = browser.new_page()
        page.goto((kit / "mockup.html").as_uri())
        page.wait_for_function("window.ready")
        side = json.loads(json.dumps(b))                       # beside a man cut off by the edge, sideways: the shorter way, not the one that ends without the bear
        side["shots"][0] |= {"size": "medium shot", "move": "side tracking", "camera": {"at": [.867, 1.243, 1.131], "aim": [-.264, .774, 0]}}
        side["shots"][0]["marks"][0] |= {"x": -.755, "face": 60}
        gone = page.evaluate("""async b => {const {T, filmset, board} = await import('./filmset.js'), R = board(); R.setSize(272, 480); const film = filmset(R, 272, 480)(b, 0), p = b.set.find(x => x.thing === 'rose bear');
            film.aim(1); film.c.updateMatrixWorld(true); return Math.abs(new T.Vector3(p.x, p.y + .12, p.z).project(film.c).x)}""", side)
        low, near, first, last = page.evaluate("""async b => {const {T, filmset, board} = await import('./filmset.js'), R = board(); R.setSize(272, 480); const film = filmset(R, 272, 480)(b, 0), p = b.set.find(x => x.thing === 'rose bear'), c = film.c;
            const foot = k => {film.aim(k); c.updateMatrixWorld(true); return new T.Vector3(p.x, p.y, p.z).project(c).y}; const a = film.aim(0)[0].clone(), z = film.aim(1)[0]; return [Math.min(foot(0), foot(1)), a.distanceTo(z), (film.deep(0), film.range), (film.deep(1), film.range)]}""", b)
        browser.close()
    assert gone < .6, gone
    assert low > -1 and near > .03, (low, near)              # and it still moves in
    assert first == last and 0 < first[0] < first[1]          # the whole shot as distances over one range: the walls would breathe


def test_nobody_is_filmed_inside_a_chair_and_who_sits_right_is_left_alone(tmp_path):
    """A chair back went through a chest and nobody said so: only a head, a chest and feet were asked (12-28)."""
    pytest.importorskip("playwright.sync_api")
    def block(thing, x, y, z, w, h, d):
        return {"thing": thing, "x": x, "y": y, "z": z, "w": w, "h": h, "d": d}
    sit = {"who": "a", "x": 0, "z": 0, "face": 0, "pose": "sit"}
    shot = {"size": "medium shot", "angle": "eye level", "move": "static", "seconds": 2, "who": ["a"], "action": "a waits"}

    def plan(name, things, **mark):
        folder = tmp_path / name
        b = crew.read(json.dumps({"cast": [{"id": "a", "look": "a man"}], "place": {"look": "a room"}, "set": things, "shots": [{**shot, "marks": [{**sit, **mark}]}]}))
        film.Film.begin(str(folder), b, True)
        said = []
        f = film.Film(str(folder), {}, "", said.append)
        f._apart_first()
        kept = json.loads((folder / "brief.json").read_text(encoding="utf-8"))["brief"]
        return said, kept["shots"][0]["marks"][0], {p["thing"]: p for p in kept["set"]}
    seat = block("chair", 0, 0, 0, .45, .45, .45)
    said, mark, _ = plan("right", [seat, block("chair back", 0, .45, -.25, .45, .45, .05), block("table", 0, 0, .87, 1, .75, .8)])
    assert said == [] and (mark["x"], mark["z"]) == (0, 0)                      # legs under a table, a back behind the back
    said, mark, things = plan("back", [seat, block("chair back", 0, .45, .2, .45, .45, .05)])
    assert "chair back" in said[0] and things["chair back"]["z"] == -.2         # it was in front of the chest: it changes sides
    said, mark, _ = plan("beside", [seat, block("armchair", .5, 0, .3, .8, .5, 1)], face=80)
    assert "inside the armchair" in said[0] and (mark["x"], mark["z"]) != (0, 0)


def test_moved_furniture_is_moved_in_every_corner_of_the_room(tmp_path):
    """The other corners kept the picture of the room as it stood before, and their shots were filmed in it."""
    from harness.film import Film
    b = _brief()
    Film.begin(str(tmp_path), b, True)
    for name in ("place.png", "place-2.png", "place-12.png", "cast-mia.png"):
        (tmp_path / name).write_bytes(b"old")
    camera = json.loads(json.dumps(b))
    camera["shots"][1]["size"] = "medium shot"
    Film(str(tmp_path), {}, "ffmpeg").replan(camera)
    assert (tmp_path / "place-2.png").is_file() and (tmp_path / "place.png").is_file()          # only the camera: the room is the same
    moved = json.loads(json.dumps(camera))
    moved["set"][0]["x"] = moved["set"][0].get("x", 0) + 1
    Film(str(tmp_path), {}, "ffmpeg").replan(moved)
    assert {p.name for p in tmp_path.iterdir()} == {"brief.json", "cast-mia.png", "place.before.png", "place-2.before.png", "place-12.before.png"}
