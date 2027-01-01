"""`harness media`: what the image/video tools need, what is installed, and
where each file comes from (the official repo every time).

    harness media                       # status of every piece
    harness media get ltx wan14 ...     # download pieces into ComfyUI/models

File names come from workflows.py, so this list cannot drift from what the
graphs load. Gated repos (Lightricks, Ideogram) need their license accepted on
Hugging Face and a token in HF_TOKEN.

    harness media setup                 # the best pieces for this computer, and ComfyUI, on one yes"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import httpx

from . import workflows as wf
from .paths import find_ffmpeg
from .state import _atomic_write

HF = "https://huggingface.co/"
WAN22 = "Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/"
# file name in ComfyUI/models -> (folder, URL path under huggingface.co)
SOURCES = {
    "z_image_turbo_nvfp4.safetensors": ("diffusion_models", "Comfy-Org/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_nvfp4.safetensors"),
    "qwen_3_4b_fp8_mixed.safetensors": ("text_encoders", "Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors"),
    "ae.safetensors": ("vae", "Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors"),
    "Chroma1-HD-fp8mixed.safetensors": ("diffusion_models", "Comfy-Org/Chroma1-HD_repackaged/resolve/main/split_files/diffusion_models/Chroma1-HD-fp8mixed.safetensors"),
    "t5xxl_fp8_e4m3fn_scaled.safetensors": ("text_encoders", "comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp8_e4m3fn_scaled.safetensors"),
    "wan2.2_ti2v_5B_fp16.safetensors": ("diffusion_models", WAN22 + "diffusion_models/wan2.2_ti2v_5B_fp16.safetensors"),
    "wan2.2_vae.safetensors": ("vae", WAN22 + "vae/wan2.2_vae.safetensors"),
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": ("text_encoders", "Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
    "wan_2.1_vae.safetensors": ("vae", WAN22 + "vae/wan_2.1_vae.safetensors"),
    "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors": ("diffusion_models", WAN22 + "diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"),
    "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors": ("diffusion_models", WAN22 + "diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"),
    "wan22_i2v_high_lightx2v_4step_r64.safetensors": ("loras", "Kijai/WanVideo_comfy/resolve/main/LoRAs/Wan22_Lightx2v/Wan_2_2_I2V_A14B_HIGH_lightx2v_4step_lora_260412_rank_64_fp16.safetensors"),
    "wan22_i2v_low_lightx2v_4step_r64.safetensors": ("loras", "Kijai/WanVideo_comfy/resolve/main/LoRAs/Wan22_Lightx2v/Wan_2_2_I2V_A14B_LOW_lightx2v_4step_lora_260412_rank_64_fp16.safetensors"),
    "rife_v4.26.safetensors": ("frame_interpolation", "Comfy-Org/Frame-Interpolation/resolve/main/frame_interpolation/rife_v4.26.safetensors"),
    "qwen_image_edit_2511_fp8_lightning_4step.safetensors": ("diffusion_models", "lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/qwen_image_edit_2511_fp8_e4m3fn_scaled_lightning_comfyui_4steps_v1.0.safetensors"),
    "qwen_2.5_vl_7b_fp8_scaled.safetensors": ("text_encoders", "Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors"),
    "qwen_image_vae.safetensors": ("vae", "Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors"),
    "seedvr2_3b_int8_convrot.safetensors": ("diffusion_models", "Comfy-Org/SeedVR2/resolve/main/diffusion_models/seedvr2_3b_int8_convrot.safetensors"),
    "seedvr2_ema_vae_fp16.safetensors": ("vae", "Comfy-Org/SeedVR2/resolve/main/vae/seedvr2_ema_vae_fp16.safetensors"),
    "relayvsr_x2_lightx2v_int8_convrot.safetensors": ("diffusion_models", "Comfy-Org/RelayVSR/resolve/main/diffusion_models/relayvsr_x2_lightx2v_int8_convrot.safetensors"),
    "relayvsr_flash_vae_x2_fp32.safetensors": ("vae", "Comfy-Org/RelayVSR/resolve/main/vae/relayvsr_flash_vae_x2_fp32.safetensors"),
    "ace_step_1.5_turbo_aio.safetensors": ("checkpoints", "Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors"),
    "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors": ("diffusion_models", "Lightricks/LTX-2.5/resolve/main/diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors"),
    "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors": ("text_encoders", "Lightricks/LTX-2.5/resolve/main/text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors"),
    "ltx-2.5-video-vae-bf16.safetensors": ("vae", "Lightricks/LTX-2.5/resolve/main/vae/ltx-2.5-video-vae-bf16.safetensors"),
    "ltx-2.5-audio-vae-bf16.safetensors": ("vae", "Lightricks/LTX-2.5/resolve/main/vae/ltx-2.5-audio-vae-bf16.safetensors"),
    "ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors": ("latent_upscale_models", "Lightricks/LTX-2.5/resolve/main/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
    "ltx-2.5-22b-ic-lora-refine-details-1.0.safetensors": ("loras", "Lightricks/LTX-2.5-22b-IC-LoRA-Refine-Details/resolve/main/ltx-2.5-22b-ic-lora-refine-details-1.0.safetensors"),
    "Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors": ("diffusion_models", "Kijai/WanVideo_comfy_fp8_scaled/resolve/main/I2V/Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors"),
    "wan2.1_infiniteTalk_multi_fp16.safetensors": ("model_patches", "Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/model_patches/wan2.1_infiniteTalk_multi_fp16.safetensors"),
    "wav2vec2-chinese-base_fp16.safetensors": ("audio_encoders", "Kijai/wav2vec2_safetensors/resolve/main/wav2vec2-chinese-base_fp16.safetensors"),
    "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors": ("loras", "Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"),
    "ideogram_4.6_int8_convrot.safetensors": ("diffusion_models", "ideogram-ai/Ideogram-4.6-dev-Comfy/resolve/main/diffusion_models/ideogram_4.6_int8_convrot.safetensors"),
    "qwen3vl_8b_int8_convrot.safetensors": ("text_encoders", "Comfy-Org/Qwen3-VL/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors"),
    "flux2-vae.safetensors": ("vae", "Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors"),
    "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors": ("loras", "ideogram-ai/Ideogram-4.6-dev-Comfy/resolve/main/loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors"),
    "z_image_turbo_bf16.safetensors": ("diffusion_models", "Comfy-Org/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_bf16.safetensors"),
    "Z-Image-Turbo-Fun-Controlnet-Union-2.1-lite-2602-8steps.safetensors": ("model_patches", "alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1/resolve/main/Z-Image-Turbo-Fun-Controlnet-Union-2.1-lite-2602-8steps.safetensors"),
    "LTX-2.5-Licon-MSR-V2.safetensors": ("loras", "LiconStudio/LTX-2.5-Multiple-Subject-Reference/resolve/main/LTX-2.5-Licon-MSR-V2.safetensors"),
    "ltx-2.3-22b-ic-lora-union-control-ref0.5.safetensors": ("loras", "Lightricks/LTX-2.3-22b-IC-LoRA-Union-Control/resolve/main/ltx-2.3-22b-ic-lora-union-control-ref0.5.safetensors"),
    "flux3-image-klein-bf16.safetensors": ("diffusion_models", "black-forest-labs/flux-3-image-klein-comfy/resolve/main/diffusion_models/flux3-image-klein-bf16.safetensors"),
    "qwen3vl_4b_bf16.safetensors": ("text_encoders", "black-forest-labs/flux-3-image-klein-comfy/resolve/main/text_encoders/qwen3vl_4b_bf16.safetensors"),
}

# name, what it does, files, license note (gated = accept the license on Hugging Face first)
PIECES = [
    ("images", "generate_image fast style; realism pass on stills", wf.Z_IMAGE, "Apache-2.0"),
    ("chroma", "generate_image uncensored style", wf.CHROMA, "Apache-2.0"),
    ("wan5b", "generate_video; the simplest ad fallback", wf.WAN, "Apache-2.0"),
    ("wan14", "ads: real-looking mode (with qwen_edit); retakes", wf.WAN14 + (wf.RIFE,), "Apache-2.0 / MIT"),
    ("qwen_edit", "ads: product photo into scenes (fallback to Ideogram)", wf.QWEN_EDIT, "Apache-2.0"),
    ("ltx", "ads: main video engine and lip-sync", wf.LTX, "LTX-2 Community: free under $10M/yr revenue; gated"),
    ("ideogram", "ads: photo cleanup and most lifelike scene stills", wf.IDEOGRAM,
     "Ideogram 4.6: free under $1M/yr revenue; gated"),
    ("music", "ads: music bed (ACE-Step)", (wf.ACE_STEP,), "MIT"),
    ("upscale", "ads: sharper 1080x1920 (RelayVSR, else SeedVR2)", wf.RELAYVSR, "Apache-2.0"),
    ("talk", "lip-sync fallback when LTX is missing (InfiniteTalk)", wf.TALK, "Apache-2.0"),
    ("film", "films: stills that keep to the 3D plan", (wf.Z_FULL, wf.Z_LITE), "Apache-2.0"),
    ("film_cast", "films: the cast and the place stay the same while the camera moves (needs the ComfyUI-LTX2.5-MSR nodes)", (wf.LTX_CAST,), "Apache-2.0"),
    ("film_plan", "films: camera, places and sizes come from the 3D plan (needs the ComfyUI-LTXVideo nodes)", (wf.LTX_PLAN,), "LTX-2 Community (free under $10M a year)"),
    ("film_actors", 'films: the same face and clothes in every still; off until "flux3": true is in media.json', wf.FLUX3,
     "FLUX 3 Klein: own licence with a revenue limit, its pictures must not train other models; gated"),
    ("refine", "optional detail pass, 4K masters (needs ComfyUI-LTXVideo nodes)", (wf.REFINE,),
     "LTX-2 Community; gated"),
]


def status(cfg: dict | None) -> list[dict]:
    from .media import available_models
    have = available_models(cfg) if cfg else set()
    return [{"name": n, "what": what, "license": lic, "missing": [f for f in files if f not in have],
             "files": list(files)} for n, what, files, lic in PIECES]


def tools_status(cfg: dict | None) -> list[tuple[str, bool, str]]:
    """ffmpeg and the voice, which live outside ComfyUI."""
    from . import ads, lipsync
    t = ads.setup(cfg) if cfg else None
    ff = bool(t) or find_ffmpeg(cfg) is not None
    win = os.name == "nt"
    return [("ComfyUI", bool(cfg), "https://github.com/Comfy-Org/ComfyUI/releases (Windows: the portable build)"
             if win else "https://github.com/Comfy-Org/ComfyUI, then set comfy_dir in media.json"),
            ("ffmpeg", ff, "https://github.com/BtbN/FFmpeg-Builds (a build with libass)" if win
             else "brew install ffmpeg-full" if sys.platform == "darwin" else "sudo apt install ffmpeg"),
            ("voice: Qwen3-TTS", bool(t and t.get("qwen_tts")), HF + "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"),
            ("voice: Kokoro (fallback)", bool(t and t.get("kokoro_dir")),
             "https://github.com/thewh1teagle/kokoro-onnx"),
            ("lip-sync check: SyncNet", bool(cfg) and lipsync.available(cfg), "docs/SETUP-MEDIA.md step 6")]


def download(cfg: dict, names: list[str], http: httpx.Client | None = None, say=print) -> int:
    """Fetch the missing files of the named pieces; resumes .part files."""
    from . import engine
    known = {p[0]: p for p in PIECES}
    bad = [n for n in names if n not in known]
    if bad:
        say("unknown piece(s): " + ", ".join(bad) + ". Pieces: " + ", ".join(known))
        return 2
    token = os.environ.get("HF_TOKEN")
    h = http or httpx.Client(timeout=httpx.Timeout(60, read=300), follow_redirects=True,
                             headers={"Authorization": f"Bearer {token}"} if token else {})
    root = os.path.join(cfg["comfy_dir"], "ComfyUI", "models")
    seen: dict[str, dict] = {}

    def facts(repo: str, name: str) -> tuple[int, str]:
        """Size and checksum as Hugging Face gives them; without them the download works, unchecked."""
        if repo not in seen:
            try:
                r = h.get(f"{HF}api/models/{repo}", params={"blobs": "true"})
                seen[repo] = {x["rfilename"]: x for x in r.json().get("siblings", [])} if r.status_code == 200 else {}
            except (httpx.HTTPError, ValueError, AttributeError):
                seen[repo] = {}
        x = seen[repo].get(name) or {}
        return x.get("size") or 0, (x.get("lfs") or {}).get("sha256", "")
    rc = 0
    for piece in names:
        for f in next(s for s in status(cfg) if s["name"] == piece)["missing"]:
            folder, path = SOURCES[f]
            dest = os.path.join(root, folder, f)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            repo, name = path.split("/resolve/main/")
            say(f"{piece}: {f} (from {HF}{repo})")
            size, sha = facts(repo, name)
            try:
                engine.fetch(HF + path, dest, size, sha, say, h)
            except engine.Refused as e:
                if e.errno == 404:
                    raise
                say(f"  refused ({e.errno}): accept the license at {HF}{repo}"
                    " and set HF_TOKEN to a Hugging Face read token")
                rc = 1
                break
    return rc


COMFY = "https://api.github.com/repos/Comfy-Org/ComfyUI/releases/latest"


def install_comfy(home: str, gpu: str, say=print) -> str:
    """ComfyUI, which runs the picture and video models, into <home>/engine/comfy. Returns its folder."""
    import shutil
    import subprocess

    from . import engine
    at = os.path.join(engine.folder(home), "comfy")
    release = httpx.get(COMFY, follow_redirects=True, timeout=30).raise_for_status().json()
    if os.name == "nt":
        kind = "nvidia" if "nvidia" in gpu.lower() else "amd" if re.search("amd|radeon", gpu, re.I) else "intel"
        a = next(a for a in release["assets"] if a["name"] == f"ComfyUI_windows_portable_{kind}.7z")
        say(f"Getting ComfyUI {release['tag_name']} ({a['size'] / 1e9:.1f} GB), the program that runs picture and video models")
        got = engine.fetch(a["browser_download_url"], os.path.join(at, a["name"]), a["size"], (a.get("digest") or "").removeprefix("sha256:"), say)
        say("Unpacking it (a few minutes)")
        if subprocess.run([os.path.join(os.environ["SYSTEMROOT"], "System32", "tar.exe"), "-xf", got, "-C", at]).returncode:
            raise OSError(f"could not unpack {got}; unpack it there by hand (7-zip.org), then run this again")
        os.remove(got)
        return os.path.join(at, "ComfyUI_windows_portable")
    uv = shutil.which("uv") or os.path.expanduser("~/.local/bin/uv")
    if not os.path.isfile(uv):
        raise OSError("this step needs uv: https://docs.astral.sh/uv/getting-started/installation/")
    say(f"Getting ComfyUI {release['tag_name']} and PyTorch (several GB)")
    if not os.path.isdir(os.path.join(at, "ComfyUI")):       # there when the packages below stopped halfway: unpacked over it, every new try failed
        got = engine.fetch(f"https://github.com/Comfy-Org/ComfyUI/archive/refs/tags/{release['tag_name']}.tar.gz", os.path.join(at, "comfyui.tar.gz"), say=say)
        engine._unpack(got, at)
        os.remove(got)
        os.replace(next(os.path.join(at, d) for d in os.listdir(at) if d.startswith("ComfyUI-")), os.path.join(at, "ComfyUI"))
    for cmd in ([uv, "venv", "--allow-existing", "--python", "3.12", os.path.join(at, "venv")],
                [uv, "pip", "install", "--python", os.path.join(at, "venv"), "--torch-backend", "auto", "torch", "torchvision", "torchaudio", "-r", os.path.join(at, "ComfyUI", "requirements.txt")]):
        if subprocess.run(cmd).returncode:
            raise OSError("installing ComfyUI's Python packages failed (the messages above say why)")
    return at


def easy(cfg: dict | None, home: str, say=print, ask=input) -> int:
    """`media setup`: the best pieces for this computer, and ComfyUI when it is missing, on one yes."""
    from . import pick
    from .paths import find_ffmpeg
    pc = pick.look()
    missing = {s["name"]: s["missing"] for s in status(cfg)}
    get = pick.makers(pc, agreed=bool(os.environ.get("HF_TOKEN")))
    say(f"This PC: {pc.words()}")
    if not get:
        say("Making pictures and video here needs a graphics card with 8 GB or more, and free disk space.")
        return 1
    for m in get:
        say(f"  {m.job:41} {m.piece:10} " + (f"{m.gb:5.1f} GB  {m.how}" if missing[m.piece] else "is here"))
    want = [m for m in get if missing[m.piece]]
    if not want and cfg:
        say("Everything that suits this PC is here.")
        return 0
    a = ask(f"Get {'these' if len(want) > 1 else 'this'} ({sum(m.gb for m in want):.0f} GB{'' if cfg else ', and ComfyUI'})? Enter for all, or name the ones you want, or n: ").strip().lower()
    if a in ("n", "no"):
        return 0
    names = [m.piece for m in want if not a or a in ("y", "yes") or m.piece in a.split() or m.job.split()[0].strip(",") in a.replace(",", " ").split()]
    try:
        if not cfg:
            from . import media
            folder = install_comfy(home, pc.gpu, say)
            path = os.path.join(home, "media.json")
            old = json.loads(Path(path).read_text(encoding="utf-8")) if os.path.isfile(path) else {}
            _atomic_write(path, json.dumps({**old, "comfy_dir": folder}, indent=2))
            cfg = media.config(home)
        rc = download(cfg, names, say=say)
        if not find_ffmpeg(cfg):
            say("One thing left for video and sound, ffmpeg. In a terminal: " + ("winget install Gyan.FFmpeg" if os.name == "nt" else "brew install ffmpeg-full" if sys.platform == "darwin" else "sudo apt install ffmpeg"))
        return rc
    except (OSError, httpx.HTTPError) as e:
        say(f"It stopped: {str(e)[:200]}\nRun `vaultone media setup` again: it goes on where it was.")
        return 1


def main(cfg: dict | None, args: list[str], say=print, home: str = "") -> int:
    if args and args[0] == "setup":
        return easy(cfg, home, say)
    if args and args[0] == "get":
        if not cfg:
            say("Install ComfyUI first (see below), then run this again.")
            main(None, [], say)
            return 1
        return download(cfg, args[1:], say=say)
    say("Tools:")
    for name, ok, where in tools_status(cfg):
        say(f"  {'ok     ' if ok else 'MISSING'} {name:26} {'' if ok else where}")
    say("\nModel pieces (ComfyUI/models):" if cfg else "\nModel pieces (need ComfyUI first):")
    for s in status(cfg):
        n, total = len(s["missing"]), len(s["files"])
        state = "ok     " if not n else ("MISSING" if n == total else f"{total - n}/{total}    ")
        say(f"  {state} {s['name']:10} {s['what']}  [{s['license']}]")
    say("\nGet what suits this PC:  vaultone media setup")
    say("Or pieces by name:  vaultone media get <piece> ...   (e.g. images wan14 qwen_edit music)")
    return 0
