"""Product training: photos become a captioned dataset, four Musubi steps run, and image generation can use it."""
import io
import os

from PIL import Image

from harness import train, workflows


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
    assert "num_repeats = 10" in open(toml, encoding="utf-8").read()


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
            open(cmd[cmd.index("--output") + 1], "wb").write(b"lora")
        return R()
    name = train.train(str(comfy), str(tmp_path / "w"), [_png()] * 5, "Rose Bear", "bear", run=run)
    assert ran == ["zimage_cache_latents.py", "zimage_cache_text_encoder_outputs.py", "zimage_train_network.py",
                   "convert_lora.py"]
    assert name == "vaultone-rosebear.safetensors" and train.trained(str(comfy)) == ["rosebear"]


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
