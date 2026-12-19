import json
from contextlib import contextmanager

import pytest
from PIL import Image

from harness import ads, media, workflows
from harness.hardlines import HardLine
from scripts import product_stills


def _ad(tmp_path, frame="On a wood table"):
    ad = tmp_path / "demo-ad-hook2.json"
    scenes = [f"Seller  [{ads.CAMERAS['talk']}]",
              f"{frame} | moves: turn it | show: blue handle  [{ads.CAMERAS['macro']}]"]
    ad.write_text(json.dumps({"tool": "make_ad", "scenes": scenes}), encoding="utf-8")
    work = tmp_path / "ad-work" / "demo"
    work.mkdir(parents=True)
    Image.new("RGB", (64, 64), "red").save(work / "scene2.png")
    return ad, work / "scene2.png"


def test_matched_cutaway_keeps_seed_and_trigger_and_original(tmp_path, monkeypatch):
    ad, original = _ad(tmp_path)
    before = original.read_bytes()
    models = tmp_path / "ComfyUI" / "models" / "loras"
    models.mkdir(parents=True)
    (models / "vaultone-teapot.safetensors").touch()
    events, graphs = [], []

    @contextmanager
    def turn(**kwargs):
        events.append("lock")
        yield
        events.append("unlock")

    class Comfy:
        def start(self):
            events.append("start")

        def run(self, graph):
            events.append("run")
            graphs.append(graph)
            return ["result"]

        def fetch(self, file):
            return before

        def stop(self):
            events.append("stop")

    monkeypatch.setattr(product_stills, "model_turn", turn)
    monkeypatch.setattr(media, "Comfy", lambda cfg: Comfy())
    monkeypatch.setattr(media, "available_models", lambda cfg: set(workflows.Z_IMAGE))
    monkeypatch.setattr(media, "unload_llms", lambda: events.append("unload"))
    cfg = {"comfy_dir": str(tmp_path)}
    out = tmp_path / "review"
    with pytest.raises(ValueError, match="no trained product"):
        product_stills.compare(cfg, ad, [2], "teacup", 100, out)
    product_stills.compare(cfg, ad, [2], "Tea Pot", 100, out)
    with pytest.raises(FileExistsError):
        product_stills.compare(cfg, ad, [2], "Tea Pot", 100, out)
    assert events == ["lock", "unload", "start", "run", "run", "stop", "unlock"]
    plain, trained = graphs
    prompt = plain["pos"]["inputs"]["text"]
    assert prompt.startswith("teapot, Close phone photo:") and "blue handle" in prompt.lower()
    assert "turn it" not in prompt and "  [" not in prompt
    assert plain["run"]["inputs"]["seed"] == 101
    assert trained.pop("lora")["inputs"]["lora_name"] == "vaultone-teapot.safetensors"
    assert trained["ms"]["inputs"]["model"] == ["lora", 0]
    trained["ms"]["inputs"]["model"] = ["unet", 0]
    assert plain == trained
    assert original.read_bytes() == before
    assert sorted(p.name for p in out.glob("*.png")) == ["comparison.png", "scene2-plain.png", "scene2-trained.png"]


def test_review_rejects_non_product_selections_and_checks_the_prompt(tmp_path):
    ad, _ = _ad(tmp_path, "explicit deepfake")
    for shots in ([], [0], [3], [1], [2, 2]):
        with pytest.raises(ValueError):
            product_stills.plan(ad, shots, "teapot", 42)
    with pytest.raises(HardLine):
        product_stills.plan(ad, [2], "teapot", 42)
