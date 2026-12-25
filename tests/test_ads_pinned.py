"""make_ad's whole job plan, pinned: every ComfyUI graph, every question to the vision model and every ffmpeg call
for fixed inputs. A refactor of make_ad must leave these files unchanged; a deliberate change rewrites them with
VAULTONE_PIN_UPDATE=1 and the diff shows exactly what the change did to the pipeline."""
import itertools
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from harness import ads, prompting, qa, workflows
from tests.test_ads import _CANDID, _fake, _png, need_ffmpeg

PINS = Path(__file__).parent / "fixtures" / "ads_pinned"
SHIPPING = {k: getattr(ads, k) for k in ("PRODUCT_SHEETS", "PIN_ENDS", "ISOLATE_PRODUCT", "ALWAYS_TALK",
                                         "STILL_ON_FAIL")}


def _normal(value, tmp: str):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    for root in {tmp, tmp.replace("\\", "/"), json.dumps(tmp)[1:-1]}:
        text = text.replace(root, "<tmp>")
    text = text.replace("\\\\", "/")
    text = re.sub(r"\d{8}-\d{6}|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "<stamp>", text)
    text = re.sub(r"(measured_\w+|offset)=-?[\d.]+", r"\1=<measured>", text)    # loudness of the rendered mix
    return json.loads(text)


def _record(tmp_path, monkeypatch, verdict):
    """Run with the shipping switches, a scripted vision model and every external call recorded."""
    ff, comfy, graphs, _ = _fake(tmp_path, monkeypatch)
    for k, v in SHIPPING.items():
        monkeypatch.setattr(ads, k, v)
    monkeypatch.setattr(prompting, "CANDID", dict(_CANDID))
    seeds = itertools.count(1)
    monkeypatch.setattr(workflows, "_seed", lambda: next(seeds))
    asked, calls = [], []

    def ask(images, prompt, **kw):
        asked.append({"images": len(images), "prompt": prompt})
        return verdict(prompt, len(asked))
    monkeypatch.setattr(qa, "ask", ask)
    run = subprocess.run

    def recorded(args, *a, **kw):
        if isinstance(args, (list, tuple)) and args and "ffmpeg" in os.path.basename(str(args[0])).lower():
            calls.append([os.path.basename(str(args[0])).lower().removesuffix(".exe"), *map(str, args[1:])])
        return run(args, *a, **kw)
    monkeypatch.setattr(subprocess, "run", recorded)
    return ff, comfy, graphs, asked, calls


def _pin(name: str, tmp_path, record: dict):
    got = _normal(record, str(tmp_path))
    path = PINS / f"{name}.json"
    if os.environ.get("VAULTONE_PIN_UPDATE") or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        if not os.environ.get("VAULTONE_PIN_UPDATE"):
            pytest.fail(f"wrote the first pin {path.name}: check it in and run again")
    want = json.loads(path.read_text(encoding="utf-8"))
    for key in want:
        assert got[key] == want[key], f"{name}: {key} changed (VAULTONE_PIN_UPDATE=1 rewrites the pin)"


def _make(tmp_path, comfy, **kw):
    args = dict(title="Dog Raincoat", price="$19.99", music="none", comfy=comfy, unload=lambda: None)
    args.update(kw)
    return ads.make_ad({"comfy_dir": "x"}, ads.setup({}), str(tmp_path / "ws"), _png(500, 500),
                       ["Your dog hates rain.", "This fixes it."], **args)


def _meta(tmp_path, r):
    return json.loads((tmp_path / "ws" / r["video"].replace(".mp4", ".json")).read_text(encoding="utf-8"))


@need_ffmpeg
def test_realistic_ad_with_a_presenter_and_a_hook_variant(tmp_path, monkeypatch):
    ff, comfy, graphs, asked, calls = _record(tmp_path, monkeypatch, lambda prompt, n: {"ok": True, "problem": ""})
    r = _make(tmp_path, comfy, hooks=["Rain again?"],
              scenes=["talk: a woman holds up the raincoat", "handheld: a dog shakes off rain at the door"])
    _pin("realistic_presenter", tmp_path, {"result": r, "meta": _meta(tmp_path, r), "graphs": graphs,
                                           "asked": asked, "ffmpeg": calls})


@need_ffmpeg
def test_realistic_ad_whose_clips_fail_their_first_takes(tmp_path, monkeypatch):
    def verdict(prompt, n):
        if "frames, in order" in prompt and n % 3:
            return {"ok": False, "problem": "a leg bends backward", "fix": "keep every leg straight"}
        return {"ok": True, "problem": ""}
    ff, comfy, graphs, asked, calls = _record(tmp_path, monkeypatch, verdict)
    r = _make(tmp_path, comfy, scenes=["handheld: a dog walks through rain", "macro: water beads on the coat"])
    _pin("realistic_retries", tmp_path, {"result": r, "meta": _meta(tmp_path, r), "graphs": graphs,
                                         "asked": asked, "ffmpeg": calls})


@need_ffmpeg
def test_aroll_ad_with_lip_sync_scoring_and_a_cutaway_no_take_could_make(tmp_path, monkeypatch):
    from harness import lipsync

    ff, comfy, graphs, asked, calls = _record(tmp_path, monkeypatch, lambda prompt, n: {"ok": True, "problem": ""})
    monkeypatch.setattr(ads, "PRESENTER_ON_FAIL", True)
    monkeypatch.setattr(lipsync, "available", lambda cfg: True)
    monkeypatch.setattr(lipsync, "portrait", lambda cfg, png: (png, (1, 2, 301, 535)))
    scores = itertools.cycle([{"offset": 9, "conf": 1.2}, {"offset": -2, "conf": 8.1}, {"offset": 0, "conf": 7.5}])
    monkeypatch.setattr(lipsync, "score", lambda cfg, f, video, wav: next(scores))
    shifted = []
    monkeypatch.setattr(lipsync, "shift", lambda f, video, off, lead: shifted.append((os.path.basename(video), off,
                                                                                      lead)))
    def clip(ffmpeg, video, *a, **kw):        # the macro cutaway fails every take; the rest pass
        if video.endswith("clip2.mp4"):
            return {"ok": False, "problem": "the coat melts into the hand", "fix": "the coat stays rigid"}
        return {"ok": True, "problem": ""}
    monkeypatch.setattr(qa, "clip", clip)
    monkeypatch.setattr("harness.media.available_models", lambda cfg: set(workflows.LTX))
    r = _make(tmp_path, comfy, hooks=["Rain again?"],
              scenes=["talk: a young woman holds the raincoat up to the camera",
                      "macro: water beads on the coat", "handheld: a dog trots through a puddle"])
    _pin("aroll_lipsync", tmp_path, {"result": r, "meta": _meta(tmp_path, r), "graphs": graphs, "asked": asked,
                                     "ffmpeg": calls, "shifted": shifted})


@need_ffmpeg
def test_styled_ad(tmp_path, monkeypatch):
    ff, comfy, graphs, asked, calls = _record(tmp_path, monkeypatch, lambda prompt, n: {"ok": True, "problem": ""})
    r = _make(tmp_path, comfy, look="anime", scenes=["orbit: a dog in a raincoat on a rainy street"])
    _pin("styled", tmp_path, {"result": r, "meta": _meta(tmp_path, r), "graphs": graphs, "asked": asked,
                              "ffmpeg": calls})
