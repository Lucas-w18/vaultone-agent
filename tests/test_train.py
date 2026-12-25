"""Product training: photos become a captioned dataset, four Musubi steps run, and image generation can use it."""
import io
import os
from pathlib import Path

import pytest
from PIL import Image

from harness import train, workflows
from scripts import train_trial


def _png(w=600, h=400):
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(b, "PNG")
    return b.getvalue()


def test_photos_become_square_captioned_images_and_tiny_or_broken_ones_are_skipped(tmp_path):
    toml = train.prepare(str(tmp_path), [_png(), _png(), b"junk", _png(100, 100), _png(), _png()], "Rose Bear!",
                         "red rose teddy bear")
    imgs = sorted(os.listdir(tmp_path / "images"))
    assert [n for n in imgs if n.endswith(".png")] == ["00.png", "01.png", "04.png", "05.png"]
    assert (tmp_path / "images" / "00.txt").read_text(encoding="utf-8") == "rosebear, red rose teddy bear"
    assert Image.open(tmp_path / "images" / "00.png").size == (768, 768)
    assert "num_repeats = 10" in Path(toml).read_text(encoding="utf-8")


def test_training_runs_four_steps_then_installs_the_lora(tmp_path, monkeypatch):
    comfy = tmp_path / "comfy"
    (comfy / "ComfyUI" / "models" / "loras").mkdir(parents=True)
    monkeypatch.setattr(train, "ready", lambda c: "")
    ran = []

    class R:
        returncode = 0

    def run(cmd, **kw):
        ran.append(os.path.basename(cmd[1]))
        if cmd[1].endswith("convert_lora.py"):
            Path(cmd[cmd.index("--output") + 1]).write_bytes(b"lora")
        return R()
    name = train.train(str(comfy), str(tmp_path / "w"), [_png()] * 5, "Rose Bear", "bear", run=run)
    assert ran == ["zimage_cache_latents.py", "zimage_cache_text_encoder_outputs.py", "zimage_train_network.py",
                   "convert_lora.py"]
    assert name == "vaultone-rosebear.safetensors" and train.trained(str(comfy)) == ["rosebear"]


def test_trial_pairs_captions_by_photo_and_refuses_to_reuse_a_cache(tmp_path):
    photos, captions, work = (tmp_path / name for name in ("photos", "captions", "trial"))
    photos.mkdir()
    captions.mkdir()
    for name in ("d", "a", "c", "e", "b"):
        (photos / f"{name}.png").write_bytes(_png())
        (captions / f"{name}.txt").write_text(f"rosebear, angle {name}", encoding="utf-8")
    train_trial.dataset(work, photos, "Rose Bear", None, captions)
    assert [p.read_text(encoding="utf-8") for p in sorted((work / "images").glob("*.txt"))] == [
        f"rosebear, angle {name}" for name in "abcde"]
    with pytest.raises(FileExistsError):
        train_trial.dataset(work, photos, "Rose Bear", "different", None)
    with pytest.raises(ValueError, match="starting with"):
        train_trial.dataset(tmp_path / "mismatch", photos, "other", None, captions)
    (photos / "a.png").write_bytes(b"broken")
    with pytest.raises(ValueError, match="unusable photo"):
        train_trial.dataset(tmp_path / "broken", photos, "Rose Bear", None, captions)


def test_product_trial_converts_every_checkpoint_without_installing(tmp_path, monkeypatch):
    import sys
    from contextlib import contextmanager

    for i in range(4):
        (tmp_path / f"{i}.png").write_bytes(_png())
    work = tmp_path / "trial"
    events = []

    @contextmanager
    def turn(**kwargs):
        events.append("lock")
        yield
        events.append("unlock")

    def capture(folder, cmds, log):
        assert folder == str(work.resolve())
        assert cmds[2][-2:] == ["--save_every_n_steps", "100"]
        for cmd in cmds[3:]:
            src = Path(cmd[cmd.index("--input") + 1])
            dst = Path(cmd[cmd.index("--output") + 1])
            assert src.parent == work.resolve() / "out" and dst.parent == work.resolve()
            events.append((src.stem, dst.stem))

    monkeypatch.setattr(sys, "argv", ["trial", str(work), str(tmp_path), "bear", "--subject", "toy"])
    monkeypatch.setattr(train_trial, "model_turn", turn)
    monkeypatch.setattr(train_trial.media, "config", lambda home: {"comfy_dir": "comfy"})
    monkeypatch.setattr(train_trial.media, "unload_llms", lambda: events.append("unload"))
    monkeypatch.setattr(train, "ready", lambda path: "")
    monkeypatch.setattr(train, "run_commands", capture)
    train_trial.main()
    assert events == ["lock", "unload", ("lora-step00000100", "comfy-100"),
                      ("lora-step00000200", "comfy-200"), ("lora", "comfy-300"), "unlock"]
    assert (work / "images" / "00.txt").read_text(encoding="utf-8") == "bear, toy"


def test_a_product_lora_sits_between_the_model_and_the_sampler(monkeypatch):
    monkeypatch.setattr("harness.media.available_models", lambda cfg: set(workflows.Z_IMAGE))
    g = workflows.image({}, "rosebear on a desk", lora="vaultone-rosebear.safetensors")
    assert g["lora"]["inputs"]["model"] == ["unet", 0] and g["ms"]["inputs"]["model"] == ["lora", 0]
    assert "lora" not in workflows.image({}, "a desk")


def test_music_sings_given_lyrics_and_is_instrumental_otherwise(monkeypatch):
    monkeypatch.setattr("harness.media.available_models", lambda cfg: {workflows.ACE_STEP})
    assert workflows.music({}, "pop", 30)["pos"]["inputs"]["lyrics"] == "[Instrumental]"
    assert workflows.music({}, "pop", 30, lyrics="[chorus]\nla la")["pos"]["inputs"]["lyrics"] == "[chorus]\nla la"


def test_audio_and_models_show_in_the_media_grid(tmp_path):
    from harness.gateway import dashboard
    (tmp_path / "media").mkdir()
    for n in ("song.flac", "bear.glb", "bear.jpg"):
        (tmp_path / "media" / n).write_bytes(b"x")
    kinds = sorted((i["kind"], i["file"]) for i in dashboard.media_items(str(tmp_path)))
    assert kinds == [("audio", "song.flac"), ("model", "bear.glb")]
