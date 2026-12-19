"""Teach the image model one product (or person, or place) on this PC: 8-30 photos in, a LoRA out.

Musubi Tuner (kohya-ss, Apache-2.0) trains Z-Image De-Turbo (ostris, Apache-2.0); the converted LoRA goes to
ComfyUI's loras folder as vaultone-<name>.safetensors. Check generated details against the original photos.
Prompts name it by its trigger word (<name> as one token), which every caption starts with."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import time

AI_DIR = os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai"))
MUSUBI = os.environ.get("VAULTONE_MUSUBI_DIR") or os.path.join(AI_DIR, "musubi-tuner")
DIT = "models/dit/z_image_de_turbo_v1_bf16.safetensors"
TEXT = "models/zimage-turbo/text_encoder/model-00001-of-00003.safetensors"
PREFIX = "vaultone-"


def name_of(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())[:24] or "product"


def ready(comfy_dir: str) -> str:
    """'' when training can run, else what is missing."""
    py = _python()
    need = [py, os.path.join(MUSUBI, DIT), os.path.join(MUSUBI, TEXT), _vae(comfy_dir)]
    gone = [p for p in need if not os.path.isfile(p)]
    return ("not installed: " + ", ".join(gone)) if gone else ""


def trained(comfy_dir: str) -> list[str]:
    d = os.path.join(comfy_dir, "ComfyUI", "models", "loras")
    try:
        return sorted(n[len(PREFIX):-12] for n in os.listdir(d) if n.startswith(PREFIX) and n.endswith(".safetensors"))
    except OSError:
        return []


def lora_file(name: str) -> str:
    return f"{PREFIX}{name_of(name)}.safetensors"


def prepare(work: str, photos: list[bytes], name: str, subject: str, size: int = 768) -> str:
    """Square crops of the photos with one caption each; returns the dataset config (TOML)."""
    from PIL import Image, ImageOps
    imgs = os.path.join(work, "images")
    os.makedirs(imgs, exist_ok=True)
    caption = f"{name_of(name)}, {subject.strip() or 'the product'}".replace("\n", " ")[:300]
    kept = 0
    for k, data in enumerate(photos):
        try:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        except Exception:  # noqa: BLE001 - a broken photo is skipped, not fatal
            continue
        if min(im.size) < 256:
            continue
        ImageOps.pad(im, (size, size), color=(255, 255, 255)).save(os.path.join(imgs, f"{k:02d}.png"))
        with open(os.path.join(imgs, f"{k:02d}.txt"), "w", encoding="utf-8") as f:
            f.write(caption)
        kept += 1
    if kept < 4:
        raise ValueError(f"only {kept} usable photos; training needs at least 4 (8-30 is better)")
    repeats = max(1, 40 // kept)                          # about 40 images an epoch, however many photos
    toml = os.path.join(work, "dataset.toml")
    with open(toml, "w", encoding="utf-8") as f:
        f.write(f'[general]\nresolution = [{size}, {size}]\ncaption_extension = ".txt"\nbatch_size = 1\n'
                f'enable_bucket = false\n\n[[datasets]]\nimage_directory = "{_p(imgs)}"\n'
                f'cache_directory = "{_p(os.path.join(work, "cache"))}"\nnum_repeats = {repeats}\n')
    return toml


def commands(work: str, toml: str, comfy_dir: str, steps: int = 800, *, save_every: int = 0) -> list[list[str]]:
    py, src = _python(), os.path.join(MUSUBI, "src", "musubi_tuner")
    dit, text, vae = os.path.join(MUSUBI, DIT), os.path.join(MUSUBI, TEXT), _vae(comfy_dir)
    out = os.path.join(work, "out")
    cmds = [
        [py, os.path.join(src, "zimage_cache_latents.py"), "--dataset_config", toml, "--vae", vae],
        [py, os.path.join(src, "zimage_cache_text_encoder_outputs.py"), "--dataset_config", toml,
         "--text_encoder", text, "--batch_size", "4", "--fp8_llm"],
        [py, os.path.join(src, "zimage_train_network.py"), "--dit", dit, "--vae", vae, "--text_encoder", text,
         "--dataset_config", toml, "--sdpa", "--mixed_precision", "bf16", "--fp8_base", "--fp8_scaled",
         "--timestep_sampling", "shift", "--weighting_scheme", "none", "--discrete_flow_shift", "2.0",
         "--optimizer_type", "adamw8bit", "--learning_rate", "1e-4", "--gradient_checkpointing",
         "--max_data_loader_n_workers", "2", "--network_module", "networks.lora_zimage", "--network_dim", "16",
         "--max_train_steps", str(steps), "--seed", "42", "--output_dir", out, "--output_name", "lora"],
    ]
    checkpoints = []
    if save_every:
        cmds[-1].extend(["--save_every_n_steps", str(save_every)])
        checkpoints.extend(range(save_every, steps, save_every))
    for n in [*checkpoints, steps]:
        source = "lora" if n == steps else f"lora-step{n:08d}"
        dest = f"comfy-{n}" if save_every else "comfy"
        cmds.append([py, os.path.join(src, "convert_lora.py"), "--input", os.path.join(out, source + ".safetensors"),
                     "--output", os.path.join(work, dest + ".safetensors"), "--target", "other"])
    return cmds


def run_commands(work: str, cmds: list[list[str]], run=subprocess.run, log=None) -> None:
    """Run inside the caller's GPU turn. Conversions stay in work until explicitly installed."""
    with open(os.path.join(work, "train.log"), "a", encoding="utf-8") as logf:
        for k, cmd in enumerate(cmds, 1):
            if log:
                label = ("caching photos", "caching captions", "training", "converting")[min(k, 4) - 1]
                log(f"step {k} of {len(cmds)}: {label}")
            r = run(cmd, cwd=MUSUBI, stdout=logf, stderr=subprocess.STDOUT,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})   # Windows: log is not a console
            if r.returncode:
                raise RuntimeError(f"training step {k} failed (exit {r.returncode}); see {logf.name}")


def train(comfy_dir: str, work: str, photos: list[bytes], name: str, subject: str, steps: int = 800,
          run=subprocess.run, log=None) -> str:
    """Runs the four steps; returns the LoRA's file name in ComfyUI's loras folder."""
    gone = ready(comfy_dir)
    if gone:
        raise RuntimeError("product training " + gone)
    toml = prepare(work, photos, name, subject)
    run_commands(work, commands(work, toml, comfy_dir, steps), run, log)
    dest = os.path.join(comfy_dir, "ComfyUI", "models", "loras", lora_file(name))
    os.replace(os.path.join(work, "comfy.safetensors"), dest)
    with open(dest[:-12] + ".json", "w", encoding="utf-8") as f:
        json.dump({"name": name_of(name), "subject": subject, "photos": len(photos), "steps": steps,
                   "base": "Z-Image De-Turbo", "made": time.strftime("%Y-%m-%d %H:%M")}, f, indent=1)
    return os.path.basename(dest)


def _python() -> str:
    return os.path.join(MUSUBI, ".venv", "Scripts" if sys.platform == "win32" else "bin",
                        "python.exe" if sys.platform == "win32" else "python")


def _vae(comfy_dir: str) -> str:
    return os.path.join(comfy_dir, "ComfyUI", "models", "vae", "ae.safetensors")


def _p(path: str) -> str:
    return path.replace("\\", "/")
