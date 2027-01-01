import base64
import json
import os
import subprocess
import sys

import pytest

from harness import clip_edit, media, phone_edit
from harness.gateway import studio
from harness.paths import find_ffmpeg

FF = find_ffmpeg(None)


def test_a_script_is_held_to_the_clips_it_was_given():
    shots = [{"clip": 1, "from": 0, "say": "He said it was fine."}, {"clip": 2, "from": 3, "to": 5, "own": True}, {"clip": 1, "from": 4, "say": "It was not."}]
    assert clip_edit.faults({"hook": "never trust a quiet man", "shots": shots}, [8, 6], 3, 6) == []
    wrong = [{"clip": 3, "from": 0, "say": "x"}, {"clip": 1, "from": 9, "say": "x"}, {"clip": 2, "from": 1, "own": True}, {"clip": 1, "from": 1, "say": ""}, {"clip": 1, "from": 1.2, "say": "x"}, {"clip": "one"}]
    said = " ".join(clip_edit.faults({"shots": wrong}, [8, 6], 1, 5))
    for part in ("6 shots", "no clip 3", "only 8.0 seconds", "own sound", "1 to 14 words", "same moment", "clip number", "hook"):
        assert part in said


def test_a_long_clip_is_seen_whole_and_a_short_one_closely():
    assert len(clip_edit.times(4)) == 8 and len(clip_edit.times(600)) == 60 and clip_edit.times(600)[-1] > 590


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_clips_become_upright_shots_as_long_as_their_lines(tmp_path, monkeypatch):
    wide = str(tmp_path / "wide.mp4")
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=3", "-f", "lavfi", "-i", "sine=d=3", "-pix_fmt", "yuv420p", wide], check=True)
    monkeypatch.setattr(media, "config", lambda home: {"edit_model": "mine"})
    monkeypatch.setattr(clip_edit, "find_ffmpeg", lambda cfg: FF)
    monkeypatch.setattr(clip_edit.Cut, "heard", lambda self, c: [["Look", 1.0, 1.3], ["here", 1.4, 1.8]])
    c = clip_edit.Cut(str(tmp_path / "out"), str(tmp_path), "a wish", [wide], say=lambda x: None)
    asked = []
    monkeypatch.setattr(media, "see", lambda model, text, pictures, **k: asked.append((model, len(pictures))) or json.dumps(
        {"about": "a test card", "moments": [{"from": 0, "to": 1.4, "see": "bars", "kind": "screen", "x": .5}, {"from": 1.5, "to": 3, "see": "more", "kind": "scene", "x": 1}]}))
    seen = c.watch()
    assert asked == [("mine", 1)] and seen[0]["w"] == 640 and seen[0]["sound"] and "said: [1.0] Look here" in c.told(seen)
    s = {"shots": [{"clip": 1, "from": .2, "say": "one two"}, {"clip": 1, "from": 1, "to": 1.8, "own": True}, {"clip": 1, "from": 2.6, "say": "the end"}]}
    c.cut(s, seen, [(0, .7), (1, 1.6)])
    assert s["shots"][1]["say"] == "Look here"
    size = [c.measure(c.at(f"shot{i}.mp4")) for i in (1, 2, 3)]
    assert all((x["w"], x["h"]) == (1080, 1920) for x in size) and [x["sound"] for x in size] == [False, True, False]
    assert abs(size[0]["seconds"] - 1.5) < .1 and abs(size[2]["seconds"] - 2.2) < .1                  # the last look lasts, though its clip ends at 3 s
    with pytest.raises(ValueError):
        c.measure(__file__)
    assert os.path.isfile(c.at("clips.json"))


@pytest.mark.skipif(not FF, reason="needs ffmpeg")
def test_an_hdr_clip_from_a_phone_keeps_its_colours(tmp_path, monkeypatch):
    if b"zscale" not in subprocess.run([FF, "-hide_banner", "-filters"], capture_output=True).stdout:
        pytest.skip("this ffmpeg has no zscale")
    hdr = str(tmp_path / "hdr.mp4")
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "color=red:s=360x640:r=30:d=2", "-vf", "zscale=tin=bt709:min=bt709:pin=bt709:rin=tv:t=arib-std-b67:m=2020_ncl:p=2020:r=tv,format=yuv420p10le",
                    "-c:v", "libx265", "-x265-params", "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc", hdr], check=True)
    monkeypatch.setattr(media, "config", lambda home: {})
    monkeypatch.setattr(clip_edit, "find_ffmpeg", lambda cfg: FF)
    c = clip_edit.Cut(str(tmp_path / "out"), str(tmp_path), "a wish", [hdr], say=lambda x: None)
    seen = [{**c.measure(hdr), "words": []}]
    assert seen[0]["hdr"]
    c.cut({"shots": [{"clip": 1, "from": 0, "say": "one"}]}, seen, [(0, .5)])
    r, g, b = c.ff("-i", c.at("shot1.mp4"), "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-")[:3]
    assert r > 170 and g < 70 and b < 70


def test_clips_from_the_phone_go_to_the_editor_and_come_back_as_one_video(tmp_path, monkeypatch):
    monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    sent = {"video": base64.b64encode(b"\0\0\0\x20ftypisom" + b"x" * 20_000).decode()}
    names = [s.keep_clip(sent)["clip"] for _ in range(2)]
    for wrong in ([], ["../../x.mp4"], ["0" * 32 + ".mp4"], names * 7, "x"):
        with pytest.raises(studio.StudioError):
            s.submit_quick({"kind": "cut", "prompt": "funny", "clips": wrong})
    with pytest.raises(studio.StudioError):
        s.keep_clip({"video": base64.b64encode(b"MZ" + b"x" * 20_000).decode()})
    job = s.submit_quick({"kind": "cut", "prompt": "--seconds 9 funny", "clips": names, "seconds": 15, "voice": "female", "look": "diary"})
    assert [os.path.basename(p) for p in job["photos"]] == names

    class Editor:
        def __init__(self, args, **k):
            self.args, self.stdout, self.returncode = args, ["Watching clip 1 of 2\n"], 0
            assert args[args.index("--look") + 1] == "diary" and args[args.index("--") + 2] == "--seconds 9 funny" and k["env"]["VAULTONE_HOME"] == str(tmp_path)

        def __enter__(self):
            folder = self.args[self.args.index("--") + 1]
            os.makedirs(folder)
            with open(os.path.join(folder, os.path.basename(folder) + ".mp4"), "wb") as f:
                f.write(b"video")
            with open(os.path.join(folder, "story.json"), "w") as f:
                json.dump({"title": "Bear", "hook": "look", "caption": "c"}, f)

        def __exit__(self, *a):
            pass
    monkeypatch.setattr(subprocess, "Popen", Editor)
    os.makedirs(tmp_path / "media", exist_ok=True)
    out, = s._make_cut(job)
    assert out["hook"] == "look" and (tmp_path / "media" / out["file"]).read_bytes() == b"video" and job["stage"] == "Watching clip 1 of 2"


def test_a_failed_edit_is_tried_again_as_it_was_and_says_plainly_why(tmp_path, monkeypatch):
    monkeypatch.setattr(studio.Studio, "_worker", lambda self: None)
    s = studio.Studio(str(tmp_path), lambda to: str(tmp_path))
    name = s.keep_clip({"video": base64.b64encode(b"\0\0\0\x20ftypisom" + b"x" * 20_000).decode()})["clip"]
    job = s.submit_quick({"kind": "cut", "prompt": "my own words", "clips": [name], "seconds": 15, "voice": "male"})
    with pytest.raises(studio.StudioError):
        s.again({"job": job["id"]})                       # it waits already
    before = {k: job[k] for k in ("id", "prompt", "photos", "opts", "to")}
    job.update(status="error", error=studio.plainly(studio.StudioError("httpx.ReadTimeout: timed out")))
    assert "stopped answering" in job["error"] and "httpx" not in job["error"]
    assert s.again({"job": job["id"]})["status"] == "queued" and {k: job[k] for k in before} == before and not job["error"]
    assert "graphics card was busy" in studio.plainly(TimeoutError("waited 1800 s"))
    assert studio.plainly(FileNotFoundError(2, "No such file", "C:/a/b/reel.mp4")) == "A file this needs is not there: reel.mp4"
    assert studio.plainly(studio.StudioError("add a photo")) == "add a photo"


def test_one_sentence_becomes_a_brief_and_then_a_script(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "config", lambda home: {"edit_model": "mine"})
    c = clip_edit.Cut(str(tmp_path / "out"), str(tmp_path), "make it funny", ["a.mp4"], seconds=15, say=lambda x: None)
    good = {"title": "Bear", "hook": "never trust a quiet man", "shots": [{"clip": 1, "from": i, "say": f"Line number {i}."} for i in range(4)]}
    says, asked = ["no idea", {"brief": {"idea": "a guard who loves his job"}}, {**good, "hook": "x"}, good], []
    monkeypatch.setattr(media, "see", lambda model, text, pictures, **k: asked.append((model, text, k)) or json.dumps(says[len(asked) - 1]))
    assert c.write([{"seconds": 9, "words": [], "moments": []}])["hook"] == good["hook"]
    assert all(m == "mine" and k["effort"] == "high" and k["temperature"] == 1.0 and k["system"] for m, _, k in asked)
    assert "a guard who loves his job" in asked[2][1] and "make it funny" in asked[2][1] and "the hook needs" in asked[3][1]


def test_a_word_guessed_out_of_noise_is_not_heard(tmp_path):
    (tmp_path / "faster_whisper.py").write_text("""
from types import SimpleNamespace as N
def said(text, sure): return N(words=[N(word=text, start=0, end=1, probability=sure)])
class WhisperModel:
    def __init__(self, *a, **k): pass
    def transcribe(self, *a, **k): return [said(" You", .06), said(" Look", .9), N(words=[])], None
""")
    out = subprocess.run([sys.executable, "-c", phone_edit.HEAR, "models", "a.mp4"], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(tmp_path)})
    assert json.loads(out.stdout) == [["Look", 0, 1]], out.stderr


def _cut(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "config", lambda home: {"edit_model": "mine"})
    monkeypatch.setattr(clip_edit, "find_ffmpeg", lambda cfg: FF)
    return clip_edit.Cut(str(tmp_path / "out"), str(tmp_path), "a wish", [], say=lambda x: None)


def test_a_subject_at_the_left_edge_stays_in_the_picture(tmp_path, monkeypatch):
    c, seen = _cut(tmp_path, monkeypatch), []
    monkeypatch.setattr(clip_edit, "view", lambda kind, x, w, h: seen.append(x) or "null")
    monkeypatch.setattr(c, "ff", lambda *a: b"")
    clip = {"file": "a.mp4", "w": 640, "h": 360, "seconds": 3, "words": []}
    for x in ({"x": 0}, {"x": 1}, {}):
        c.cut({"shots": [{"clip": 1, "from": 0, "say": "left"}]}, [clip | {"moments": [{"from": 0, "to": 3, "kind": "scene", **x}]}], [(0, .3)])
    assert seen == [0, 1, .5]


def test_an_empty_position_from_the_model_does_not_break_the_cut(tmp_path, monkeypatch):
    c = _cut(tmp_path, monkeypatch)
    monkeypatch.setattr(c, "ff", lambda *a: b"")
    moments = clip_edit.timed([{"from": 0, "to": 3, "x": ""}])
    clip = {"file": "a.mp4", "w": 640, "h": 360, "seconds": 3, "words": [], "moments": moments}
    c.cut({"shots": [{"clip": 1, "from": 0, "say": "left"}]}, [clip], [(0, .3)])


def test_an_edit_stopped_halfway_is_cut_again_whole(tmp_path, monkeypatch):
    import contextlib
    from types import SimpleNamespace as N
    c, cuts = _cut(tmp_path, monkeypatch), []
    monkeypatch.setattr(clip_edit.gpu, "model_turn", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(media, "unload_llms", lambda: None)
    monkeypatch.setattr(clip_edit.qa, "VLM", "before")       # the edit sets it for its own process; here it stayed for every test after this one
    c.save("clips.json", [])
    c.save("script.json", {"hook": "h", "shots": [{"say": "one"}]})
    for name in ("shot1.mp4", "music.mp3"):                  # stopped at shot 2: no brief yet
        open(c.at(name), "wb").close()
    monkeypatch.setattr(c, "lines", lambda s: [])
    monkeypatch.setattr(c, "cut", lambda *a: cuts.append(1))
    monkeypatch.setattr(phone_edit, "Edit", lambda *a: N(make=lambda: __file__))
    c.make()
    assert cuts == [1] and os.path.isfile(c.at("brief.json"))


def test_music_that_failed_does_not_count_as_made(tmp_path, monkeypatch):
    from harness import workflows
    c = _cut(tmp_path, monkeypatch)
    monkeypatch.setattr(workflows, "music", lambda *a: {})

    class Broken:
        def start(self):
            pass
        stop = fetch = start

        def run(self, graph):
            raise RuntimeError("model unavailable")
    monkeypatch.setattr(media, "Comfy", lambda cfg: Broken())
    with pytest.raises(RuntimeError):
        c.music({})
    assert not os.path.exists(c.at("music.mp3"))


def test_one_odd_answer_about_a_clip_does_not_end_the_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "config", lambda home: {"edit_model": "mine"})
    monkeypatch.setattr(clip_edit, "find_ffmpeg", lambda cfg: "ffmpeg")
    c = clip_edit.Cut(str(tmp_path / "out"), str(tmp_path), "a wish", [__file__], say=lambda x: None)
    monkeypatch.setattr(c, "measure", lambda clip: {"file": clip, "seconds": 4.0, "w": 9, "h": 16, "sound": False})
    monkeypatch.setattr(c, "sheets", lambda one: [])
    good = {"from": 0, "to": 2, "see": "a dog", "kind": "scene", "x": None}
    answers = ["I see a dog.", json.dumps({"about": "a dog", "seconds": "four", "moments": [{"from": "0:02", "to": 3}, "a dog", good]})]
    monkeypatch.setattr(media, "see", lambda *a, **k: answers.pop(0))
    assert c.watch() == [{"about": "a dog", "file": __file__, "seconds": 4.0, "w": 9, "h": 16, "sound": False, "words": [], "moments": [good]}]
    answers[:] = ["no", "no again"]
    with pytest.raises(ValueError):
        c.watch()


def test_clip_edit_names_the_missing_tool(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "config", lambda home: None)
    with pytest.raises(RuntimeError, match="ComfyUI"):
        clip_edit.Cut(str(tmp_path), str(tmp_path), "a wish", [])
    monkeypatch.setattr(media, "config", lambda home: {})
    monkeypatch.setattr(clip_edit, "find_ffmpeg", lambda cfg: None)
    with pytest.raises(RuntimeError, match="ffmpeg"):
        clip_edit.Cut(str(tmp_path), str(tmp_path), "a wish", []).measure("clip.mp4")


@pytest.mark.parametrize("torn", [False, True])
def test_a_retry_restores_the_story_after_the_cut(tmp_path, monkeypatch, torn):
    from types import SimpleNamespace
    c = _cut(tmp_path, monkeypatch)
    monkeypatch.setattr(clip_edit.qa, "VLM", "before")
    c.save("script.json", {"title": "Äpfel", "hook": "A hook"})
    c.save("brief.json", {"shots": []})
    if torn:
        (tmp_path / "out" / "story.json").write_text('{"title":')
    for name in ("shot1.mp4", "music.mp3"):
        open(c.at(name), "wb").close()
    monkeypatch.setattr(phone_edit, "Edit", lambda *a: SimpleNamespace(make=lambda: __file__))
    c.make()
    assert json.loads((tmp_path / "out" / "story.json").read_text(encoding="utf-8"))["title"] == "Äpfel"
