import json
import runpy
from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

from harness import media, workflows

review = runpy.run_path(str(Path(__file__).resolve().parents[1] / "harness/builtin_skills/ad-review/scripts/scene_refs.py"))


def write(path, graph, color="blue"):
    info = PngImagePlugin.PngInfo()
    info.add_text("prompt", json.dumps(graph))
    Image.new("RGB", (3, 2), color).save(path, pnginfo=info)


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "available_models", lambda _: set(workflows.IDEOGRAM) | set(workflows.QWEN_EDIT))
    path = tmp_path / "mitt"
    path.mkdir()
    write(path / "product.png", {})
    return path


def test_primary_and_other_angles_ignore_unused_loader(job, capsys):
    graph = workflows.ideogram_scene({}, "mitt-alone.png", "photo", extra=["mitt-cast.png", "mitt-ref2.png"])
    graph["unused"] = {"class_type": "LoadImage", "inputs": {"image": "mitt-cut.png"}}
    write(job / "scene1.png", graph)
    write(job.parent / "mitt-alone.png", {"different": "metadata"})
    assert review["audit"](job, job.parent) == 0
    assert capsys.readouterr().out.split() == ["scene1.png", "mitt-alone.png", "mitt-ref2.png", "matches", "product.png"]


def test_base_and_cut_fallback_including_a_repair(job, capsys):
    write(job / "scene1.png", workflows.scene({}, "mitt.png", "photo"))
    write(job / "scene2.png", workflows.scene({}, "mitt-fix-s2.png", "repair", extra=["mitt-cut.png"]))
    for name in ("mitt.png", "mitt-cut.png"):
        write(job.parent / name, {}, "red")
    assert review["audit"](job, job.parent) == 1
    assert capsys.readouterr().out.splitlines() == ["scene1.png mitt.png differs from product.png",
                                                   "scene2.png mitt-cut.png differs from product.png"]


def test_incomplete_or_untrusted_scene_never_reports_a_match(job, capsys):
    assert review["audit"](job, job.parent) == 2
    write(job / "scene1.png", workflows.scene({}, "../product.png", "private words"))
    write(job / "scene2.png", workflows.scene({}, "mitt.png", "photo", extra=["mitt-cut.png"]))
    write(job / "scene3.png", workflows.scene({}, "mitt-alone.png", "photo"))
    (job / "scene4.png").write_bytes(b"bad image")
    write(job / "scene5.png", workflows.realism("mitt-raw-s5.png", "photo"))
    write(job.parent / "mitt.png", {})
    assert review["audit"](job, job.parent) == 2
    text = capsys.readouterr().out
    assert text.count("unverified") == 5
    assert "private" not in text and ".." not in text and "mitt-alone.png" in text
