"""Studio: an ad made from the phone, start to finish, and the post log it feeds."""
import base64
import csv
import io
import json
import time
from pathlib import Path

import pytest
from PIL import Image

from harness.gateway import studio
from tests.test_dashboard import INCOME, SEALED, _agent
from tests.test_gateway import project, server  # noqa: F401  (fixtures)


def _jpeg() -> str:
    b = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(b, "JPEG")
    return base64.b64encode(b.getvalue()).decode()


def _wait(gw, status, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        jobs = gw.studio.list()["jobs"]
        if jobs and jobs[0]["status"] == status:
            return jobs[0]
        gw.studio._wake.set()
        time.sleep(0.05)
    raise AssertionError(f"job never reached {status}: {gw.studio.list()['jobs']}")


@pytest.mark.studio_queue
def test_draft_make_post_kit_and_results_log(server, tmp_path):
    gw = server.gw
    ws = tmp_path / "ws"
    (ws / "playbook").mkdir(parents=True)
    (ws / "playbook" / "ads.md").write_text("Hooks first.", encoding="utf-8")
    model = next(iter(gw.registry.models))
    _agent(Path(gw.project.home), "income", INCOME.format(ws=str(ws).replace("\\", "/")).replace("model: m", f"model: {model}"))
    _agent(Path(gw.project.home), "hermit", SEALED)
    asked, made = [], []
    gw.studio._ask = lambda prompt, images: asked.append((prompt, images)) or "Sure: " + json.dumps({
        "lines": ["Your dog hates rain.", "This fixes it."], "hooks": ["Rain again?"],
        "scenes": ["handheld: dog in the rain"], "voice": "warm", "music": "pop",
        "caption": "Rainy walks? Who else?", "hashtags": ["dogsoftiktok", "#dograincoat"]})

    def make(job):
        made.append(job)
        (ws / "media").mkdir(exist_ok=True)
        return [{"file": "x-ad.mp4", "poster": "x-ad.jpg", "hook": job["lines"][0], "seconds": 9.5}]
    gw.studio._make = make

    j = json.loads(server.authed("GET", "/api/studio").body)
    assert j["default"] == "income" and "hermit" not in j["targets"] and "TikTok" in j["where"]

    form = {"images": [_jpeg()], "title": "Dog Raincoat", "price": "$19.99", "about": "for rainy walks",
            "look": "cinematic"}
    d = json.loads(server.authed("POST", "/api/studio/draft", form).body)
    assert d["lines"][0] == "Your dog hates rain." and d["hashtags"] == ["dogsoftiktok", "#dograincoat"]
    assert "Hooks first." in asked[0][0] and "Dog Raincoat" in asked[0][0] and len(asked[0][1]) == 1
    assert "Look: a film scene" in asked[0][0]
    assert "No numbers" in asked[0][0]                                         # no invented "under two minutes"                                 # the draft is written for the look
    assert "never a dialogue" in asked[0][0] and "No words, prices or signs drawn inside a scene" in asked[0][0]
    assert "cut away" in asked[0][0]

    r = server.authed("POST", "/api/studio/make", {**form, **d, "lines": "\n".join(d["lines"])})
    assert r.status == 200
    job = _wait(gw, "done")
    assert job["to"] == "income" and job["videos"][0]["file"] == "x-ad.mp4" and made[0]["lines"][1] == "This fixes it."
    assert made[0]["look"] == "cinematic"
    kit = (ws / "drafts" / "posts" / "x-ad.md").read_text(encoding="utf-8")
    assert "caption: Rainy walks? Who else?" in kit and "#dogsoftiktok #dograincoat" in kit

    p = {"job": job["id"], "file": "x-ad.mp4", "platform": "TikTok", "url": "https://www.tiktok.com/@x/video/1"}
    assert server.authed("POST", "/api/studio/posted", p).status == 200
    rows = list(csv.DictReader(Path(ws / "research" / "results.csv").read_text(encoding="utf-8").splitlines()))
    assert rows[0]["url"].endswith("/video/1") and rows[0]["product"] == "Dog Raincoat" and rows[0]["platform"] == "TikTok"
    assert server.authed("POST", "/api/studio/posted", {**p, "url": "javascript:x"}).status == 400


def test_studio_refuses_what_it_should(server, tmp_path):
    gw = server.gw
    _agent(Path(gw.project.home), "hermit", SEALED)
    assert server.authed("POST", "/api/studio/make", {"lines": "hi"}).status == 400            # no photo
    assert server.authed("POST", "/api/studio/make", {"images": [_jpeg()]}).status == 400      # no lines
    assert server.authed("POST", "/api/studio/make", {"images": [_jpeg()], "lines": "hi", "to": "hermit"}).status == 403
    assert server.authed("POST", "/api/studio/make", {"images": ["not base64!"], "lines": "hi"}).status == 400
    assert server.req("GET", "/api/studio").status == 401


@pytest.mark.studio_queue
def test_a_failed_ad_is_reported_and_the_queue_goes_on(server):
    gw = server.gw
    gw.studio._make = lambda job: (_ for _ in ()).throw(RuntimeError("ComfyUI ran out of memory"))
    assert server.authed("POST", "/api/studio/make", {"images": [_jpeg()], "lines": "hi"}).status == 200
    job = _wait(gw, "error")
    assert "out of memory" in job["error"]


def test_parse_draft_needs_lines():
    assert studio._parse_draft('x {"lines": "one\\ntwo"} y')["lines"] == ["one", "two"]
    try:
        studio._parse_draft("no json")
        raise AssertionError
    except studio.StudioError:
        pass


def test_parse_draft_keeps_model_title_and_joins_hashtags():
    d = studio._parse_draft('{"lines": ["a"], "title": "Scraper", "hashtags": ["#ice scraper"]}')
    assert d["title"] == "Scraper" and d["hashtags"] == ["#icescraper"] and "style" not in d


def test_a_restart_fails_only_the_running_job_and_the_queue_waits(tmp_path):
    jobs = [{"id": "a", "status": "running"}, {"id": "b", "status": "queued"}, {"id": "c", "status": "done"}]
    (tmp_path / "studio-jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda job: time.sleep(60))  # never finishes here
    assert [j["status"] for j in s.jobs][0] == "error" and s.jobs[2]["status"] == "done"
    assert s.jobs[1]["status"] in ("queued", "running")              # picked up again, not thrown away
    assert json.loads((tmp_path / "studio-jobs.json").read_text(encoding="utf-8"))[0]["status"] == "error"   # on disk too


def test_the_draft_prompt_carries_the_hook_structure_and_casting_rules():
    from harness.gateway import studio
    for needle in ("hook, then the problem", "under 9 words", "every 2-3 seconds", "one small", "I tested this"):
        assert needle in studio.craft() + studio.HOOK_TYPES          # the rules live in the ugc-ad-shots skill
    p = studio.DRAFT.format(playbook="", title="", price="", about="", idea="", style="", look="", hook_types="",
                            craft=studio.craft())
    assert p.endswith("the end card shows it.") and "name: ugc-ad-shots" not in p   # the rules, not the header


def test_animation_looks_name_their_material_and_stay_stylised():
    from harness import prompting
    for name, word in (("claymation", "plasticine"), ("anime", "cel-shaded")):
        lk = prompting.look(name)
        assert word in lk["still"] and not lk["real"] and lk["mic"] == ""
    assert "12 fps" in prompting.look("claymation")["motion"]
    assert "Objects keep their weight" not in prompting.motion("a clay fox on a shelf", "hops", "", "static",
                                                               "claymation")


def test_every_drafted_shot_is_told_the_one_setting():
    from harness.gateway import studio
    d = studio._parse_draft('{"lines": ["a"], "setting": "in a dark gravel driveway at dawn, flat blue light", '
                            '"scenes": ["talk: a woman in her car in a dark gravel driveway at dawn, flat blue light", '
                            '"macro: the scraper on the glass | moves: it slides | show: clear glass"]}')
    assert d["scenes"][0].count("gravel") == 1
    assert d["scenes"][1] == ("macro: the scraper on the glass, in a dark gravel driveway at dawn, flat blue light"
                              " | moves: it slides | show: clear glass")


@pytest.mark.studio_queue
def test_a_3d_job_goes_to_the_3d_maker_and_its_model_shows_in_the_grid(tmp_path, monkeypatch):
    import base64 as b64

    from harness.gateway import dashboard
    png = b64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")
    made = []
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda job: made.append("ad") or [])
    monkeypatch.setattr(s, "_make_3d", lambda job: made.append("3d") or [{"file": "m.glb", "poster": "m.jpg"}])
    job = s.submit_3d({"images": [b64.b64encode(png).decode()], "title": "Rose bear"})
    for _ in range(1500):
        if s._job(job["id"])["status"] == "done":
            break
        time.sleep(0.05)
    assert made == ["3d"] and s._job(job["id"])["videos"][0]["file"] == "m.glb"
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "m.glb").write_bytes(b"glTF")
    (tmp_path / "media" / "m.jpg").write_bytes(png)
    items = dashboard.media_items(str(tmp_path))
    assert [(i["kind"], i.get("poster")) for i in items] == [("model", "m.jpg")]


def test_training_takes_a_supplier_gallery_and_refuses_too_few_photos(tmp_path, monkeypatch):
    import base64 as b64

    import pytest

    from harness import productpage
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda job: [])
    monkeypatch.setattr(s, "_make_train", lambda job: [])
    monkeypatch.setattr(studio, "_fetch", lambda u: (_ for _ in ()).throw(studio.StudioError("not an image")))
    monkeypatch.setattr(productpage, "fetch", lambda u, max_photos=3: {"title": "Rose Bear Gift Box", "price": "",
                        "description": "", "photos": [b"p"] * min(max_photos, 12)})
    job = s.submit_train({"image_urls": "https://www.alibaba.com/x/abc"})
    assert job["kind"] == "train" and len(job["photos"]) == 12 and job["name"] == "rosebeargift"
    with pytest.raises(studio.StudioError, match="at least 4"):
        s.submit_train({"images": [b64.b64encode(b"x").decode()]})


@pytest.mark.studio_queue
def test_quick_jobs_route_by_kind_and_need_a_description(tmp_path, monkeypatch):
    import pytest
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda job: [])
    made = []
    monkeypatch.setattr(s, "_make_quick", lambda job: made.append(job["kind"]) or [{"file": "x.png"}])
    with pytest.raises(studio.StudioError, match="describe the music"):
        s.submit_quick({"kind": "music", "prompt": " "})
    with pytest.raises(studio.StudioError, match="unknown kind"):
        s.submit_quick({"kind": "poem", "prompt": "x"})
    job = s.submit_quick({"kind": "music", "prompt": "lofi", "seconds": 999})
    assert job["opts"]["seconds"] == 240
    for _ in range(1500):
        if s._job(job["id"])["status"] == "done":
            break
        time.sleep(0.05)
    assert made == ["music"]


def test_a_game_serves_only_its_own_build(tmp_path):
    import pytest
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda job: [])
    s.jobs.append({"id": "g1", "kind": "game", "status": "done", "to": "", "videos": []})
    b = tmp_path / "games" / "g1" / "game" / "build"
    b.mkdir(parents=True)
    (b / "index.wasm").write_bytes(b"\0asm")
    (tmp_path / "secret.txt").write_text("x")
    assert s.game_file("g1", "index.wasm")[1] == "application/wasm"
    for bad in ("../../../../secret.txt", "nope.js"):
        with pytest.raises(studio.StudioError):
            s.game_file("g1", bad)


def test_a_game_without_a_project_is_an_error_and_a_preset_is_written(tmp_path):
    assert "project.godot" in studio.godot_build(str(tmp_path))
    (tmp_path / "project.godot").write_text("config_version=5\n")

    class R:
        stdout, stderr = "SCRIPT ERROR: Parse Error: x\nERROR: include_filter noise\n", ""
    errs = studio.godot_build(str(tmp_path), run=lambda *a, **k: R())
    assert "Parse Error: x" in errs and "include_filter" not in errs and "no build/index.html" in errs
    assert 'platform="Web"' in (tmp_path / "export_presets.cfg").read_text()


def test_a_game_without_godot_says_so_before_the_model_writes_it(tmp_path, monkeypatch):
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda *a: [], ask=lambda *a: "")
    monkeypatch.setattr(studio, "GODOT", str(tmp_path / "no" / "godot"))
    monkeypatch.setattr(s, "_agent", lambda *a: pytest.fail("the model was asked"))
    with pytest.raises(studio.StudioError, match="need Godot"):
        s._make_game({"id": "g1", "to": "", "prompt": "a game"})


def test_studio_reference_and_voice_inputs(tmp_path, monkeypatch):
    import base64

    import pytest
    monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    ref = base64.b64encode(b"photo").decode()
    for kind in ("clip", "photo"):
        for images in ([], [ref, ref], ["%"], [""]):
            with pytest.raises(studio.StudioError):
                s.submit_quick(dict(kind=kind, prompt="move", images=images))
        job = s.submit_quick(dict(kind=kind, prompt="move", images=[ref], lyrics="my-own-words"))
        assert Path(job["photos"][0]).read_bytes() == b"photo"
        assert "my-own-words" not in str(job)
    with pytest.raises(studio.StudioError):
        s.submit_quick(dict(kind="voice", speaker="unlisted", prompt="hi"))
    with pytest.raises(studio.StudioError):
        s.submit_quick(dict(kind="voice", prompt="x" * 801))
    job = s.submit_quick(dict(kind="voice", speaker="Miles", prompt="Hi", images=[ref]))
    assert job["opts"] == {"speaker": "Miles"} and not job["photos"]


def test_voiceover_keeps_timing_but_no_private_job_files(tmp_path, monkeypatch):
    from pathlib import Path

    from harness import ads
    from harness.gateway import dashboard

    def speak(tools, lines, path, speaker):
        assert tools["voice_ref"] is None and speaker == "Zoey"
        assert lines == ["Hello", "World"]
        Path(path).write_bytes(b"RIFF1234WAVE")
        Path(path + ".job.json").write_text("private")
        return [(0, 0.8), (1, 2)]

    monkeypatch.setattr(ads, "setup", lambda cfg: dict(ming_tts=True, voice_ref="reference"))
    monkeypatch.setattr(ads, "speak", speak)
    monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    job = s.submit_quick(dict(kind="voice", prompt="Hello\nWorld"))
    out, = s._voiceover(job, {}, str(tmp_path))
    item, = dashboard.media_items(str(tmp_path))
    assert item["kind"] == "audio" and item["file"] == out["file"]
    assert item["meta"]["spans"] == [[0, 0.8], [1, 2]]
    assert not list(tmp_path.rglob("*.job.json"))


def test_photo_routing_respects_framing_and_manual_selection():
    import pytest
    both = ["qwen", "ideogram"]
    choose = studio.choose_photo_model
    assert choose("auto", "Macro of red petals", both) == "ideogram"
    assert choose("auto", "Studio packshot", both) == "ideogram"
    assert choose("auto", "wide studio shot with negative space", both) == "qwen"
    assert choose("auto", "on a cafe table", both) == "qwen"
    assert choose("qwen", "hero shot", both) == "qwen"
    assert choose("ideogram", "wide shot", both) == "ideogram"
    assert choose("auto", "close-up", ["qwen"]) == "qwen"
    assert choose("auto", "wide shot", ["ideogram"]) == "ideogram"
    with pytest.raises(studio.StudioError, match="unavailable"):
        choose("ideogram", "hero shot", ["qwen"])
    with pytest.raises(studio.StudioError, match="No product"):
        choose("auto", "hero shot", [])


def test_photo_engines_require_the_owner_switch_and_files(monkeypatch):
    from harness import media, workflows
    monkeypatch.delenv("VAULTONE_IDEOGRAM", raising=False)
    installed = set(workflows.IDEOGRAM) | set(workflows.QWEN_EDIT)
    monkeypatch.setattr(media, "available_models", lambda cfg: installed)
    assert studio.photo_models(None) == []
    assert studio.photo_models({"ideogram": False}) == ["qwen"]
    assert studio.photo_models({"ideogram": True}) == ["qwen", "ideogram"]
    installed.remove(workflows.IDEOGRAM[0])
    assert studio.photo_models({"ideogram": True}) == ["qwen"]


def test_an_agent_written_game_is_sandboxed_and_needs_its_own_key(server):
    """Game code must never share the app's origin: it could read the CSRF token and approve its own Asks."""
    gw = server.gw
    ws = gw.studio.workspace_of("_")
    gw.studio.jobs.append({"id": "g9", "kind": "game", "status": "done", "to": "_", "videos": [], "lines": [],
                           "title": "t", "created": 0})
    b = Path(ws) / "games" / "g9" / "game" / "build"
    b.mkdir(parents=True)
    (b / "index.html").write_text("<script>fetch('/')</script>")
    play = next(j for j in json.loads(server.authed("GET", "/api/studio").body)["jobs"] if j["id"] == "g9")["play"]
    r = server.req("GET", play)                                       # no cookie: the key is the permission
    assert r.status == 200 and r.getheader("Content-Security-Policy").startswith("sandbox allow-scripts")
    assert "allow-same-origin" not in r.getheader("Content-Security-Policy")
    for bad in ("/play/g9/" + "0" * 32 + "/index.html", "/play/g9/index.html", play.replace("g9", "g8", 1)):
        assert server.req("GET", bad).status == 404
    assert "play" not in json.dumps(gw.studio.jobs)                   # the key is never stored


def test_a_product_photo_follows_the_chosen_shot_and_gets_its_texture(tmp_path, monkeypatch):
    import base64
    import io

    import pytest
    from PIL import Image

    from harness import media, workflows
    buf = io.BytesIO()
    Image.new("RGB", (64, 64)).save(buf, "PNG")
    monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    monkeypatch.setattr(studio, "photo_models", lambda cfg: ["ideogram"])
    monkeypatch.setattr(media, "config", lambda home: {})
    monkeypatch.setattr(media, "available_models", lambda cfg: set(workflows.Z_IMAGE + workflows.IDEOGRAM))
    monkeypatch.setattr("importlib.reload", lambda m: m)
    ran = []

    class Client:
        upload = staticmethod(lambda data, name: name)
        fetch = staticmethod(lambda f: b"still")

        def run(self, graph):
            ran.append(graph)
            return [{}]

    def generate(cfg, ws, graph, prompt, meta=None):
        ran.append(graph(Client()))
        return ["media/x.png"]
    monkeypatch.setattr(media, "generate", generate)
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    form = dict(kind="photo", prompt="the mug on a table", images=[base64.b64encode(buf.getvalue()).decode()])
    with pytest.raises(studio.StudioError, match="unknown light: candle"):
        s.submit_quick({**form, "shot": {"light": "candle"}})
    s._make_quick(s.submit_quick({**form, "shot": {"light": "golden hour", "angle": "low"}}))
    still, texture = ran
    asked = still["magic"]["inputs"]["prompt"] if "magic" in still else still["pos"]["inputs"]["text"]
    assert asked.index("looking up at the product") < asked.index("evening sun") < asked.index("exactly the same")
    assert texture["run"]["inputs"]["denoise"] == 0.10 and "evening sun" in texture["pos"]["inputs"]["text"]


BRIEF = {"title": "Night shift", "logline": "x", "medium": "film", "cast": [{"id": "Mia", "look": "a tired waitress in a blue apron"}],
         "place": {"look": "a small roadside diner", "light": "warm lamps"}, "camera": {"lens": "35mm", "palette": "teal and amber"},
         "shots": [{"size": "wide shot", "move": "static", "who": ["mia"], "action": "Mia wipes the counter", "seconds": 4}]}


def test_the_crew_plans_a_film_and_a_bad_plan_is_asked_for_once_more(server):
    gw, said = server.gw, ["no plan today", "Here: " + json.dumps(BRIEF)]
    gw.studio._ask = lambda prompt, images: said.pop(0)
    r = server.authed("POST", "/api/studio/brief", {"idea": "a waitress, late at night", "shots": 1})
    b = json.loads(r.body)["brief"]
    assert r.status == 200 and not said and b["cast"][0]["id"] == "mia" and b["shots"][0]["who"] == ["mia"]
    gw.studio._ask = lambda prompt, images: "still nothing"
    assert server.authed("POST", "/api/studio/brief", {"idea": "x"}).status == 400
    assert server.authed("POST", "/api/studio/brief", {"idea": " "}).status == 400


def test_the_editor_sends_a_plan_back_once_and_the_worse_one_is_dropped(server):
    shots = [{"size": z, "move": "static", "who": ["mia"], "action": "Mia wipes the counter", "seconds": 5} for z in ("wide shot", "medium shot", "close-up")]
    plan, asked = {**BRIEF, "shots": shots}, []
    good = {**plan, "shots": [{**shots[1]}, {**shots[0], "seconds": 6}, {**shots[2], "seconds": 3}]}
    for second, sizes in ((good, "medium shot"), ({**good, "shots": good["shots"][:2]}, "wide shot"), ("no idea", "wide shot"), (plan, "wide shot")):
        said = [json.dumps(plan), json.dumps(second)]
        server.gw.studio._ask = lambda prompt, images, said=said: asked.append(prompt) or said.pop(0)
        r = json.loads(server.authed("POST", "/api/studio/brief", {"idea": "a waitress", "shots": 3}).body)
        assert not said and r["brief"]["shots"][0]["size"] == sizes
        assert ("The editor would change" in r["sheet"]) == (sizes == "wide shot")
    assert "Shot 1 is a wide shot" in asked[1] and "Every shot lasts 5 seconds" in asked[1] and '"Night shift"' in asked[1]


def test_a_film_needs_its_brief_and_an_animation_a_known_style(tmp_path, monkeypatch):
    (tmp_path / "h").mkdir()
    s = studio.Studio(str(tmp_path / "h"), lambda to: str(tmp_path))
    monkeypatch.setattr(s, "_wake", type("W", (), {"set": lambda self: None, "wait": lambda self, t=None: time.sleep(60), "clear": lambda self: None})())
    for bad in ({"kind": "film", "prompt": "x"}, {"kind": "film", "prompt": "x", "brief": {**BRIEF, "shots": BRIEF["shots"] * 9}},
                {"kind": "animation", "prompt": "x", "style": "nope"}, {"kind": "animation", "prompt": "x", "seconds": "long"}):
        try:
            s.submit_quick(bad)
        except studio.StudioError:
            continue
        raise AssertionError(bad)
    film = s.submit_quick({"kind": "film", "prompt": "x", "brief": BRIEF, "shape": "wide"})
    assert film["opts"]["brief"]["shots"][0]["size"] == "wide shot" and film["opts"]["tall"] is False
    assert s.submit_quick({"kind": "animation", "prompt": "x", "seconds": 500})["opts"]["seconds"] == 90


def test_an_animation_is_kept_and_one_without_a_video_is_an_error(tmp_path, monkeypatch):
    (tmp_path / "h").mkdir()
    s = studio.Studio(str(tmp_path / "h"), lambda to: str(tmp_path))
    job = {"id": "a1", "kind": "animation", "to": "", "title": "Octopus", "prompt": "three hearts",
           "opts": {"style": "one line", "seconds": 20, "tall": True, "voice": True}}
    monkeypatch.setattr(s, "_agent", lambda d, task: "I gave up")
    try:
        s._make_animation(job)
        raise AssertionError("no video, no error")
    except studio.StudioError as e:
        assert "I gave up" in str(e)

    def draw(d, task):
        assert "one line" in task and "generate_voice" in task and "1080x1920" in task
        Path(d, "out.mp4").write_bytes(b"0" * 30_000)
        return "done"
    monkeypatch.setattr(s, "_agent", draw)
    assert (tmp_path / "media" / s._make_animation(job)[0]["file"]).is_file()


def test_the_word_finder_answers_plain_words_and_serves_only_its_own_pictures(server):
    words = json.loads(server.authed("GET", "/api/words?q=light%20through%20leaves").body)["words"]
    assert words and {"name", "see", "use", "pic"} <= set(words[0])
    assert server.authed("GET", "/book/..%2Fapp.js").status == 404


@pytest.mark.studio_queue
def test_a_film_stops_at_the_stills_takes_a_touch_up_and_films_only_what_is_missing(tmp_path, monkeypatch):
    from harness import ads, crew, film, media, previz, qa
    from harness import workflows as wf
    did, ran, said = [], [], [{"ok": False, "problem": "two heads", "fix": "One head."}] * 2

    class Comfy:
        def __init__(self, cfg): pass
        def start(self): did.append("start")
        def stop(self): did.append("stop")
        def free(self): did.append("freed")
        def upload(self, data, name): return name
        def run(self, graph): did.append(graph); return ["f"]
        def fetch(self, f): return real.getvalue()
    for name in ("scene", "image", "realism", "ltx"):
        monkeypatch.setattr(wf, name, lambda *a, _n=name, **k: (_n, str(a[2]) if _n == "scene" else "", k.get("extra") or k.get("follow")))
    monkeypatch.setattr(media, "Comfy", Comfy)
    monkeypatch.setattr(media, "available_models", lambda cfg: set())           # without the control model every take edits the mock-up
    monkeypatch.setattr(media, "config", lambda home: {"url": "x"})
    monkeypatch.setattr(ads, "find_ffmpeg", lambda cfg: __file__)
    import io as _io
    real = _io.BytesIO()
    Image.new("RGB", (160, 90), "red").save(real, "PNG")
    monkeypatch.setattr(previz, "character_sheet", lambda *a: real.getvalue())
    monkeypatch.setattr(media, "unload_llms", lambda: None)
    monkeypatch.setattr(media, "_stop_later", lambda: None)
    monkeypatch.setattr(qa, "unload", lambda: None)
    monkeypatch.setattr(qa, "ask", lambda pics, q: {"ok": True, "problem": ""} if "reference sheet" in q else said.pop(0))
    monkeypatch.setattr(media, "see", lambda *a, **k: 'The second. {"best": 2}')

    def run(cmd, **k):                                  # the 3D mock-up and ffmpeg
        ran.append(cmd)
        out = "[]"
        for i in range(2):
            if "--clothe" in cmd:
                Path(cmd[3], f"guide{cmd[-1][0]}.mp4").write_bytes(b"clothed")
            elif "mockup.py" in str(cmd[1]):
                Path(cmd[3], f"mock{i + 1}.png").write_bytes(b"mock")
                Path(cmd[3], f"mock{i + 1}.mp4").write_bytes(b"moving")
                out = '[{"view": {"things": [{"thing": "counter", "share": 0.3, "side": "left"}]}, "people": [{"who": "mia", "x": 0.2, "y": 0.4, "head": 0.1, "sees": "front"}]}, {"view": {"things": []}, "people": []}]'
            elif cmd[-1] != "-":
                Path(cmd[-1]).write_bytes(b"film")
        return type("P", (), {"returncode": 0, "stderr": "" if k.get("text") else b"", "stdout": out if "mockup.py" in str(cmd[1]) else b"png"})()
    monkeypatch.setattr(film.subprocess, "run", run)
    monkeypatch.setattr(film, "length", lambda ff, clip: 4.0)
    monkeypatch.setattr(film.Film, "_sound", lambda self, name, want: None)
    monkeypatch.setattr(studio.importlib if hasattr(studio, "importlib") else __import__("importlib"), "reload", lambda m: m)
    (tmp_path / "h").mkdir()
    s = studio.Studio(str(tmp_path / "h"), lambda to: str(tmp_path))
    two = crew.read(json.dumps({**BRIEF, "shots": [{**BRIEF["shots"][0], "size": "medium shot"}, {**BRIEF["shots"][0], "size": "close-up", "who": []}]}))
    said[1:] = [{"ok": True, "problem": ""}, {"ok": False, "problem": "two heads"}, {"ok": False, "problem": "two heads"}]
    job = s.submit_quick({"kind": "film", "prompt": "Night shift", "brief": two})

    def until(status):
        for _ in range(1500):
            if job["status"] == status:
                return
            time.sleep(.05)
        raise AssertionError(job)
    until("done")
    kinds = [d[0] for d in did if isinstance(d, tuple)]
    drawn = [d for d in did if d[0] == "scene"]             # the empty place; shot 1 in three passes (frame, clothes and room, face), three times; shot 2 gets its room
    assert len(drawn) == 12 and kinds.count("ltx") == 0 and "One head." in drawn[6][1] and job["plan"].endswith(".mp4")
    assert [v["review"] for v in job["videos"]] == ["two heads", ""] and did[-1] == "stop"
    assert "empty place without people" in drawn[0][1] and not drawn[0][2]
    assert "yellow figure" in drawn[1][1] and "Exactly 1 person" in drawn[1][1] and "the counter on the left" in drawn[1][1] and not drawn[1][2]
    assert "on the left" in drawn[2][1] and "The room is the one in image 3" in drawn[2][1] and drawn[2][2] == ["film-cast-mia.png", "film-place.png"]
    assert "Change only the facial features" in drawn[3][1] and drawn[3][2] == ["film-face.png"]
    kept = tmp_path / "films" / job["id"]
    (kept / "take1-2.png").write_bytes(b"the good one")
    assert film.Film(str(kept), {}, "ffmpeg")._best(0) == 2
    with_note = {"job": job["id"], "step": "touch", "shot": 0, "note": "make her smile"}
    for bad in ({**with_note, "note": " "}, {**with_note, "shot": 7}, {**with_note, "step": "explode"}):
        try:
            s.film_step(bad)
        except studio.StudioError:
            continue
        raise AssertionError(bad)
    s.film_step(with_note)
    until("done")
    assert "make her smile" in str(did).lower() and len(job["videos"]) == 2 and (tmp_path / "films" / job["id"] / "still1.before.png").is_file()
    said[:] = [{"ok": True, "problem": ""}, {"ok": False, "problem": "a cup appears", "fix": "The cup is there from the start."}]
    s.film_step({"job": job["id"], "step": "shoot"})
    until("done")
    kinds = [d[0] for d in did if isinstance(d, tuple)]
    # shot 1's still never passed the check, so nothing is painted over its mock-up; shot 2's did
    assert [d[2] for d in did if d[0] == "ltx"] == [None, "film-guide.mp4", "film-guide.mp4"]
    assert kinds.count("ltx") == 3 and "a cup appears" in job["videos"][0]["review"] and "concat=n=2" in [c[c.index("-filter_complex") + 1] for c in ran if "-filter_complex" in c][-1] and kinds.count("scene") == 13 and job["opts"]["filmed"] and job["videos"][0]["file"].endswith(".mp4")


def test_every_picture_in_the_word_book_belongs_to_a_term_and_a_shelf_opens_whole(server):
    from harness import lexicon
    book = Path(studio.__file__).parent / "static" / "book"
    terms = {f"{g}-{n.replace(' ', '-').replace(chr(39), '')}.jpg" for g, names in lexicon.ALL.items() for n in names}
    pics = {p.name for p in book.glob("*.jpg")}
    assert len(pics) > 70 and pics <= terms, pics - terms
    shelf = json.loads(server.authed("GET", "/api/words?q=%23angle").body)["words"]
    assert len(shelf) == len(lexicon.ANGLE) and all(w["pic"] for w in shelf)
    assert server.authed("GET", "/book/" + shelf[0]["pic"]).status == 200


def test_the_drawing_model_is_told_whose_back_it_sees_and_what_is_near(tmp_path):
    from harness import crew, film
    b = crew.read(json.dumps({**BRIEF, "cast": [*BRIEF["cast"], {"id": "ray", "look": "a man with grey hair"}],
                              "shots": [{**BRIEF["shots"][0], "size": "medium shot", "angle": "over the shoulder", "who": ["mia", "ray"]}]}))
    film.Film.begin(str(tmp_path), b, False)
    (tmp_path / "view.json").write_text(json.dumps([{"view": {"things": [{"thing": "counter", "share": .2, "side": "left"}, {"thing": "far wall of the room", "share": .5, "side": "middle"}]},
                                                     "people": [{"who": "mia", "x": .5, "sees": "front", "away": 3}, {"who": "ray", "x": .8, "sees": "back", "away": 1, "pose": "sit"}]}]))
    said = film.Film(str(tmp_path), {}, "ffmpeg")._shaped(0)
    assert "Exactly two people. Large in the foreground on the right, sitting, seen from behind, only the back of the head" in said
    assert "In the middle, facing us: a tired waitress" in said and "Around: a counter, a plain dark wall far behind" in said


def test_a_still_has_only_who_the_camera_sees_and_a_picture_of_hands_no_face(tmp_path):
    from harness import crew, film
    b = crew.read(json.dumps({**BRIEF, "cast": [{"id": "mia", "look": "a waitress with red hair, freckles, a green dress"}, {"id": "ray", "look": "a man with grey hair"}],
                              "shots": [{"size": "medium close-up", "who": ["mia", "ray"], "focus": "mia", "action": "Mia looks up"}, {"size": "extreme close-up", "who": ["mia"], "action": "her fingers open"}]}))
    film.Film.begin(str(tmp_path), b, False)
    (tmp_path / "view.json").write_text(json.dumps([{"people": [{"who": "mia", "x": .5, "sees": "three-quarter left", "away": 2, "in": True}, {"who": "ray", "x": 4, "sees": "front", "away": 3, "in": False}]},
                                                    {"people": [{"who": "mia", "x": .5, "sees": "left", "away": 1, "in": False}]}]))
    f = film.Film(str(tmp_path), {}, "ffmpeg")
    assert "One person. In the middle, in three-quarter view, the head turned to the left, the eyes on something outside the picture on the left: a waitress" in f._shaped(0) and "grey hair" not in f._shaped(0) + f._prompt(0)
    assert "nly hands and forearms, close, of somebody wearing a green dress." in f._shaped(1) and "hair" not in f._shaped(1) and "hands fill the picture" in f._prompt(1)


def test_the_set_names_its_colours():
    from harness.film import colour
    assert [colour(c) for c in ("#7a2222", "#e8dcc0", "#223a55", "#888888", "#5a4632", "#c43a33", "#9ad6b0", "#101010")] == [
        "dark red", "cream", "dark blue", "grey", "brown", "red", "green", "black"]


def test_a_new_head_goes_on_along_the_neck_and_not_through_the_collar():
    from PIL import Image, ImageDraw

    from harness import film

    def take(shift):
        im = Image.new("RGB", (600, 600), "#5a1010")
        d = ImageDraw.Draw(im)
        d.rectangle([90, 400, 510, 600], fill="#4fb5a0")
        d.rectangle([262, 300, 338, 420], fill="#d9a080")
        d.ellipse([210, 130, 390, 340], fill="#e0b090" if shift else "#d9a080")
        d.polygon([(200 + shift, 380), (300 + shift, 470), (250 + shift, 370)], fill="white")
        d.polygon([(400 + shift, 380), (300 + shift, 470), (350 + shift, 370)], fill="white")
        return im
    line = film.seam(take(0), take(28), 300, 235, 143)
    assert max(y for _, y in line) < 370 and min(y for _, y in line) < 150       # under the chin, over the hair


def test_the_phone_sees_what_a_running_job_is_doing(server):
    studio_ = server.gw.studio
    studio_.jobs.append({"id": "20261230-000000-abcd", "kind": "reel", "status": "running", "created": 1, "started": 1, "to": "_", "stage": "Finding the cuts, words and beat", "videos": [], "lines": []})
    said = json.loads(server.authed("GET", "/api/studio").body)["jobs"][0]
    assert said["stage"] == "Finding the cuts, words and beat" == studio_.jobs[-1]["stage"]


def test_long_queue_keeps_current_work_visible(tmp_path):
    s = studio.Studio(str(tmp_path), lambda _: str(tmp_path))
    s.jobs = [{"status": "running"}] + [{"status": "queued"} for _ in range(31)]
    assert s.list()["jobs"] == s.jobs[::-1]


def test_a_long_queue_survives_a_restart(tmp_path):
    s = studio.Studio(str(tmp_path), lambda _: str(tmp_path))
    for i in range(53):
        s.submit_quick({"kind": "image", "prompt": f"scene {i}"})
    assert len(studio.Studio(str(tmp_path), s.workspace_of).jobs) == 53
    for j in s.jobs:
        j["status"] = "done"
    s._save()
    assert len(studio.Studio(str(tmp_path), s.workspace_of).jobs) == 50


def test_the_queue_is_saved_while_another_program_reads_it(tmp_path):
    s = studio.Studio(str(tmp_path), lambda _: str(tmp_path))
    s.submit_quick({"kind": "image", "prompt": "one"})
    with open(s.path, "rb"):
        s.submit_quick({"kind": "image", "prompt": "two"})
    assert len(studio.Studio(str(tmp_path), s.workspace_of).jobs) == 2


def test_games_and_animations_use_the_model_there_is(tmp_path, monkeypatch):
    from types import SimpleNamespace
    started = []
    monkeypatch.setattr("subprocess.run", lambda cmd, **k: started.append(cmd) or SimpleNamespace(stdout='{"text": "done"}', stderr=""))
    row = "  %s: {provider: ollama, model: m, context_length: 8192}\n"
    for names in (["mine"], ["mine", "stack-code"]):
        (tmp_path / "models.yaml").write_text("default: mine\nmodels:\n" + "".join(row % n for n in names))
        assert studio.Studio._agent(SimpleNamespace(home=str(tmp_path), _coder=lambda: studio.Studio._coder(SimpleNamespace(home=str(tmp_path)))), str(tmp_path), "a game") == "done"
    assert "--model" not in started[0] and started[1][started[1].index("--model") + 1] == "stack-code"


def test_a_running_film_and_a_tap_save_the_list_at_the_same_time(tmp_path):
    """The worker says how far it is while the phone adds a job: both wrote one temporary file, and the film ended with an error."""
    import threading
    st = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    st.jobs = [{"id": str(n), "status": "done", "opts": {"note": "x" * 2000}} for n in range(40)]
    wrong, over = [], time.monotonic() + 1.5

    def film():
        try:
            for n in range(10**9):
                if time.monotonic() > over:
                    return
                st.jobs[0][f"fact{n % 50}"] = st.jobs[0].pop(f"fact{(n + 25) % 50}", n)
                st._save()
        except Exception as e:  # noqa: BLE001
            wrong.append(repr(e))

    def phone():
        try:
            while time.monotonic() < over:
                with st._lock:
                    st.jobs[1]["opts"].pop("step", None)
                    st._save()
                    st.jobs[1]["opts"]["step"] = "shoot"
                    st._save()
        except Exception as e:  # noqa: BLE001
            wrong.append(repr(e))
    both = [threading.Thread(target=f) for f in (film, phone)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    assert not wrong and len(studio.Studio(str(tmp_path), lambda to: "").jobs) == 40


def test_a_silent_film_plan_only_needs_ffmpeg(tmp_path, monkeypatch):
    from harness import ads, film
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    job = s.submit_quick({"kind": "film", "prompt": "Night shift", "brief": BRIEF})
    job["opts"]["step"] = "plan"
    monkeypatch.setattr(ads, "setup", lambda cfg: None)
    monkeypatch.setattr(ads, "find_ffmpeg", lambda cfg: str(tmp_path / "ffmpeg"))
    (tmp_path / "ffmpeg").touch()
    monkeypatch.setattr(film.Film, "mock", lambda f: f.write("plan.mp4", b"plan"))
    assert s._make_film(job, {}, str(tmp_path)) == []
    assert job["plan"]


@pytest.mark.studio_queue
@pytest.mark.parametrize("failed", ["running", "done"])
def test_transient_queue_save_error_does_not_stop_the_worker(tmp_path, monkeypatch, failed):
    from types import SimpleNamespace
    with monkeypatch.context() as m:
        m.setattr(studio.threading.Thread, "start", lambda self: None)
        s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    jobs = [s.submit_quick({"kind": "image", "prompt": name}) for name in ("one", "two")]
    waits, made, failures, save = iter([True]), [], [failed], s._save

    def flaky():
        if failures and jobs[0]["status"] == failures[0]:
            failures.pop()
            raise PermissionError("busy")
        save()
    monkeypatch.setattr(s, "_save", flaky)
    monkeypatch.setattr(s, "_make_quick", lambda job: made.append(job["prompt"]) or [])
    monkeypatch.setattr(s, "_wake", SimpleNamespace(wait=lambda timeout: next(waits), clear=lambda: None))
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    with pytest.raises(StopIteration):
        s._worker()
    assert made == ["one", "two"] and [j["status"] for j in s._load()] == ["done", "done"]
