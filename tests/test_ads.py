import io
import json
import os
import re
import subprocess
from pathlib import Path

import httpx
import pytest

from harness import ads, media, prompting, qa

FFMPEG = ads.setup({}) and ads.setup({})["ffmpeg"]
need_ffmpeg = pytest.mark.skipif(not ads.setup({}), reason="ffmpeg + Kokoro not installed")


def _png(w, h, color=(200, 30, 30)):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, "PNG")
    return out.getvalue()


def test_frame_is_vertical_and_never_stretches_the_product():
    from PIL import Image
    im = Image.open(io.BytesIO(ads.frame(_png(400, 400))))
    assert im.size == (1080, 1920)
    assert im.getpixel((540, 840)) == (200, 30, 30)            # the product, fitted, a little above centre
    assert im.getpixel((540, 1850)) != (200, 30, 30)            # the backdrop is the darkened blur


def test_plan_splits_voice_and_tail_into_shots_wan_can_make():
    assert [round(x, 3) for x in ads.plan([(0, 2.0), (2.25, 4.0)], 2)] == [2.125, 3.475]   # cut on the pause
    assert ads.plan([(0, 4.0)], 2) == [2.8, 2.8]                               # no pause: 4.0 s voice + 1.6 s tail, even
    assert len(ads.plan([(0, 20.0)], 2)) == 5                                   # no shot longer than 5 s


def test_captions_hook_quick_chunks_and_price_over_the_last_shot():
    s = ads.captions(["Your dog hates rain.", "This coat keeps them {dry} all walk."], [(0, 1.5), (1.75, 4.0)],
                     "Dog Raincoat", "$19.99", "Link in bio", end=5.6)
    ev = [x for x in s.splitlines() if x.startswith("Dialogue")]
    assert ev[0].split(",")[3] == "Hook" and "Your dog hates rain." in ev[0]
    caps = [e for e in ev if e.split(",")[3] == "Cap"]
    plain = lambda e: re.sub(r"\{[^}]*\}", "", e.split(",,0,0,0,,")[1])           # the styling tags off
    assert [plain(c) for c in caps] == ["This coat keeps", "them (dry) all walk."]  # no ASS injection
    assert caps[0].split(",")[1] == "0:00:01.75" and caps[-1].split(",")[2] == "0:00:04.00"
    assert [e.split(",")[3] for e in ev if e.startswith("Dialogue: 1")] == ["Title", "Price", "Cta"]
    assert all(e.split(",")[2] == "0:00:05.60" for e in ev if e.startswith("Dialogue: 1"))


def test_one_keyword_per_caption_is_highlighted_and_a_number_wins():
    assert ads.hot("keeps them (dry) all walk.") == "{\\1c&H00D7FF&}keeps{\\1c&HFFFFFF&} them (dry) all walk."
    assert "{\\1c&H00D7FF&}$19.99{" in ads.hot("only $19.99 today")
    assert ads.hot("Go now") == "Go now" and ads.hot("wow") == "wow"       # nothing worth a colour


def test_a_long_talking_shot_punches_in_halfway_and_a_cut_gets_a_whoosh():
    assert ads.punch(2.0, True) == "" and ads.punch(4.0, False) == ""
    p = ads.punch(4.0, True)
    assert "gte(t\\,2.000)" in p and "eval=frame" in p and p.endswith(f"crop={ads.W}:{ads.H}")


def test_dispatcher_offers_make_ad_only_when_set_up(tmp_path):
    from harness.tools import Dispatcher
    assert not Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1}).offers("make_ad")
    assert Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1},
                      ads={"ffmpeg": "f", "kokoro_dir": "k"}).offers("make_ad")
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path))
    from harness.web import WebRefused
    with pytest.raises(WebRefused):
        d._photo("http://127.0.0.1:8765/secret.png")                         # same guard as web_fetch
    with pytest.raises(PermissionError):
        d._photo("../outside.png")


_CANDID = dict(prompting.CANDID)


def _fake(tmp_path, monkeypatch, clip_seconds=2):
    monkeypatch.setattr(ads, "PRODUCT_SHEETS", False)          # the product-sheet test turns it on
    monkeypatch.setattr(ads, "PIN_ENDS", False)                # the pinned-clip test turns it on
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", False)
    monkeypatch.setattr(ads, "ALWAYS_TALK", False)              # the always-lip-sync test turns it on
    monkeypatch.setattr(ads, "STILL_ON_FAIL", False)            # the push-in test turns it on
    monkeypatch.setattr(prompting, "CANDID", {})                 # the rule-built still; the candid test turns it on
    monkeypatch.setattr(qa, "describe", lambda png, **kw: "")   # never the live vision model in a test
    monkeypatch.setattr(qa, "bodies", lambda png, **kw: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "physics", lambda shots, **kw: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "placed", lambda product, png, **kw: {"ok": True, "problem": ""})
    if not ads.setup({}):
        pytest.skip("ffmpeg + a voice model (Kokoro, Qwen3-TTS or Ming) not installed")
    ff = ads.setup({})["ffmpeg"]
    monkeypatch.setattr("harness.lipsync.available", lambda cfg: False)   # tests that want SyncNet fake it

    def clip(path, sec):
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc=size=704x1280:rate=24:duration={sec}", "-pix_fmt", "yuv420p", path], check=True)

    def speak(_kd, lines, path, voice="af_heart", speed=1.05):
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=3.0", "-ar", "24000", path], check=True)
        return [(0.0, 1.4), (1.65, 2.8)][:len(lines)]
    monkeypatch.setattr(ads, "speak", speak)
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "unload", lambda *a: None)
    src = tmp_path / "src.mp4"
    clip(str(src), clip_seconds)
    graphs, uploads = [], []

    def handler(req):
        p = req.url.path
        if p == "/system_stats":
            return httpx.Response(200, json={})
        if p == "/upload/image":
            uploads.append(1)
            return httpx.Response(200, json={"name": "frame.png", "subfolder": "", "type": "input"})
        if p == "/prompt":
            graphs.append(json.loads(req.content)["prompt"])
            return httpx.Response(200, json={"prompt_id": f"p{len(graphs)}"})
        if p.startswith("/history/"):
            pid = p.rsplit("/", 1)[1]
            return httpx.Response(200, json={pid: {"status": {"completed": True}, "outputs": {
                "save": {"videos": [{"filename": "v.mp4", "subfolder": "", "type": "output"}]}}}})
        if p == "/view":
            return httpx.Response(200, content=src.read_bytes())
        return httpx.Response(200)
    comfy = media.Comfy({"url": "http://comfy"}, http=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("harness.workflows.missing", lambda have, need: [])
    monkeypatch.setattr("harness.media.available_models", lambda cfg: set())
    return ff, comfy, graphs, uploads


def _check(ff, tmp_path, r):
    out = tmp_path / "ws" / r["video"]
    probe = subprocess.run([ff.replace("ffmpeg.exe", "ffprobe.exe"), "-v", "error", "-show_entries",
                            "stream=codec_type,width,height:format=duration", "-of", "json", str(out)],
                           capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout)
    v = [s for s in info["streams"] if s["codec_type"] == "video"][0]
    assert (v["width"], v["height"]) == (1080, 1920) and any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - r["seconds"]) < 0.2
    assert (tmp_path / "ws" / r["poster"]).stat().st_size > 1000
    meta = json.loads((tmp_path / "ws" / r["video"].replace(".mp4", ".json")).read_text(encoding="utf-8"))
    assert meta["lines"][0] == "Your dog hates rain." and meta["tool"] == "make_ad"
    return meta


@need_ffmpeg
def test_make_ad_realistic_scenes_hook_variants_end_to_end(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                    ["Your dog hates rain.", "This fixes it."], scenes=["dog shakes off rain", "orbit: dog at the door"],
                    hooks=["Rain again?"], title="Dog Raincoat", price="$19.99", music="none",
                    comfy=comfy, unload=lambda: None)
    assert r["clips"] == 2 and len(uploads) == 7 and [_kind(g) for g in graphs] == ["clean", "ideo", "real",
                                                                                     "ideo", "real", "ltx", "ltx"]
    clean, s1, z1, s2, _, m1, m2 = graphs
    assert z1["run"]["inputs"]["denoise"] == 0.15 and "z-image realism" in r["pipeline"]   # a dog: fur gets more texture
    assert "Remove all text" in clean["pos"]["inputs"]["text"]                     # Ideogram strips supplier text
    text = s1["magic"]["inputs"]["prompt"]                                         # ...and shoots the scenes
    assert "dog shakes off rain" in text and "Remove every piece of text" in text and "no device frame" in text
    assert "Dog shakes off rain." in m1["pos"]["inputs"]["text"]                  # a plain shot: its text is the action
    assert "pushes in steadily" in m1["pos"]["inputs"]["text"]                     # first shot: by position
    assert "orbit" not in s2["magic"]["inputs"]["prompt"]                          # the preset is not scene text
    assert "img2" not in s1 and "img2" in s2 and ads.SAME in s2["magic"]["inputs"]["prompt"]   # same dog as shot 1
    assert "arcs halfway around" in m2["pos"]["inputs"]["text"]
    assert m1["empty"]["inputs"]["width"] == 544 and m1["fit"]["inputs"]["height"] == 1920   # LTX at native size
    meta = _check(ff, tmp_path, r)
    assert meta["scenes"][1].startswith("dog at the door") and meta["pipeline"].startswith("ideogram clean")
    assert "ideogram scenes" in meta["pipeline"] and meta["pipeline"].endswith(" + qa") and {q["of"] for q in meta["qa"]} == {"clean", "still", "clip"}
    assert next((tmp_path / "ws" / "media" / "ad-work").iterdir()).joinpath("clean1.png").exists()
    assert [v["hook"] for v in r["variants"]] == ["Your dog hates rain.", "Rain again?"]
    assert r["variants"][1]["video"].endswith("-ad-hook2.mp4") and (tmp_path / "ws" / r["variants"][1]["video"]).exists()


def _kind(g):
    return ("snap" in g and "clean" or "refl" in g and "ideo" or "pos0" in g and "scene" or "it" in g and "talk"
            or "enc" in g and "real" or "avae" in g and "ltx" or "motion")


@need_ffmpeg
def test_without_ideogram_qwen_edit_draws_and_z_image_adds_texture(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    from harness import workflows
    monkeypatch.setattr("harness.workflows.missing", lambda have, need: list(need) if need is workflows.IDEOGRAM else [])
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["dog shakes off rain"], music="none", comfy=comfy, unload=lambda: None)
    assert [_kind(g) for g in graphs] == ["scene", "real", "ltx"]
    assert graphs[1]["run"]["inputs"]["denoise"] == 0.25 and "dog shakes off rain" in graphs[1]["pos"]["inputs"]["text"]
    assert r["pipeline"].startswith("qwen-edit scenes") and "z-image realism" in r["pipeline"]


@need_ffmpeg
def test_qa_redraws_a_bad_still_with_the_critique_and_rerolls_a_bad_clip(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "REAL_FRESH", False)                  # the repair and Wan re-roll mechanics
    said = iter([{"ok": True, "problem": ""},                                     # the clean photo kept the product
                 {"ok": False, "problem": "an extra paw grows out of the coat"}, {"ok": True, "problem": ""},
                 {"ok": False, "problem": "legs melt in frames 3-4"}, {"ok": True, "problem": ""}])
    asked = []
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: asked.append(prompt) or next(said, {"ok": True, "problem": ""}))
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["dog in the rain"], music="none", comfy=comfy, unload=lambda: None)
    assert [_kind(g) for g in graphs] == ["clean", "ideo", "real", "scene", "real", "ltx", "motion"]   # still repaired, clip re-rolled on Wan
    assert "ltx-2.5" in r["pipeline"]
    repair = graphs[3]                                  # Qwen-Edit edits the rejected still, product photo as picture 2
    assert "Make sure this does not happen: an extra paw grows out of the coat" in repair["pos0"]["inputs"]["prompt"]
    assert "Keep the person, pose, set" in repair["pos0"]["inputs"]["prompt"] and "img2" in repair
    assert "text and badges removed" in asked[0] and "dog in the rain" in asked[1] and "frames" in asked[3]
    assert "FIRST image is the real product" in asked[1]
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert [(q["of"], q["try"], q["ok"]) for q in meta["qa"]] == [("clean", 1, True), ("still", 1, False), ("still", 2, True),
                                                                   ("clip", 1, False), ("clip", 2, True)]


@need_ffmpeg
def test_talking_shot_is_lip_synced_per_hook_variant(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                    ["Your dog hates rain.", "This fixes it."], hooks=["Rain again?"], music="none",
                    scenes=["talk: a young woman holds this raincoat up to the camera", "dog in the rain"],
                    comfy=comfy, unload=lambda: None)
    kinds = [_kind(g) for g in graphs]
    # the woman gets a character sheet first (one more ideo graph); her talking still is emptied of the product
    # (a scene edit); a talking clip per hook variant
    assert kinds == ["clean", "ideo", "ideo", "real", "ideo", "real", "ltx", "scene", "ltx", "ltx"]
    assert graphs[7]["pos0"]["inputs"]["prompt"] == ads.EMPTY_EDIT
    assert graphs[8]["sound"]["class_type"] == "SetLatentNoiseMask" and graphs[8]["wav"]["inputs"]["audio"]
    assert "looks straight into the lens" in graphs[2]["magic"]["inputs"]["prompt"]
    assert len(uploads) == 10                 # photo, clean, cast, 2 stills raw and textured, empty-handed still, a wav each
    assert "ltx lip-sync" in r["pipeline"] and len(r["variants"]) == 2
    work = next((tmp_path / "ws" / "media" / "ad-work").iterdir())
    assert (work / "talk1-1.wav").exists() and (work / "talk1-2.wav").exists()


@need_ffmpeg
def test_every_hook_talking_clip_is_synccheck_rerolled_and_shifted(tmp_path, monkeypatch):
    from harness import lipsync
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    crops = []
    monkeypatch.setattr(lipsync, "portrait", lambda cfg, png: (crops.append(1) or b"close", (1, 2, 301, 535)))
    said = iter([{"offset": 9, "conf": 1.2}, {"offset": -2, "conf": 8.1},       # hook 1: off, then good but late
                 {"offset": 0, "conf": 7.5}])                                     # hook 2: good first time
    scored, shifted = [], []
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: scored.append(os.path.basename(wav)) or next(said))
    monkeypatch.setattr(lipsync, "shift", lambda f, video, off, lead: shifted.append((os.path.basename(video), off, lead)))
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                    ["Your dog hates rain.", "This fixes it."], hooks=["Rain again?"], music="none",
                    scenes=["talk: a young woman holds this raincoat up to the camera | moves: she turns and points at "
                            "the sky", "dog in the rain"],
                    comfy=comfy, unload=lambda: None)
    talks = [g["pos"]["inputs"]["text"] for g in graphs if "wav" in g]
    talk = talks[0]
    assert 'lip-sync to the audio, saying: "Your dog hates rain." She blinks' in talk and "turns and points" not in talk
    assert 'saying: "Rain again?"' in talks[-1]                                    # hook 2's clip quotes hook 2's words
    assert [_kind(g) for g in graphs].count("ltx") == 4                     # 2 takes for hook 1, 1 for hook 2, + shot 2
    assert scored == ["talk1-1.wav", "talk1-1.wav", "talk1-2.wav"]          # each hook scored on its own words
    assert shifted == [("clip1-1.mp4", -2, ads.LEAD), ("clip1-2.mp4", 0, ads.LEAD)]   # lead beat cut; hook 1 moved
    assert crops == [1]
    assert next((tmp_path / "ws").rglob("presenter1.png")).read_bytes() == b"close"
    assert any(q.get("crop") == (1, 2, 301, 535) for q in r["qa"])
    sync = [(q["variant"], q["try"], q["ok"]) for q in r["qa"] if q["of"] == "sync"]
    assert sync == [(1, 1, False), (1, 2, True), (2, 1, True)] and "syncnet" in r["pipeline"]
    assert [v["lipsync"] for v in r["variants"]] == [[{"shot": 1, "ok": True, "conf": 8.1, "shifted": -2}],
                                                    [{"shot": 1, "ok": True, "conf": 7.5, "shifted": 0}]]


def test_lipsync_prefers_in_sync_then_confidence():
    from harness import lipsync
    assert lipsync.good({"offset": -3, "conf": 6}) and not lipsync.good({"offset": 0, "conf": 2})
    assert not lipsync.good({"offset": 7, "conf": 9})
    assert lipsync.better({"offset": 7, "conf": 9}, {"offset": 1, "conf": 5.5})
    assert not lipsync.better({"offset": 0, "conf": 8}, {"offset": 0, "conf": 6})


def test_portrait_keeps_headroom_and_skips_ambiguous_or_tight_faces():
    from harness.lipsync import portrait_box
    face = (235, 250, 471, 571)
    size = (768, 1344)
    x, y, r, b = portrait_box(size, [face])
    assert x < face[0] < face[2] < r and y + 70 < face[1] < face[3] < b - 140
    assert abs((r - x) / (b - y) - 9 / 16) < 0.002
    for faces in ([], [face, face], [(10, 100, 200, 380)], [(120, 20, 650, 900)],
                  [(250, 100, 310, 180)], [(150, 800, 400, 1343)]):
        assert portrait_box(size, faces) is None


def test_portrait_uses_pixels_and_falls_back_when_detector_fails(monkeypatch):
    import io
    from types import SimpleNamespace

    from PIL import Image

    from harness import lipsync
    png = _png(768, 1344)
    monkeypatch.setattr(lipsync, "_paths", lambda cfg: ("python", "src"))
    def detect(*args, **kwargs):
        assert kwargs["input"] == png
        return SimpleNamespace(stdout=b'{"faces":[[235,250,471,571]]}')
    monkeypatch.setattr(lipsync.subprocess, "run", detect)
    cropped, box = lipsync.portrait({}, png)
    assert Image.open(io.BytesIO(cropped)).size == (box[2] - box[0], box[3] - box[1])
    monkeypatch.setattr(lipsync.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=b""))
    assert lipsync.portrait({}, png) == (png, None)


def test_camera_presets_by_name_or_position():
    assert ads.camera("crash zoom: a dog", 0, 3) == ("a dog", ads.CAMERAS["crash zoom"])
    assert ads.camera("[Macro]: drops on fabric", 1, 3) == ("drops on fabric", ads.CAMERAS["macro"])
    assert ads.camera("Note: not a preset", 0, 3) == ("Note: not a preset", ads.CAMERAS["push in"])
    assert ads.camera("a dog", 2, 3)[1] == ads.CAMERAS["static"]                    # the price sits on a calm shot


@need_ffmpeg
def test_music_is_mixed_under_the_voice(tmp_path):
    ff = ads.setup({})["ffmpeg"]
    gen = lambda src, out: subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src,
                                           out], cwd=tmp_path, check=True)          # noqa: E731
    gen("testsrc=size=576x1024:rate=32:duration=3", "c.mp4")
    gen("sine=frequency=300:duration=2", "voice.wav")
    gen("sine=frequency=800:duration=5", "music.flac")
    (tmp_path / "fonts").mkdir()
    (tmp_path / "captions.ass").write_text(ads.captions(["Hi."], [(0, 1.0)], "", "", "", 3.0), encoding="utf-8")
    ads.assemble(ff, str(tmp_path), ["c.mp4"], [3.0], "out.mp4", music="music.flac")
    p = subprocess.run([ff.replace("ffmpeg.exe", "ffprobe.exe"), "-v", "error", "-show_entries",
                        "stream=codec_type,channels:format=duration", "-of", "json", str(tmp_path / "out.mp4")],
                       capture_output=True, text=True, check=True)
    info = json.loads(p.stdout)
    assert abs(float(info["format"]["duration"]) - 3.0) < 0.1
    assert [x["channels"] for x in info["streams"] if x["codec_type"] == "audio"] == [2]


@need_ffmpeg
def test_make_ad_falls_back_to_animating_the_photo(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "realistic", lambda cfg: False)
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                    ["Your dog hates rain.", "This fixes it."], title="Dog Raincoat", price="$19.99",
                    clips=2, comfy=comfy, unload=lambda: None)
    assert r["clips"] == 2 and uploads == [1] and len(graphs) == 2
    lat = graphs[0]["latent"]["inputs"]
    assert lat["start_image"] == ["img", 0] and (lat["width"], lat["height"]) == (704, 1280)
    _check(ff, tmp_path, r)


def test_a_shot_splits_into_first_frame_moves_and_what_must_show():
    assert ads.parts("a dog in a hallway") == ("a dog in a hallway.", "", "")
    assert ads.parts("a wet dog in a hallway | moves: it shakes hard, ears flap | show: muddy paw prints") == (
        "a wet dog in a hallway.", "it shakes hard, ears flap.", "muddy paw prints.")
    assert ads.parts("dog at night | headlights sweep past | proof: the trim glows")[1:] == (
        "headlights sweep past.", "the trim glows.")


@need_ffmpeg
def test_structured_shot_feeds_the_still_the_motion_and_the_check(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    asked = []
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: asked.append(prompt) or {"ok": True, "problem": ""})
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["macro: the coat's trim at night | moves: headlights sweep across it | show: the trim glows"],
                music="none", comfy=comfy, unload=lambda: None)
    still = graphs[1]["magic"]["inputs"]["prompt"]
    move = graphs[3]["pos"]["inputs"]["text"]
    assert "the trim glows" in still and still.startswith(ads.FRAMING["macro"]) and "headlights" not in still
    assert "first frame. Headlights sweep across it." in move and "real-time speed" in move   # the action leads
    assert "at night" not in move                      # the still is not re-described: it would be redrawn
    # the still's check asks for the selling point; the clip's asks only about morphs (with the
    # selling point and the supplier photo it failed all 8 good clips)
    clip_qs = [p for p in asked if "frames, in order" in p]
    assert clip_qs and all("the trim glows" not in p for p in clip_qs)
    assert any("the trim glows" in p for p in asked if p not in clip_qs)


def test_the_agent_hears_what_the_check_said_not_a_guess():
    from harness.tools import qa_report
    assert "not run" in qa_report([])
    assert "sync 2: failed its check" in qa_report([{"of": "sync", "shot": 2, "ok": False}])
    assert "every judged take passed" in qa_report([{"of": "still", "shot": 1, "try": 1, "ok": True, "problem": ""}])
    said = qa_report([{"of": "clip", "shot": 4, "try": 1, "ok": False, "problem": "a leg vanishes"},
                      {"of": "clip", "shot": 4, "try": 2, "ok": False, "problem": "faces change"},
                      {"of": "still", "shot": 2, "try": 1, "ok": False, "problem": "x"},
                      {"of": "still", "shot": 2, "try": 2, "ok": True, "problem": ""}])
    assert "clip 4: faces change" in said and "still 2" not in said


@need_ffmpeg
def test_a_clean_photo_that_lost_the_product_falls_back_to_the_original(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    said = iter([{"ok": False, "problem": "the scraper is gone"}] + [{"ok": True, "problem": ""}] * 9)
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: next(said))
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["dog in the rain"], music="none", comfy=comfy, unload=lambda: None)
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert meta["qa"][0] == {"shot": 0, "of": "clean", "try": 1, "ok": False, "problem": "the scraper is gone"}


@need_ffmpeg
def test_a_photo_without_supplier_text_can_skip_the_cleaning_and_is_still_described(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(qa, "describe", lambda png, **kw: "A clear cup with a flat lid.")
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["cup on a table"], music="none", comfy=comfy, unload=lambda: None, clean=False)
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert [_kind(g) for g in graphs] == ["ideo", "real", "ltx"] and "A clear cup with a flat lid" in graphs[2]["pos"]["inputs"]["text"]
    assert graphs[1]["run"]["inputs"]["denoise"] == 0.10             # nobody in the shot: the product's surface stays its own
    assert not meta["pipeline"].startswith("ideogram clean") and meta["spans"] == [[0.0, 1.4]]


def test_refine_graph_is_the_official_iclora_recipe(monkeypatch):
    from harness import media, workflows
    monkeypatch.setattr(media, "available_models", lambda cfg: None)
    monkeypatch.setattr(workflows, "missing", lambda have, want: [])
    g = workflows.refine({}, "in.mp4", 90, 1088, 1920)
    assert g["lora"]["inputs"]["lora_name"] == workflows.REFINE
    assert g["empty"]["inputs"]["length"] == 89 and g["run"]["inputs"]["tile_frames"] == 89
    assert g["guide"]["inputs"]["latent_downscale_factor"] == ["lora", 1]


def test_captions_end_at_sentences_and_never_leave_one_word():
    from harness.ads import chunks
    got = [c[0] for c in chunks("One pass and it's gone. It genuinely changed my whole winter routine.", 0, 4)]
    assert got == ["One pass and", "it's gone.", "It genuinely changed", "my whole winter routine."]
    assert [c[0] for c in chunks("Wow.", 0, 1)] == ["Wow."]


def test_ltx_lip_sync_holds_the_voice_in_both_passes(monkeypatch):
    from harness import media, workflows
    monkeypatch.setattr(media, "available_models", lambda cfg: set(workflows.LTX))
    g = workflows.ltx({}, "face.png", "she talks", 3.0, audio="voice.wav")
    frames = g["empty"]["inputs"]["length"]
    assert g["long"]["inputs"] == {"audio1": ["wav", 0], "audio2": ["quiet", 0], "direction": "after"}
    assert g["cut"]["inputs"]["audio"] == ["long", 0] and g["cut"]["inputs"]["duration"] == frames / 24                       # voice = video length
    assert g["heard"]["inputs"]["audio"] == ["cut", 0]
    assert g["av2"]["inputs"]["audio_latent"] == ["held", 0]                  # refine pass can't re-make it
    assert g["held"]["inputs"] == {"samples": ["s1_split", 1], "mask": ["keep", 0]}
    silent = workflows.ltx({}, "face.png", "a car", 3.0)
    assert "held" not in silent and silent["av2"]["inputs"]["audio_latent"] == ["s1_split", 1]


@need_ffmpeg
def test_finished_ad_plays_at_minus_14_lufs(tmp_path):
    ff = FFMPEG
    run = lambda *a: subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *a], cwd=tmp_path, check=True)
    run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=3", "-pix_fmt", "yuv420p", "c.mp4")
    run("-f", "lavfi", "-i", "sine=frequency=220:duration=3,volume=0.05", "-ar", "24000", "voice.wav")   # quiet voice
    run("-f", "lavfi", "-i", "anoisesrc=d=3:a=0.02", "-ar", "48000", "music.wav")
    (tmp_path / "captions.ass").write_text(ads.captions(["hi there"], [(0, 1.0)], "T", "$1", "Buy", 3.0), "utf-8")
    (tmp_path / "fonts").mkdir()
    ads.assemble(ff, str(tmp_path), ["c.mp4"], [3.0], "ad.mp4", "voice.wav", "captions.ass", "music.wav")
    p = subprocess.run([ff, "-hide_banner", "-i", str(tmp_path / "ad.mp4"), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")
    lufs = float(p.stderr.rsplit("I:", 1)[1].split("LUFS")[0])
    peak = float(p.stderr.rsplit("Peak:", 1)[1].split("dBFS")[0])
    assert abs(lufs - ads.LUFS) < 1.0 and peak <= -0.5


def test_prompts_lead_with_the_action_and_talking_quotes_the_words():

    m = prompting.motion("a man in a red jacket on a beach", "he pours water into a cup, then lifts it",
                         "the cup", "push in")
    assert m.startswith("The man pours water") and "red jacket" not in m and "pushes in steadily toward the man" in m
    assert "water stays gentle" in m and m.count("clearly in view: the cup") == 1
    p = prompting.motion("the heated scraper pressed on frosted glass", "it slides forward, then stops", "", "macro")
    assert p.startswith("The heated scraper slides forward")         # never a bare "It": the still is not described
    t = prompting.talking("a woman in her thirties in a puffy coat", "This one is worth every penny!",
                          "woman, early thirties, neutral American accent, casual")
    assert t.startswith("The woman looks straight into the lens") and "in a neutral American accent" in t
    assert 'saying: "This one is worth every penny!" She blinks' in t and 'eyebrows on "worth"' in t


@need_ffmpeg
def test_shift_drops_the_lead_beat_and_moves_onto_the_voice(tmp_path):
    from harness import lipsync
    def dur(p):
        out = subprocess.run([FFMPEG, "-i", str(p)], capture_output=True, text=True, errors="replace").stderr
        h, m, s = out.split("Duration: ")[1].split(",")[0].split(":")
        return float(s) + 60 * int(m)
    for off, lead, want in ((0, 0.3, 1.7), (-10, 0.3, 2.1), (5, 0.0, 1.8)):
        v = tmp_path / f"c{off}.mp4"
        subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
                        "-pix_fmt", "yuv420p", str(v)], check=True)
        lipsync.shift(FFMPEG, str(v), off, lead)
        assert abs(dur(v) - want) < 0.05, (off, lead, dur(v))


def test_a_look_reaches_the_stills_the_motion_and_the_check(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    bars = []
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: bars.append(prompt) or {"ok": True, "problem": ""})
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["handheld: a fox in a raincoat | moves: it shakes off the rain"], music="none",
                    comfy=comfy, unload=lambda: None, look="animated")
    still = graphs[1]["magic"]["inputs"]["prompt"]
    move = graphs[2]["pos"]["inputs"]["text"]
    assert "3D animated feature film" in still and "Shot on a phone" not in still
    assert move.startswith("Use the provided start image") and "3D animated film footage" in move
    assert all("cartoon look is fine" in b and "real customer's photo" not in b for b in bars[1:]
               if "Look only at the product being shown" not in b)          # the one-object question has no bar
    meta = json.loads(Path(str(tmp_path / "ws" / r["video"]).replace(".mp4", ".json")).read_text(encoding="utf-8"))
    assert meta["look"] == "animated"                  # kept with the video

    assert "aecho" in prompting.LOOKS["ugc"]["mic"] and prompting.LOOKS["studio"]["mic"] == ""
    assert prompting.look("infographic")["real"] is False


def test_a_redrawn_first_shot_keeps_the_person_the_others_were_drawn_from(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "REAL_FRESH", False)                  # the repair and Wan re-roll mechanics
    seen = []

    def ask(images, prompt, **kw):                 # shot 1's first still fails once, everything else passes
        bad = "at the door" in prompt and "It should show" in prompt and not seen
        seen.extend([1] if bad else [])
        return {"ok": not bad, "problem": "six fingers" if bad else ""}
    monkeypatch.setattr(qa, "ask", ask)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["a woman at the door", "the same woman on the porch"], music="none", comfy=comfy,
                unload=lambda: None)
    # the redo of shot 1 edits that still (the same person stays in it) instead of drawing anew
    repair = next(g for g in graphs if "pos0" in g)
    assert "six fingers" in repair["pos0"]["inputs"]["prompt"] and "img2" in repair


def test_effect_words_get_real_physics_and_the_clip_check_looks_for_goo():

    p = prompting.motion("the scraper pressed on frosted glass", "it slides forward, the ice melting behind it",
                         "", "macro")
    assert "nothing oozes" in p
    assert "nothing oozes" not in prompting.motion("a dog on a lawn", "the dog runs", "", "handheld")
    assert "goo" in qa.CLIP and "No visual effects" in ads.SCENE_RULES


@need_ffmpeg
def test_punch_in_and_whooshes_keep_length_and_audio_timing(tmp_path):
    ff = FFMPEG
    run = lambda *a: subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *a], cwd=tmp_path, check=True)
    for n in ("a", "b"):
        run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=24:duration=4", "-pix_fmt", "yuv420p", f"{n}.mp4")
    run("-f", "lavfi", "-i", "sine=frequency=500:duration=8", "-ar", "24000", "voice.wav")
    (tmp_path / "captions.ass").write_text(ads.captions(["hi"], [(0, 1.0)], "", "", "", 8.0), "utf-8")
    (tmp_path / "fonts").mkdir()
    end = ads.assemble(ff, str(tmp_path), ["a.mp4", "b.mp4"], [4.0, 4.0], "ad.mp4", "voice.wav", "captions.ass",
                       talks=[True, False])
    p = subprocess.run([ff, "-hide_banner", "-i", str(tmp_path / "ad.mp4")], capture_output=True, text=True)
    assert end == 8.0 and "Duration: 00:00:08" in p.stderr and "1080x1920" in p.stderr


@need_ffmpeg
def test_each_shot_keeps_its_own_sound_and_no_pause_is_digital_silence(tmp_path):
    import numpy as np
    import soundfile as sf
    ff = FFMPEG
    run = lambda *a: subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *a], cwd=tmp_path, check=True)
    run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=24:duration=2", "-f", "lavfi", "-i",
        "sine=frequency=1000:duration=2,volume=0.3", "-pix_fmt", "yuv420p", "-shortest", "scene.mp4")   # with sound
    run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=24:duration=2", "-pix_fmt", "yuv420p", "talk.mp4")
    run("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "4", "voice.wav")              # a silent voice
    (tmp_path / "captions.ass").write_text(ads.captions(["hi"], [(0, 1.0)], "T", "$1", "Buy", 4.0), "utf-8")
    (tmp_path / "fonts").mkdir()
    ads.assemble(ff, str(tmp_path), ["scene.mp4", "talk.mp4"], [2.0, 2.0], "ad.mp4", "voice.wav", "captions.ass")
    run("-i", "ad.mp4", "-ac", "1", "-ar", "16000", "out.wav")
    a, sr = sf.read(str(tmp_path / "out.wav"))
    tone = lambda x: abs(np.fft.rfft(x)[1000 * len(x) // sr])                  # the scene's 1 kHz
    first, second = a[int(0.2 * sr):int(1.8 * sr)], a[int(2.2 * sr):int(3.8 * sr)]
    assert tone(first) > 20 * tone(second)              # the scene sound plays under its own shot only
    assert 20 * np.log10(np.sqrt(np.mean(second ** 2))) > -80                   # the room is heard, never dead air


def test_ltx_keeps_its_scene_sound_and_a_shot_can_name_it(monkeypatch):
    from harness import media, prompting, workflows
    monkeypatch.setattr(media, "available_models", lambda cfg: set(workflows.LTX))
    plain = workflows.ltx({}, "s.png", "a dog runs", 3.0, 704, 1280)
    talk = workflows.ltx({}, "s.png", "she talks", 3.0, 704, 1280, audio="v.wav")
    assert plain["video"]["inputs"]["audio"] == ["sfx", 0] and plain["sfx"]["inputs"]["samples"] == ["s2_split", 1]
    assert "audio" not in talk["video"]["inputs"] and "sfx" not in talk              # the voice track is the sound
    shot = "macro: the scraper on frosted glass | moves: it slides | sound: plastic scraping on ice | show: clear glass"
    assert ads.sound_of(shot) == "plastic scraping on ice" and "plastic" not in " ".join(ads.parts(shot))
    p = prompting.motion("the scraper on frosted glass", "it slides", "", "macro", sound=ads.sound_of(shot))
    assert p.endswith("Sound: plastic scraping on ice, close and natural; no music, no voices.")


def test_ming_lines_are_timed_on_the_words_whisper_heard():
    import numpy as np

    from harness import tts_ming
    lines = ["I spent ten minutes scraping every morning.", "This one is heated.", "Honestly, so easy."]
    assert tts_ming.script(lines).startswith(lines[0] + " This one")          # short line: no breath after it
    assert "[Breathing] Honestly" not in tts_ming.script(lines)
    assert "[Breathing] This" in tts_ming.script(["one two three four five six seven eight nine.", "This."])
    words = [("I", 0.1, 0.2), ("spent", 0.2, 0.5), ("10", 0.5, 0.8), ("minutes", 0.8, 1.2), ("scraping", 1.2, 1.7),
             ("every", 1.7, 2.0), ("morning.", 2.0, 2.5), ("This", 3.0, 3.2), ("one", 3.2, 3.4), ("is", 3.4, 3.5),
             ("heated.", 3.5, 4.0), ("Honestly,", 4.6, 5.1), ("so", 5.1, 5.3), ("easy.", 5.3, 5.8)]
    assert tts_ming.spans_for(words, lines, 6.0) == [[0.1, 2.5], [3.0, 4.0], [4.6, 5.8]]
    assert tts_ming.spans_for(words[:7] + words[11:], lines, 6.0)[1] == [2.5, 4.6]   # unheard line: between
    said = [("Number", 0.2, 0.5), ("12.", 0.6, 1.1), ("1974", 1.6, 2.4), ("was", 2.5, 2.7), ("cold.", 2.8, 3.2), ("Just", 3.6, 3.8), ("$54", 3.9, 4.4), (".99", 4.4, 5.0)]
    assert tts_ming.spans_for(said, ["Number twelve.", "Nineteen seventy four was cold.", "Just fifty four, ninety nine."], 6.0) == [[0.2, 1.1], [1.6, 3.2], [3.6, 5.0]]  # numbers at the edges
    wav = np.zeros(6000, np.float32)
    wav[1000:2000], wav[2500:3500] = .3, .3
    assert tts_ming.snug([[1.2, 1.9], [2.6, 3.4]], wav, 1000) == [[.97, 2.02], [2.47, 3.52]]                              # heard late, stopped early: the first sound was cut off


def _stills(graphs):
    return [g["magic"]["inputs"]["prompt"] for g in graphs if "magic" in g]


@need_ffmpeg
def test_a_character_sheet_is_drawn_first_and_every_scene_uses_it(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["a woman at the door", "the same woman on the porch"], music="none", comfy=comfy,
                unload=lambda: None)
    sheet, *scenes = [g for g in graphs if "magic" in g]
    text = sheet["magic"]["inputs"]["prompt"]
    assert "turnaround" in text and "a woman at the door" in text and "back view" in text and "no text" in text
    assert "Shot on a phone" in text                                    # the look's still description
    assert (next((tmp_path / "ws" / "media" / "ad-work").iterdir()) / "cast.png").exists()
    assert len(scenes) == 2 and all("img2" in g and ads.SAME in g["magic"]["inputs"]["prompt"] for g in scenes)
    assert "character sheet" in ads.SAME


@need_ffmpeg
def test_no_person_or_animal_means_no_character_sheet(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["the lamp on a table", "the lamp glowing in the dark"], music="none", comfy=comfy,
                unload=lambda: None)
    assert [_kind(g) for g in graphs] == ["clean", "ideo", "real", "ideo", "real", "ltx", "ltx"]
    s1, s2 = _stills(graphs)
    assert "turnaround" not in s1 and ads.SAME not in s1 and "img2" not in graphs[1]   # shot 1 stands alone
    assert ads.SAME in s2                                              # later shots follow shot 1, as before


@need_ffmpeg
def test_each_still_is_specified_like_a_shot(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["talk: a young woman holds this raincoat up to the camera", "macro: the trim at night"],
                music="none", comfy=comfy, unload=lambda: None)
    _, talk, macro = _stills(graphs)
    assert talk.startswith(ads.CAMERA_SPEC["talk"]) and "Eye-level, 26mm" in talk
    assert macro.startswith(ads.FRAMING["macro"]) and ads.CAMERA_SPEC["macro"] not in macro   # FRAMING wins
    assert set(ads.CAMERA_SPEC) == set(ads.CAMERAS)


def test_phonon_voice_follows_the_description():
    assert ads.speaker("woman, early thirties, warm") == "Zoey"
    assert ads.speaker("a man in his forties, his voice low") == "Miles"
    assert ads.speaker("Trevor, casual") == "Trevor"


def test_a_job_comfy_lost_fails_fast_instead_of_waiting_for_the_timeout(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(media.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(media.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))

    def handler(req):
        if req.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "gone"})
        if req.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        return httpx.Response(200, json={})                      # /history: nothing
    c = media.Comfy({"url": "http://comfy"}, http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(RuntimeError, match="lost the job"):
        c.run({}, timeout=3600)
    assert now[0] < 120


def test_a_job_still_in_the_queue_is_waited_for_until_the_timeout(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(media.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(media.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))

    def handler(req):
        if req.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p"})
        if req.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [[1, "p", {}]], "queue_pending": []})
        return httpx.Response(200, json={})
    c = media.Comfy({"url": "http://comfy"}, http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(RuntimeError, match="took longer"):
        c.run({}, timeout=300)
    assert now[0] < 310


@need_ffmpeg
def test_a_failed_clip_reroll_keeps_the_earlier_take_and_records_it(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "REAL_FRESH", False)                  # the repair and Wan re-roll mechanics
    said = iter([{"ok": True, "problem": ""}, {"ok": True, "problem": ""},
                 {"ok": False, "problem": "legs melt in frames 3-4"}])
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: next(said, {"ok": True, "problem": ""}))
    real = comfy.run

    def run(graph, timeout=1800):
        if _kind(graph) == "motion":
            raise RuntimeError("ComfyUI lost the job")
        return real(graph, timeout)
    monkeypatch.setattr(comfy, "run", run)
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["dog in the rain"], music="none", comfy=comfy, unload=lambda: None)
    assert r["video"] and (tmp_path / "ws" / r["video"]).exists()
    assert any("lost the job" in q.get("reroll_failed", "") for q in r["qa"])
    assert r["unresolved"] and r["unresolved"][0]["problem"]                  # the take that ships failed its check: the review says so


def test_the_phonon_engine_reaches_the_worker_with_its_speaker(tmp_path, monkeypatch):
    ran = []

    def fake(args, **kw):
        ran.append((args[2], json.loads(Path(args[3]).read_text(encoding="utf-8"))))
        return subprocess.CompletedProcess(args, 0, stdout='{"spans": [[0, 1]]}', stderr="")
    monkeypatch.setattr(ads.subprocess, "run", fake)
    tools = {"qwen_tts": ("q.exe", "qm"), "ming_tts": ("m.exe", "mm", "code", "wh"), "voice_engine": "phonon"}
    ads.speak(tools, ["Hi."], str(tmp_path / "v.wav"), "a man in his thirties")
    assert ran[0][0].endswith("tts_ming.py") and ran[0][1]["speaker"] == "Miles"   # never a silent fall back to Qwen


def test_agents_video_tools_take_a_look_and_its_physics(tmp_path, monkeypatch):
    from harness import media, workflows
    from harness.tools import Dispatcher
    seen = {}
    monkeypatch.setattr(workflows, "video", lambda cfg, p, s, **kw: seen.update(prompt=p, **kw) or {})
    monkeypatch.setattr(media, "generate", lambda *a, **k: ["media/x.mp4"])
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1})
    d._t_generate_video("A woman pours coffee into a mug", look="documentary", vertical=True)
    assert "gravity" in seen["prompt"] and seen["height"] == 1280
    d._t_generate_video("A clay fox waves", look="claymation")
    assert "gravity" not in seen["prompt"]                     # animation isn't held to real physics
    spec = next(s for s in __import__("harness.tools", fromlist=["x"]).MEDIA_SPECS if s["name"] == "make_ad")
    assert "anime" in spec["parameters"]["properties"]["look"]["enum"]


def test_qa_fix_is_read_and_a_product_is_described_once():
    from harness import qa
    v = qa.verdict('x {"ok": false, "problem": "tape strips", "fix": "a smooth yellow dome"}')
    assert v == {"ok": False, "problem": "tape strips", "fix": "a smooth yellow dome"}
    assert "fix" not in qa.verdict('{"ok": true, "problem": ""}')
    assert qa.describe(b"not an image") == ""


def test_the_product_description_reaches_every_still_and_motion_prompt_and_a_redraw_gets_the_fix(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "REAL_FRESH", False)                  # the repair and Wan re-roll mechanics
    monkeypatch.setattr(qa, "describe", lambda png, **kw: "A yellow dome scraper with a black base ring. Matte.")
    seen = iter([{"ok": True, "problem": ""},                   # the cleaned photo kept the product
                 {"ok": False, "problem": "tape strips", "fix": "The dome is smooth, plain yellow."}])
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: next(seen, {"ok": True, "problem": ""}))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["handheld: a scraper on a frosted windshield | moves: it slides down"], music="none",
                comfy=comfy, unload=lambda: None)
    stills = [g["magic"]["inputs"]["prompt"] for g in graphs if "magic" in g]
    moves = [g["pos"]["inputs"]["text"] for g in graphs if "text" in g.get("pos", {}).get("inputs", {})
             and "magic" not in g and "enc" not in g]
    assert all("exactly this: A yellow dome scraper" in s for s in stills)
    fixed = next(g["pos0"]["inputs"]["prompt"] for g in graphs if "pos0" in g)       # the repair edit
    assert "The dome is smooth, plain yellow." in fixed and "tape strips" not in fixed
    assert any("black base ring, keeps exactly its shape" in m for m in moves)


def test_a_rejected_clip_is_retaken_with_the_checks_fix(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(qa, "still", lambda *a, **k: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "kept", lambda *a, **k: {"ok": True, "problem": ""})
    takes = iter([{"ok": False, "problem": "hand melts", "fix": "The hand keeps a firm grip; the scraper stays rigid."}])
    monkeypatch.setattr(qa, "clip", lambda *a, **k: next(takes, {"ok": True, "problem": ""}))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["handheld: a scraper on a frosted windshield | moves: it slides down"], music="none",
                comfy=comfy, unload=lambda: None)
    moves = [g["pos"]["inputs"]["text"] for g in graphs if "pos" in g and "magic" not in g]
    assert "firm grip" not in moves[0] and "firm grip" in moves[-1] and "melts" not in moves[-1]


def test_material_looks_and_the_hook_moves():

    for k in ("toy", "knitted", "papercraft", "painted", "editorial"):
        lk = prompting.look(k)
        assert set(lk) >= {"about", "still", "motion", "qa", "mic", "real"} and "no text" in lk["still"]
    assert prompting.look("editorial")["real"] and not prompting.look("knitted")["real"]
    frozen = prompting.motion("a woman tosses keys", "the keys fly up", "", "freeze", "ugc")
    assert "Time freezes" in frozen and "fall with gravity" not in frozen
    assert "fall with gravity" in prompting.motion("a woman tosses keys", "the keys fly up", "", "dive", "ugc")
    assert ads.CAMERAS["dive"] and ads.CAMERA_SPEC["freeze"]
    assert ads.camera("dive: a dog in a park", 0, 2)[1] == ads.CAMERAS["dive"]


def test_a_silent_shot_of_a_person_looks_away_from_the_lens(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: {"ok": True, "problem": ""})
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?", "Not now."],
                scenes=["handheld: a man in a work jacket by his van | moves: he scrapes the windshield",
                        "macro: the scraper on frosted glass"], music="none", comfy=comfy, unload=lambda: None)
    stills = [g["magic"]["inputs"]["prompt"] for g in graphs if "magic" in g and "turnaround" not in g["magic"]["inputs"]["prompt"]]
    assert "not at the camera" in stills[0] and "not at the camera" not in stills[1]


@need_ffmpeg
def test_every_looks_grade_runs_in_real_ffmpeg(tmp_path):

    ff = FFMPEG
    run = lambda *a: subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *a], cwd=tmp_path, check=True)  # noqa: E731
    run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=24:duration=1", "-pix_fmt", "yuv420p", "a.mp4")
    run("-f", "lavfi", "-i", "sine=frequency=500:duration=1", "-ar", "24000", "voice.wav")
    (tmp_path / "captions.ass").write_text(ads.captions(["hi"], [(0, 1.0)], "", "", "", 1.0), "utf-8")
    (tmp_path / "fonts").mkdir()
    for name in prompting.LOOKS:
        ads.assemble(ff, str(tmp_path), ["a.mp4"], [1.0], f"{name}.mp4", "voice.wav", "captions.ass",
                     grade=prompting.grade(name))
        assert (tmp_path / f"{name}.mp4").stat().st_size > 1000, name
    assert "noise" not in prompting.grade("claymation") and "noise=alls=11" in prompting.grade("film")


def test_a_product_sheet_is_drawn_checked_and_used_only_when_it_is_the_real_product(tmp_path, monkeypatch):
    for ok in (True, False):
        (tmp_path / str(ok)).mkdir()
        ff, comfy, graphs, uploads = _fake(tmp_path / str(ok), monkeypatch)
        monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: {"ok": True, "problem": ""})
        monkeypatch.setattr(ads, "PRODUCT_SHEETS", True)
        monkeypatch.setattr(qa, "same", lambda a, b, **kw: {"ok": ok, "problem": "" if ok else "no base ring"})
        ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / str(ok) / "ws"), _png(500, 500), ["Rain?"],
                    scenes=["macro: the scraper on frosted glass"], music="none", comfy=comfy, unload=lambda: None)
        prompts = [g["magic"]["inputs"]["prompt"] for g in graphs if "magic" in g]
        assert prompts[0].startswith("A product reference sheet")
        scene = next(g for g in graphs if "magic" in g and g is not graphs[0] and "reference sheet" not in g["magic"]["inputs"]["prompt"])
        assert ("img2" in scene) == ok                      # the sheet rides along as a reference only if it passed


@need_ffmpeg
def test_an_ad_carries_its_ai_label_through_loudness_and_its_end_card_clears_the_ui(tmp_path):
    ff = FFMPEG
    run = lambda *a: subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *a], cwd=tmp_path, check=True)  # noqa: E731
    run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=24:duration=1", "-pix_fmt", "yuv420p", "a.mp4")
    run("-f", "lavfi", "-i", "sine=frequency=500:duration=1", "-ar", "24000", "voice.wav")
    subs = ads.captions(["hi"], [(0, 1.0)], "T", "$9", "Shop", 1.0)
    (tmp_path / "captions.ass").write_text(subs, "utf-8")
    (tmp_path / "fonts").mkdir()
    ads.assemble(ff, str(tmp_path), ["a.mp4"], [1.0], "ad.mp4", "voice.wav", "captions.ass")
    p = subprocess.run([ff, "-hide_banner", "-i", str(tmp_path / "ad.mp4")], capture_output=True, text=True)
    assert "AI-generated" in p.stderr
    import re
    margins = [int(m) for m in re.findall(r"Style: (?:Cap|Title|Price|Cta),.*,(\d+),1\s*$", subs, re.M)]
    assert margins and min(margins) >= 480                     # nothing in TikTok's bottom 25%


def test_a_clip_is_held_to_the_supplier_photo_on_real_looks(tmp_path, monkeypatch):
    monkeypatch.setattr(qa, "frames", lambda *a, **k: [b"f1", b"f2"])
    seen = []
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: seen.append((images, prompt)) or {"ok": True, "problem": ""})
    qa.clip("ff", "c.mp4", 2.0, "a scraper", product=b"real")
    qa.clip("ff", "c.mp4", 2.0, "a clay fox")
    physics, one, checks = seen[0::3], seen[1::3], seen[2::3]   # the narrow questions come first each time
    assert all("Look only at the objects" in p for _, p in physics)
    assert all("Look only at the product being shown" in p for _, p in one)
    assert checks[0][0][0] == b"real" and "exact shape" in checks[0][1]
    assert checks[1][0] == [b"f1", b"f2"] and "exact shape" not in checks[1][1]


def test_every_real_look_names_real_skin():

    for k, v in prompting.LOOKS.items():
        if v["real"]:
            assert "pore" in v["still"].lower(), k


def test_a_flaw_no_take_can_fix_is_judged_on_every_take_and_reported(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "DROP_FAILED_CUTAWAYS", False)
    monkeypatch.setattr(qa, "kept", lambda *a, **k: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "still", lambda *a, **k: {"ok": False, "problem": "six legs"})
    monkeypatch.setattr(qa, "clip", lambda *a, **k: {"ok": False, "problem": "melts"})
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["a dog in the rain"], music="none", comfy=comfy, unload=lambda: None)
    stills = [q for q in r["qa"] if q["of"] == "still"]
    clips = [q for q in r["qa"] if q["of"] == "clip"]
    assert len(stills) == ads.STILL_TRIES and len(clips) == ads.CLIP_TRIES      # the last take is judged too
    assert r["unresolved"] == [{"shot": 1, "of": "still", "problem": "six legs"},
                               {"shot": 1, "of": "clip", "problem": "melts"}]


def test_an_unreadable_check_passes_but_is_marked_through_the_later_questions(monkeypatch):
    assert qa.verdict("I count the legs, then the paws, then")["unread"]
    assert "unread" not in qa.verdict('{"ok": true, "problem": ""}')
    fine, lost, bad = ({"ok": True, "problem": ""}, {"ok": True, "problem": "", "unread": True},
                       {"ok": False, "problem": "melts"})
    asked = []

    def say(v):
        return lambda: asked.append(1) or v
    assert qa.first_fault(say(lost), say(fine)) == lost
    asked.clear()
    assert qa.first_fault(say(lost), say(bad), say(fine)) == bad and len(asked) == 2      # redone anyway: not unread

    def see(error):
        def fail(*a, **k):
            raise error
        return fail
    monkeypatch.setattr(media, "see", see(httpx.ConnectError("no server")))      # no vision model installed
    assert "unread" not in qa.ask([], "x")
    monkeypatch.setattr(media, "see", see(httpx.ReadTimeout("stuck")))
    assert qa.ask([], "x") == lost


def test_a_take_shipped_on_an_unreadable_check_is_listed_once_on_the_ad(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(qa, "kept", lambda *a, **k: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "still", lambda *a, **k: {"ok": True, "problem": ""})
    monkeypatch.setattr(qa, "clip", lambda *a, **k: {"ok": True, "problem": "", "unread": True})
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["a dog in the rain"], music="none", comfy=comfy, unload=lambda: None)
    assert [(u["shot"], u["of"]) for u in r["unresolved"]] == [(1, "clip")]
    assert "not checked" in r["unresolved"][0]["problem"]


def test_a_job_frozen_inside_comfy_restarts_it_and_fails_after_the_stall_window(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(media.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(media.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))

    def handler(req):
        if req.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p"})
        if req.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [[1, "p", {}]], "queue_pending": []})
        return httpx.Response(200, json={})
    c = media.Comfy({"url": "http://comfy"}, http=httpx.Client(transport=httpx.MockTransport(handler)))
    restarted = []
    monkeypatch.setattr(c, "restart", lambda: restarted.append(1))
    monkeypatch.setattr(c, "_log_age", lambda: 10_000.0)                 # nothing logged for hours
    with pytest.raises(RuntimeError, match="froze"):
        c.run({}, timeout=3600)
    assert restarted and media.STALL_AFTER <= now[0] < media.STALL_AFTER + 60
    monkeypatch.setattr(c, "_log_age", lambda: 5.0)                      # busy and logging: never "wedged"
    assert not c._wedged()


@pytest.mark.parametrize("code, ok", [(0, True), (1, False)])
def test_a_refused_kill_is_not_reported_as_a_closed_comfy(monkeypatch, code, ok):
    def run(cmd, **kw):
        out = "  TCP    127.0.0.1:8188    0.0.0.0:0    LISTENING    4321\n" if cmd[0] == "netstat" else ""
        return media.subprocess.CompletedProcess(cmd, 0 if cmd[0] == "netstat" else code, stdout=out)
    monkeypatch.setattr(media.subprocess, "run", run)
    assert media._kill_port("http://127.0.0.1:8188") is ok


OURS = ["ComfyUI\\main.py", "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"]


@pytest.mark.parametrize("argv, running, closes, killed, freed", [
    (OURS, [], True, True, False),                       # left by an earlier gateway: really closed
    (OURS, [[1, "p", {}]], True, False, True),           # someone's job is on it
    (["main.py"], [], True, False, True),                # the user's own ComfyUI
    (OURS, [], False, True, True),                       # it would not go: at least emptied
])
def test_stop_closes_an_idle_comfy_an_earlier_process_left_and_only_frees_any_other(
        monkeypatch, argv, running, closes, killed, freed):
    now, alive, kills, frees = [0.0], [True], [], []
    monkeypatch.setattr(media, "_proc", None)                # this process did not start it
    monkeypatch.setattr(media.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(media.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))

    def kill(url):
        kills.append(url)
        alive[0] = not closes
        return True
    monkeypatch.setattr(media, "_kill_port", kill)

    def handler(req):
        if not alive[0]:
            raise httpx.ConnectError("closed")
        if req.url.path == "/system_stats":
            return httpx.Response(200, json={"system": {"argv": argv}})
        if req.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": running, "queue_pending": []})
        if req.url.path == "/free":
            frees.append(1)
        return httpx.Response(200, json={})
    media.Comfy({"url": "http://127.0.0.1:8188"},
                http=httpx.Client(transport=httpx.MockTransport(handler))).stop()
    assert (bool(kills), bool(frees)) == (killed, freed)
    assert now[0] < 62


def test_breeds_kin_and_jobs_count_as_someone_so_they_get_a_character_sheet():

    assert prompting.subject("a knitted wool dachshund with a round frown stands")[0] == "the dachshund"
    assert prompting.subject("a grandpa scrapes the windshield") == ("the grandpa", "he")
    assert prompting.subject("hands roll out grey felt")[0] == "the subject"      # no one to draw a sheet of
    assert prompting.subject("a mango on a table")[0] == "the subject"


def test_a_real_handheld_shot_is_pinned_to_its_checked_last_frame_and_a_failed_one_is_not(tmp_path, monkeypatch):
    def run(ok_last):
        ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
        monkeypatch.setattr(ads, "PIN_ENDS", True)
        monkeypatch.setattr(qa, "still", lambda png, scene, *a, **k: {
            "ok": ok_last or "A moment later" not in scene, "problem": "water pours"})
        ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["handheld: a dog in the rain | moves: the dog shakes off the water"], look="ugc",
                    music="none", comfy=comfy, unload=lambda: None)
        return [g for g in graphs if any(n.get("class_type") == "LTXVImgToVideoInplace" for n in g.values())]
    pinned = run(True)
    assert pinned and all(any(n["class_type"] == "LTXVAddGuide" for n in g.values()) for g in pinned)
    assert not any(n["class_type"] == "LTXVAddGuide" for g in run(False) for n in g.values())


def test_a_realistic_still_is_the_caption_of_a_real_photo_with_ideograms_prompt_writer_off(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(qa, "describe", lambda png, **kw: "A small yellow dome-shaped heated ice scraper for car "
                                                          "owners. It has a USB-C port.")
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Frost again?", "Done."],
                scenes=["handheld: a tired nurse in teal scrubs at her frosted sedan before sunrise",
                        "talk: the same nurse in her kitchen"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    ideo = [g for g in graphs if "refl" in g]
    assert ideo and not any("magic" in g for g in ideo)                   # the glossy prompt writer is off
    stills = [g for g in ideo if not re.match(r"Remove all text|A character reference", g["pos"]["inputs"]["text"])
              and ads.CANDID_SHEET not in g["pos"]["inputs"]["text"]]
    assert stills and not any("magic" in g for g in stills)                 # the glossy prompt writer is off
    first, talk = (g["pos"]["inputs"]["text"] for g in stills[:2])
    assert first.startswith("Phone photo") and "nurse in teal scrubs" in first
    assert "small yellow dome-shaped heated ice scraper" in first and "USB-C" not in first
    assert ads.SCENE_RULES not in first and "not at the camera" in first
    assert talk.startswith("Front-camera selfie") and "into the lens" in talk


@need_ffmpeg
@pytest.mark.parametrize("on,frame,used", [(True, "a kettlebell on a gym floor", True),
                                           (False, "a kettlebell on a gym floor", False),
                                           (True, "a nurse beside a kettlebell", False)])
def test_a_close_up_gets_the_room_of_the_first_still_only_when_nobody_is_in_the_ad(tmp_path, monkeypatch, on, frame, used):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "CLOSEUP_ROOM", on)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Nervous?", "Come by."],
                scenes=["handheld: " + frame, "macro: the wide handle"], music="none", comfy=comfy,
                unload=lambda: None, clean=False)
    close = next(g for g in graphs if "refl" in g and "wide handle" in g["pos"]["inputs"]["text"])
    assert (ads.SAME_PLACE.strip() in close["pos"]["inputs"]["text"]) is used and ("img2" in close or "ref2" in close) is used


def test_a_still_with_a_look_alike_or_a_two_part_animal_is_rejected_by_the_narrow_question_first(monkeypatch):
    asked = []

    def ask(images, prompt, **kw):
        asked.append(prompt)
        return {"ok": False, "problem": "the look-alike", "fix": "Only one woman."}
    monkeypatch.setattr(qa, "ask", ask)
    assert qa.still(b"png", "a nurse at her car")["fix"] == "Only one woman."
    assert asked == [qa.BODIES]                         # the long checklist never overrides its fix


def test_a_rejected_realistic_still_is_redrawn_fresh_and_its_clip_retaken_on_ltx_never_edited_or_wan(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    verdicts = iter([{"ok": True, "problem": ""}]                                   # the clean check
                    + [{"ok": False, "problem": "six fingers", "fix": "Five fingers."}] * 2 + [{"ok": True, "problem": ""}]
                    + [{"ok": False, "problem": "melts"}] + [{"ok": True, "problem": ""}] * 9)   # still x3, clip x2
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: next(verdicts))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["a dog in the rain"], look="ugc", music="none", comfy=comfy, unload=lambda: None)
    edits = [g for g in graphs if "img2" in g and "refl" not in g and "Fix only this" in json.dumps(g)]
    assert not edits                                                                # no Qwen-Edit repair pass
    assert not any(n.get("class_type", "").startswith("Wan") for g in graphs for n in g.values())
    stills = [g for g in graphs if "refl" in g and not re.match(r"Remove all text", str(g["pos"]["inputs"]["text"]))]
    assert len(stills) >= 3                                       # the rejected still was drawn again, fresh
    assert sum("LTXVImgToVideoInplace" in json.dumps(g) for g in graphs) >= 2       # ...and its clip retaken on LTX


def test_a_close_up_of_the_product_in_use_shows_the_hand_moving_it():
    p = prompting.candid("cinematic", "macro", "the yellow scraper held flat against the frosted windshield", "",
                         "a palm-sized scraper", False)
    assert "hand holding and moving the product is in the frame" in p
    assert "hand" not in prompting.candid("cinematic", "macro", "raindrops bead on the coat fabric", "", "", False)
    # "rubber mat" put a stranger's hand on the kettlebell in both close-ups of an ad
    for still in ("a kettlebell on a rubber mat", "a tap in brushed steel", "a candle in a holder"):
        assert "gripping" not in prompting.candid("ugc", "macro", still, "", "", False)
    assert "gripping" in prompting.candid("ugc", "macro", "a cloth rubbing a pan", "", "", False)


def test_white_cut_puts_the_masked_product_small_on_white():
    from PIL import Image
    im = Image.new("RGB", (100, 100), "green")
    im.paste(Image.new("RGB", (20, 30), "yellow"), (40, 30))
    mk = Image.new("L", (100, 100), 0)
    mk.paste(255, (40, 30, 60, 60))
    b1, b2 = io.BytesIO(), io.BytesIO()
    im.save(b1, "PNG")
    mk.save(b2, "PNG")
    out = Image.open(io.BytesIO(ads.white_cut(b1.getvalue(), b2.getvalue()))).convert("RGB")
    assert out.size == (1024, 1024) and out.getpixel((5, 5)) == (255, 255, 255) and out.getpixel((512, 512)) == (255, 255, 0)
    ys = [y for y in range(1024) if out.getpixel((512, y))[2] < 100]            # yellow: blue channel low
    assert abs((ys[-1] - ys[0]) / 1024 - ads.CUT_SHARE) < 0.02


@need_ffmpeg
def test_the_product_is_cut_out_with_its_own_pixels_and_only_edited_when_something_else_came_with_it(tmp_path,
                                                                                                    monkeypatch):
    from harness import workflows
    real_still = qa.still
    for kept, edits in ((True, 0), (False, 1)):
        ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
        monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
        monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
        monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
        monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
        monkeypatch.setattr(qa, "same_item", lambda a, b, **kw: {"ok": True, "problem": ""})
        said = iter([{"ok": kept, "problem": "" if kept else "a hand holds the glove", "fix": "no hand"}])
        monkeypatch.setattr(qa, "still", lambda png, *a, **kw: next(said, None) or real_still(png, *a, **kw))
        ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / f"ws{kept}"), _png(500, 500), ["Fur again?"],
                    scenes=["handheld: a guy wipes fur off his couch"], look="ugc", music="none", comfy=comfy,
                    unload=lambda: None)
        assert any("bg" in g and g["bg"]["inputs"]["bg_removal_name"] == workflows.CUTTER for g in graphs)
        isolate = [g for g in graphs if "pos0" in g and ads.ISOLATE[:40] in g["pos0"]["inputs"]["prompt"]]
        assert len(isolate) == edits
        if edits:
            assert "no hand" in isolate[0]["pos0"]["inputs"]["prompt"]


def test_a_person_in_a_voiceover_shot_keeps_their_mouth_closed():
    m = prompting.motion("the same woman stands by her car", "she lifts the scraper", "", "static", "cinematic")
    assert "is not speaking: lips stay together" in m
    assert "not speaking" not in prompting.motion("the yellow scraper on the glass", "it slides up", "", "macro",
                                                  "cinematic")
    assert "mouth closed" in prompting.candid("ugc", "handheld", "a nurse at her car", "", "a scraper", False)


@need_ffmpeg
def test_a_failed_cut_out_falls_back_to_its_own_pixels_on_white_and_the_wearer_is_the_ads_own(tmp_path, monkeypatch):
    from harness import workflows
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
    monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
    monkeypatch.setattr(qa, "same_item", lambda a, b, **kw: {"ok": False, "problem": "coat is orange"})
    names = []
    up = comfy.upload
    monkeypatch.setattr(comfy, "upload", lambda data, name: names.append(name) or up(data, name))
    real_still = qa.still
    said = iter([{"ok": False, "problem": "a two-part dog", "fix": "one dog"}])
    monkeypatch.setattr(qa, "still", lambda png, *a, **kw: next(said, None) or real_still(png, *a, **kw))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["handheld: a yellow labrador walks a wet street"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    edits = [g["pos0"]["inputs"]["prompt"] for g in graphs if "pos0" in g and ads.ISOLATE[:40] in g["pos0"]["inputs"]["prompt"]]
    assert len(edits) == 2 and all("its wearer is one labrador." in e for e in edits)
    assert sum(n.endswith("-cut.png") for n in names) == 2      # edited from, then the fallback reference
    assert not any(n.endswith("-alone.png") for n in names)


@need_ffmpeg
def test_a_real_world_ad_with_a_person_always_lip_syncs_one_shot(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "ALWAYS_TALK", True)
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?", "Not now."],
                    scenes=["macro: the scraper on frosted glass",
                            "handheld: a man in a work jacket by his van | moves: he scrapes the windshield"],
                    music="none", comfy=comfy, unload=lambda: None)
    assert "ltx lip-sync" in r["pipeline"]
    work = next((tmp_path / "ws" / "media" / "ad-work").iterdir())
    assert (work / "talk2-1.wav").exists() and not (work / "talk1-1.wav").exists()   # the man talks, not the macro


def test_a_still_with_the_product_asks_where_it_sits_before_the_long_checklist(monkeypatch):
    seen = []
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: seen.append(prompt) or
                        {"ok": "sticker" not in prompt, "problem": "pasted in" if "sticker" in prompt else ""})
    v = qa.still(b"png", "a man by his truck", product=b"real")
    assert not v["ok"] and v["problem"] == "pasted in" and len(seen) == 2 and "like a sticker" in seen[1]


@need_ffmpeg
def test_push_makes_a_still_into_a_clip_of_the_right_length(tmp_path):
    (tmp_path / "s.png").write_bytes(_png(540, 960))
    ads.push(FFMPEG, str(tmp_path / "s.png"), 1.5, str(tmp_path / "c.mp4"))
    probe = subprocess.run([FFMPEG.replace("ffmpeg.exe", "ffprobe.exe"), "-v", "error", "-show_entries",
                            "stream=width,height,nb_frames", "-of", "json", str(tmp_path / "c.mp4")],
                           capture_output=True, text=True, check=True)
    v = json.loads(probe.stdout)["streams"][0]
    assert (v["width"], v["height"]) == (1088, 1920) and int(v["nb_frames"]) == 36


@need_ffmpeg
def test_a_clip_that_fails_every_take_becomes_a_push_in_on_its_still(tmp_path, monkeypatch):
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "DROP_FAILED_CUTAWAYS", False)
    monkeypatch.setattr(ads, "STILL_ON_FAIL", True)
    monkeypatch.setattr(ads, "SETTLE_LAST", False)
    pushed = []
    monkeypatch.setattr(ads, "push", lambda ffmpeg, png, sec, out: pushed.append((png, out)))   # last take stays
    monkeypatch.setattr(qa, "clip", lambda *a, **kw: {"ok": False, "problem": "the scraper slides off the glass",
                                                      "fix": "it stays pressed flat"})
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Frost again?"],
                    scenes=["macro: the scraper on frosted glass"], music="none", comfy=comfy, unload=lambda: None)
    assert pushed[0][0].endswith("scene1.png") and pushed[0][1].endswith("clip1.mp4")
    assert sum(_kind(g) == "ltx" for g in graphs) == ads.CLIP_TRIES
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert not any(u["of"] == "clip" for u in meta.get("unresolved", []))
    assert any(q.get("held_still") for q in meta["qa"])


def test_drop_failed_caps_short_neighbours_and_uses_distant_footage():
    durations = {0: 4.0, 1: 2.1, 3: 2.4}
    dropped, (row,) = ads.drop_failed([[2.0] * 4], durations, [2])
    assert dropped == {2}
    assert [row[i] for i in durations] == pytest.approx([3.5, 2.1, 2.4])
    assert all(row[i] <= limit for i, limit in durations.items())


def test_drop_failed_rolls_back_if_one_hook_is_short():
    lengths = [[1., 2.], [2., 2.]]
    assert ads.drop_failed(lengths, {1: 3.}, [0]) == (set(), lengths)
    assert ads.drop_failed(lengths, {}, [0, 1]) == (set(), lengths)


@pytest.mark.parametrize("seconds, expected", [(3, ["clip2.mp4"]), (2, ["clip1.mp4", "clip2.mp4"])])
def test_failed_cutaway_without_a_presenter(tmp_path, monkeypatch, seconds, expected):
    monkeypatch.setattr(ads, "DROP_FAILED_CUTAWAYS", True)
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch, seconds)
    pushed = []
    monkeypatch.setattr(ads, "push", lambda *args: pushed.append(args))
    monkeypatch.setattr(ads, "STILL_ON_FAIL", True)
    monkeypatch.setattr(ads, "SETTLE_LAST", False)
    monkeypatch.setattr(qa, "clip", lambda ffmpeg, path, *a, **kw:
                        {"ok": False, "problem": "dog is frozen", "fix": "move naturally"}
                        if path.endswith("clip1.mp4") else {"ok": True, "problem": ""})
    assembled = {}
    monkeypatch.setattr(ads, "assemble", lambda ffmpeg, work, clips, lengths, *a, **kw:
                        assembled.update(clips=clips, lengths=lengths))
    monkeypatch.setattr(ads, "poster", lambda *a, **kw: None)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Frost again?"],
                scenes=["dog lying by the door", "dog walking through the yard"], music="none", comfy=comfy,
                unload=lambda: None)
    assert assembled["clips"] == expected
    assert len(pushed) == len(expected) - 1
    assert max(assembled["lengths"]) <= seconds
    assert sum(assembled["lengths"]) == pytest.approx(sum(ads.plan([(0.0, 1.4)], 2)))


def test_a_held_still_shot_and_a_talking_shot_in_one_ad(tmp_path, monkeypatch):
    # the held-still list once reused the name of the product sentence talking shots add: the ad crashed
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "DROP_FAILED_CUTAWAYS", False)
    monkeypatch.setattr(ads, "STILL_ON_FAIL", True)
    monkeypatch.setattr(ads, "SETTLE_LAST", False)
    monkeypatch.setattr(ads, "EMPTY_TALK", False)             # the product sentence is what this test needs
    monkeypatch.setattr(qa, "describe", lambda *a, **kw: "A palm-sized yellow scraper. It has a black base.")
    monkeypatch.setattr(ads, "push", lambda ffmpeg, png, sec, out: None)
    monkeypatch.setattr(qa, "clip", lambda ffmpeg, path, *a, **kw: {"ok": False, "problem": "it slides", "fix": "flat"}
                        if path.endswith("clip2.mp4") else {"ok": True, "problem": ""})
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                    ["Frost again?", "This melts it."], music="none",
                    scenes=["talk: a woman by her frosted car", "macro: the scraper on frosted glass"],
                    comfy=comfy, unload=lambda: None)
    talk = [g for g in graphs if _kind(g) == "ltx" and "wav" in g]
    assert talk and "keeps exactly its shape, size and colour" in talk[-1]["pos"]["inputs"]["text"]
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert any(q.get("held_still") and q["shot"] == 2 for q in meta["qa"])


def test_the_persons_sheet_is_drawn_off_a_blank_card_with_empty_hands_not_the_product_photo(tmp_path, monkeypatch):
    # off the product photo she came out with the scraper stuck to her chest, and every shot copied it
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    cards = []
    monkeypatch.setattr(ads, "blank", lambda: cards.append(1) or _png(64, 64))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Frost again?", "Done."],
                scenes=["talk: a woman in a grey puffer by her frosted car", "macro: the scraper on the glass"],
                look="ugc", music="none", comfy=comfy, unload=lambda: None)
    sheet = next(g for g in graphs if "refl" in g and ads.CANDID_SHEET in g["pos"]["inputs"]["text"])
    assert ads.EMPTY_HANDS in sheet["pos"]["inputs"]["text"]
    assert cards == [1]                                   # one blank card, for the sheet only


def test_a_worn_product_whose_wearer_stays_wrong_is_shown_on_its_own(tmp_path, monkeypatch):
    # the raincoat's supplier dog was a labrador front on a black-and-tan back; every still copied it
    from harness import workflows
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
    monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
    monkeypatch.setattr(qa, "describe", lambda *a, **kw: "A raincoat worn by a medium-sized dog. It has grey piping.")
    items = iter([{"ok": False, "problem": "boots added"}, {"ok": False, "problem": "two-part dog"}])
    monkeypatch.setattr(qa, "same_item", lambda a, b, **kw: next(items, {"ok": True, "problem": ""}))
    names = []
    up = comfy.upload
    monkeypatch.setattr(comfy, "upload", lambda data, name: names.append(name) or up(data, name))
    real_still = qa.still
    said = iter([{"ok": False, "problem": "the mixed animal", "fix": "one dog"}])
    monkeypatch.setattr(qa, "still", lambda png, *a, **kw: next(said, None) or real_still(png, *a, **kw))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["handheld: a yellow labrador walks a wet street"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    prompts = [g["pos0"]["inputs"]["prompt"] for g in graphs if "pos0" in g]
    assert sum(p.startswith(ads.ISOLATE[:40]) for p in prompts) == 2 and ads.GARMENT_ALONE in prompts
    assert any(n.endswith("-alone.png") for n in names)        # the garment alone is every scene's reference


def test_a_product_whose_cut_out_keeps_failing_on_its_wearer_is_shown_on_its_own_without_the_word_worn(tmp_path, monkeypatch):
    # described as "a dog raincoat", never "worn", and the mixed supplier dog went into every still
    from harness import workflows
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
    monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
    monkeypatch.setattr(qa, "describe", lambda *a, **kw: "A dog raincoat in dark grey. It has grey piping.")
    items = iter([{"ok": False, "problem": "boots added"}, {"ok": False, "problem": "two-part dog"}])
    monkeypatch.setattr(qa, "same_item", lambda a, b, **kw: next(items, {"ok": True, "problem": ""}))
    names = []
    up = comfy.upload
    monkeypatch.setattr(comfy, "upload", lambda data, name: names.append(name) or up(data, name))
    real_still = qa.still
    said = iter([{"ok": False, "problem": "the mixed animal", "fix": "one dog"}])
    monkeypatch.setattr(qa, "still", lambda png, *a, **kw: next(said, None) or real_still(png, *a, **kw))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["handheld: a yellow labrador walks a wet street"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    prompts = [g["pos0"]["inputs"]["prompt"] for g in graphs if "pos0" in g]
    assert sum(p.startswith(ads.ISOLATE[:40]) for p in prompts) == 2 and ads.GARMENT_ALONE in prompts
    assert any(n.endswith("-alone.png") for n in names)        # the garment alone is every scene's reference


def test_a_talking_shot_no_take_syncs_becomes_a_closed_mouth_voice_over(tmp_path, monkeypatch):
    # U's closing shot: 3 takes under conf 1 and the worst-looking lips shipped
    from harness import lipsync
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: {"offset": -3, "conf": 0.6})
    shifted = []
    monkeypatch.setattr(lipsync, "shift", lambda f, video, off, lead: shifted.append(off))
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Done."],
                    scenes=["talk: a man in a beanie by his van"], music="none", comfy=comfy, unload=lambda: None)
    ltx = [g for g in graphs if _kind(g) == "ltx"]
    assert len(ltx) == ads.TALK_TRIES + 1 and "wav" not in ltx[-1]        # the quiet take has no voice to follow
    assert "lips closed, saying nothing" in ltx[-1]["pos"]["inputs"]["text"]
    assert shifted == [0] and r["variants"][0]["lipsync"][0]["quiet"]


@need_ffmpeg
def test_aroll_the_presenter_says_a_cutaways_line_and_the_cutaway_keeps_its_first_seconds(tmp_path, monkeypatch):
    # U re-cut: a 4.6 s cutaway was a living photo; 1.8 s of it, then the presenter on camera, read as filmed
    from harness import lipsync
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "AROLL", True)
    monkeypatch.setattr(ads, "BROLL", 0.4)                             # the test voice is short
    monkeypatch.setattr(ads, "MIN_TALK", 0.4)
    monkeypatch.setattr(ads, "MIN_BROLL", 0.4)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: {"offset": 0, "conf": 8.0})
    monkeypatch.setattr(lipsync, "shift", lambda *a: None)
    cut, made = [], []
    real = ads.aroll
    monkeypatch.setattr(ads, "aroll", lambda *a: cut.append(r := real(*a)) or r)
    from harness import workflows
    ltx = workflows.ltx
    monkeypatch.setattr(workflows, "ltx", lambda cfg, img, p, sec, *a, **kw: made.append((sec, kw.get("audio"), p))
                        or ltx(cfg, img, p, sec, *a, **kw))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                ["I used to chip at it every morning, honestly forever.", "Now it just sits there on the glass, and the whole windshield is clear before my coffee is.",
                 "Done."], scenes=["talk: a man in a beanie by his van", "macro: the scraper on frosted glass",
                                   "static: the clear windshield"], music="none", comfy=comfy, unload=lambda: None)
    shots, lens, talks = cut[0]

    talk_still = [g for g in graphs if "wav" in g]
    assert len(talk_still) == 2                                       # shot 1, and the presenter for shot 2's line
    assert shots[1].startswith("clip2") and shots[2] == "aroll2-1.mp4" and lens[1] == ads.BROLL
    assert any(ads.EMPTY_EDIT in json.dumps(g) for g in graphs)       # the A-roll is off an empty-handed still
    assert talks[:3] == [True, False, True] and shots[-1].startswith("clip3")    # the last shot is never cut
    # the shared cutaway is made only as long as the part that ships; the last shot is made whole
    cutaways = [(sec, p) for sec, audio, p in made if audio is None]
    assert cutaways[0][0] == pytest.approx(ads.BROLL + 0.4) and cutaways[-1][0] > ads.BROLL + 0.4
    # and asks only for small real movements; the whole-length last shot keeps its action
    assert cutaways[0][1].startswith("Real phone video") and not cutaways[-1][1].startswith("Real phone video")


def test_aroll_a_line_that_points_at_the_product_stays_on_the_cutaway(tmp_path, monkeypatch):
    # "Look at the reflective piping" was said by the presenter in an empty hallway
    from harness import lipsync
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    for k, v in (("BROLL", 0.4), ("MIN_TALK", 0.4), ("MIN_BROLL", 0.4)):
        monkeypatch.setattr(ads, k, v)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: {"offset": 0, "conf": 8.0})
    monkeypatch.setattr(lipsync, "shift", lambda *a: None)
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                ["I used to chip at it every morning, honestly forever.", "Look at the glass now, the whole windshield is clear before my coffee is.",
                 "Done."], scenes=["talk: a man in a beanie by his van", "macro: the scraper on frosted glass",
                                   "static: the clear windshield"], music="none", comfy=comfy, unload=lambda: None)
    assert len([g for g in graphs if "wav" in g]) == 1                 # shot 1 only


@need_ffmpeg
def test_a_clip_that_fails_every_take_ends_on_small_movements_and_ships_moving(tmp_path, monkeypatch):
    # the check failed every take of every raincoat cutaway (mostly "a leg bends backward"), and each went
    # out as a zoom on its still; small-movement takes read as phone footage in testing
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "DROP_FAILED_CUTAWAYS", False)
    monkeypatch.setattr(ads, "STILL_ON_FAIL", True)
    pushed = []
    monkeypatch.setattr(ads, "push", lambda *a: pushed.append(a))
    monkeypatch.setattr(qa, "clip", lambda *a, **kw: {"ok": False, "problem": "a leg bends backward", "fix": "x"})
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                    scenes=["handheld: a dog in a raincoat on gravel | moves: it shakes hard, ears flapping"],
                    music="none", comfy=comfy, unload=lambda: None)
    takes = [g["pos"]["inputs"]["text"] for g in graphs if _kind(g) == "ltx"]
    assert len(takes) == ads.CLIP_TRIES and "shakes" in takes[0] and "Real phone video" in takes[-1] and "Real phone video" not in takes[0]
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert not pushed and not any(q.get("held_still") for q in meta["qa"])
    assert any(u["of"] == "clip" for u in meta["unresolved"])        # still reported


def test_a_cut_out_with_something_besides_the_product_is_cut_again(tmp_path, monkeypatch):
    # the gloves' supplier cat stood beside the mitt; the checklist passed it in all 5 A/B ads (a sticker cat
    # in every scene)
    from harness import workflows
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
    monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
    said = iter([{"ok": False, "problem": "a cat", "fix": "only the mitt on one hand, on white"}])
    monkeypatch.setattr(qa, "alone", lambda png, **kw: next(said, {"ok": True, "problem": ""}))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Fur everywhere?"],
                scenes=["handheld: a woman wipes her sofa with the mitt"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    prompts = [g["pos0"]["inputs"]["prompt"] for g in graphs if "pos0" in g]
    again = [p for p in prompts if p.startswith(ads.ISOLATE[:40])]
    assert len(again) == 1 and "only the mitt on one hand" in again[0]


def test_a_clip_whose_product_turns_into_another_object_fails(monkeypatch):
    # the flat mitt became a five-fingered glove on screen and the clip check passed it
    monkeypatch.setattr(qa, "frames", lambda *a, **k: [b"f1", b"f2"])
    monkeypatch.setattr(qa, "ask", lambda images, prompt, **kw: {"ok": False, "problem": "it becomes a glove"}
                        if "Look only at the product being shown" in prompt else {"ok": True, "problem": ""})
    v = qa.clip("ff", "c.mp4", 2.0, "")
    assert not v["ok"] and "glove" in v["problem"]


def test_when_every_cut_out_fails_one_with_nothing_extra_beats_the_supplier_pixels(tmp_path, monkeypatch):
    # the supplier cut-out had a cat; the redos had none but failed the checklist, and the cat shipped
    from harness import workflows
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
    monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
    monkeypatch.setattr(qa, "describe", lambda *a, **kw: "A grooming mitt. It has a mesh pad.")
    said = iter([{"ok": False, "problem": "a cat", "fix": "only the mitt"}])
    monkeypatch.setattr(qa, "alone", lambda png, **kw: next(said, {"ok": True, "problem": ""}))
    real_still = qa.still
    flaws = iter([{"ok": False, "problem": "studio lighting"}] * 2)
    monkeypatch.setattr(qa, "still", lambda png, scene, *a, **kw: next(flaws, None) or real_still(png, scene, *a, **kw)
                        if scene == ads.CUTOUT_SCENE else real_still(png, scene, *a, **kw))
    names = []
    up = comfy.upload
    monkeypatch.setattr(comfy, "upload", lambda data, name: names.append(name) or up(data, name))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Fur everywhere?"],
                scenes=["handheld: a woman wipes her sofa with the mitt"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    assert any(n.endswith("-alone.png") for n in names) and not any(n.endswith("-cut.png") for n in names[-3:])


def test_a_garment_shown_alone_is_put_back_on_one_animal_of_the_kind_the_ad_names(tmp_path, monkeypatch):
    # with the coat alone as the reference, one ad drew a retriever, a labrador and a brown mixed dog
    from harness import workflows
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    monkeypatch.setattr(ads, "ISOLATE_PRODUCT", True)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.CUTTER})
    monkeypatch.setattr(ads, "white_cut", lambda photo, mask: _png(300, 300))
    monkeypatch.setattr(qa, "describe", lambda *a, **kw: "A raincoat worn by a dog. It has grey piping.")
    items = iter([{"ok": False, "problem": "two-part dog"}, {"ok": False, "problem": "two-part dog"}])
    monkeypatch.setattr(qa, "same_item", lambda a, b, **kw: next(items, {"ok": True, "problem": ""}))
    real_still = qa.still
    said = iter([{"ok": False, "problem": "the mixed animal", "fix": "one dog"}])
    monkeypatch.setattr(qa, "still", lambda png, *a, **kw: next(said, None) or real_still(png, *a, **kw))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500), ["Rain again?"],
                scenes=["handheld: a yellow labrador walks a wet street"], look="ugc", music="none", comfy=comfy,
                unload=lambda: None)
    prompts = [g["pos0"]["inputs"]["prompt"] for g in graphs if "pos0" in g]
    assert ads.GARMENT_ALONE in prompts and ads.DRESS.format(kind="yellow labrador") in prompts


def test_every_shot_sways_like_a_handheld_phone_without_leaving_the_frame():
    # 10 of 12 shots had a dead-still camera, whatever the prompt said, and the ad read as photos
    import re as _re
    tails = [ads.hand(i) for i in range(4)]
    assert len(set(tails)) == 4                                   # each shot sways its own way
    for t in tails:
        big_w, big_h = map(int, _re.search(r"scale=(\d+):(\d+)", t).groups())
        reach = [sum(float(a) for a in _re.findall(r"([\d.]+)\*sin", ax)) for ax in t.split(":x=")[1].split(":y=")]
        assert reach[0] <= (big_w - ads.W) / 2 and reach[1] <= (big_h - ads.H) / 2   # never shows an edge
        assert "t" in t.split(":x=")[1]                                               # it moves over time


@need_ffmpeg
def test_a_cut_short_cutaway_with_an_action_does_its_first_beat_calmly(tmp_path, monkeypatch):
    from harness import lipsync
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "AROLL", True)
    monkeypatch.setattr(ads, "BROLL", 0.4)                             # the test voice is short
    monkeypatch.setattr(ads, "MIN_TALK", 0.4)
    monkeypatch.setattr(ads, "MIN_BROLL", 0.4)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: {"offset": 0, "conf": 8.0})
    monkeypatch.setattr(lipsync, "shift", lambda *a: None)
    cut, made = [], []
    real = ads.aroll
    monkeypatch.setattr(ads, "aroll", lambda *a: cut.append(r := real(*a)) or r)
    from harness import workflows
    ltx = workflows.ltx
    monkeypatch.setattr(workflows, "ltx", lambda cfg, img, p, sec, *a, **kw: made.append((sec, kw.get("audio"), p))
                        or ltx(cfg, img, p, sec, *a, **kw))
    ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                ["I used to chip at it every morning, honestly forever.", "Now it just sits there on the glass, and the whole windshield is clear before my coffee is.",
                 "Done."], scenes=["talk: a man in a beanie by his van", "macro: the scraper on frosted glass | moves: a hand pushes the scraper up the glass, then lifts it away",
                                   "static: the clear windshield"], music="none", comfy=comfy, unload=lambda: None)
    shots, lens, talks = cut[0]

    cutaways = [p for sec, audio, p in made if audio is None]
    # "stay still" cutaways barely moved and the ad read as photos
    assert "A hand pushes the scraper up the glass, slowly and calmly." in cutaways[0] and "lifts" not in cutaways[0]



@need_ffmpeg
def test_a_cutaway_no_take_could_make_is_said_by_the_presenter_not_held_as_a_photo(tmp_path, monkeypatch):
    # an ad held 3 of its 4 cutaways as photos and read as a montage
    from harness import lipsync
    ff, comfy, graphs, uploads = _fake(tmp_path, monkeypatch)
    monkeypatch.setattr(ads, "AROLL", True)
    monkeypatch.setattr(ads, "SETTLE_LAST", False)
    monkeypatch.setattr(ads, "BROLL", 0.4)
    monkeypatch.setattr(ads, "MIN_TALK", 0.4)
    monkeypatch.setattr(ads, "MIN_BROLL", 0.4)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: {"offset": 0, "conf": 8.0})
    monkeypatch.setattr(lipsync, "shift", lambda *a: None)
    monkeypatch.setattr(qa, "clip", lambda *a, **kw: {"ok": False, "problem": "a hand fused to the paw", "fix": "x"})
    pushed, cut = [], []
    monkeypatch.setattr(ads, "push", lambda *a: pushed.append(a))
    real = ads.aroll
    monkeypatch.setattr(ads, "aroll", lambda *a: cut.append(r := real(*a)) or r)
    r = ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                    ["Winter walks crack their paws, every single year.", "This stick swipes on clean.", "Done."],
                    scenes=["talk: a woman in a winter coat crouched in the snow",
                            "macro: a hand swipes the balm stick across a dog's paw pad",
                            "static: the dog walks on the snowy path"], look="ugc", music="none", comfy=comfy,
                    unload=lambda: None)
    shots, lens, talks = cut[0]
    assert not pushed                                                   # no shot is a photo
    assert shots == ["clip1-1.mp4", "aroll2-1.mp4", "aroll3-1.mp4"] and all(talks)
    meta = json.loads((tmp_path / "ws" / (r["video"][:-4] + ".json")).read_text())
    assert sum(bool(q.get("presenter_instead")) for q in meta["qa"]) == 2



@pytest.fixture(autouse=True)
def _ideogram_allowed(monkeypatch):
    """These tests cover the Ideogram path; ideogram_ok() itself is tested below."""
    monkeypatch.setenv("VAULTONE_IDEOGRAM", "noncommercial")


def test_ideogram_is_off_for_ads_unless_the_owner_says_noncommercial(monkeypatch):
    from harness import ads as a
    monkeypatch.delenv("VAULTONE_IDEOGRAM")
    assert a.ideogram_ok() is False
    monkeypatch.setenv("VAULTONE_IDEOGRAM", "NonCommercial")
    assert a.ideogram_ok() is True
    monkeypatch.delenv("VAULTONE_IDEOGRAM")
    assert a.ideogram_ok({"ideogram": True}) is True and a.ideogram_ok({}) is False


def test_without_the_big_models_a_phone_photo_still_stands_upright():
    """The simple ad took the photo as it was stored: on its side."""
    from types import SimpleNamespace

    from PIL import Image
    side = Image.new("RGB", (400, 200), "white")
    side.paste("red", (0, 0, 60, 200))                         # what the phone stored on the left is the top of what it shows
    (exif := side.getexif())[274] = 6
    side.save(out := io.BytesIO(), "JPEG", exif=exif)
    sent = []
    a = SimpleNamespace(c=SimpleNamespace(upload=lambda data, name: sent.append(data) or name), ideo=False, real=False, name="x", have=set(), shots=[], can_talk=False, desc="", n=0,
                        frames=[], actions=[], shows=[], sounds=[], keys=[], look="ugc", motion="", style={}, work="", photos=[], talks=[])
    ads._photos(a, out.getvalue(), [], True)
    im = Image.open(io.BytesIO(sent[0])).convert("RGB")
    column = [im.getpixel((ads.W // 2, y)) for y in range(0, ads.H, 4)]
    first = next(p for p in column if p[0] > 200)              # the photo itself, above it only its dark copy
    assert first[1] < 80 and sum(p[0] > 200 for p in column) * 4 > ads.H * .5


def test_missing_voice_setup_explains_what_to_install(tmp_path):
    with pytest.raises(ValueError, match="ffmpeg.*voice"):
        ads.speak(None, ["Hi"], str(tmp_path / "voice.wav"))
