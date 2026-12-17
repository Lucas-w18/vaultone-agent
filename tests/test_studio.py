"""Studio: an ad made from the phone, start to finish, and the post log it feeds."""
import base64
import csv
import io
import json
import time
from pathlib import Path

from PIL import Image

from harness.gateway import studio
from tests.test_dashboard import INCOME, MIND, _agent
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


def test_draft_make_post_kit_and_results_log(server, tmp_path):
    gw = server.gw
    ws = tmp_path / "ws"
    (ws / "playbook").mkdir(parents=True)
    (ws / "playbook" / "ads.md").write_text("Hooks first.", encoding="utf-8")
    model = next(iter(gw.registry.models))
    _agent(Path(gw.project.home), "income", INCOME.format(ws=str(ws).replace("\\", "/")).replace("model: m", f"model: {model}"))
    _agent(Path(gw.project.home), "mind", MIND)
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
    assert j["default"] == "income" and "mind" not in j["targets"] and "TikTok" in j["where"]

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
    rows = list(csv.DictReader(open(ws / "research" / "results.csv", encoding="utf-8")))
    assert rows[0]["url"].endswith("/video/1") and rows[0]["product"] == "Dog Raincoat" and rows[0]["platform"] == "TikTok"
    assert server.authed("POST", "/api/studio/posted", {**p, "url": "javascript:x"}).status == 400


def test_studio_refuses_what_it_should(server, tmp_path):
    gw = server.gw
    _agent(Path(gw.project.home), "mind", MIND)
    assert server.authed("POST", "/api/studio/make", {"lines": "hi"}).status == 400            # no photo
    assert server.authed("POST", "/api/studio/make", {"images": [_jpeg()]}).status == 400      # no lines
    assert server.authed("POST", "/api/studio/make", {"images": [_jpeg()], "lines": "hi", "to": "mind"}).status == 403
    assert server.authed("POST", "/api/studio/make", {"images": ["not base64!"], "lines": "hi"}).status == 400
    assert server.req("GET", "/api/studio").status == 401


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


def test_a_3d_job_goes_to_the_3d_maker_and_its_model_shows_in_the_grid(tmp_path, monkeypatch):
    import base64 as b64

    from harness.gateway import dashboard
    png = b64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")
    made = []
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path), make=lambda job: made.append("ad") or [])
    monkeypatch.setattr(s, "_make_3d", lambda job: made.append("3d") or [{"file": "m.glb", "poster": "m.jpg"}])
    job = s.submit_3d({"images": [b64.b64encode(png).decode()], "title": "Rose bear"})
    for _ in range(100):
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
    for _ in range(100):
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
        job = s.submit_quick(dict(kind=kind, prompt="move", images=[ref], lyrics="private"))
        assert open(job["photos"][0], "rb").read() == b"photo"
        assert "private" not in str(job)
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
