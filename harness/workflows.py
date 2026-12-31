"""ComfyUI API graphs for the local media models, following ComfyUI's own
templates for each one (image_z_image_turbo, image_chroma_text_to_image,
video_wan2_2_5B_ti2v). Model files live in ComfyUI/models/; see docs/MEDIA.md.
"""
from __future__ import annotations

import os
import random

Z_IMAGE = ("z_image_turbo_nvfp4.safetensors", "qwen_3_4b_fp8_mixed.safetensors", "ae.safetensors")
CHROMA = ("Chroma1-HD-fp8mixed.safetensors", "t5xxl_fp8_e4m3fn_scaled.safetensors", "ae.safetensors")
WAN = ("wan2.2_ti2v_5B_fp16.safetensors", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan2.2_vae.safetensors")

CHROMA_NEGATIVE = ("This low quality greyscale unfinished sketch is inaccurate and flawed. The image is very blurred "
                   "and lacks detail with excessive chromatic aberrations and artifacts. The image is overly saturated "
                   "with excessive bloom. It has a toony aesthetic with bold outlines and flat colors.")
# Wan's standard negative (it was trained on Chinese prompts): oversaturated, overexposed, static, blurry,
# subtitles, worst/low quality, jpeg artifacts, ugly, extra fingers, bad hands/faces, deformed, three legs...
WAN_NEGATIVE = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，"
                "JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，"
                "形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走，"
                "慢动作，过度锐化，油亮反光，塑料质感")   # + slow motion, oversharpened, greasy shine, plastic look


def _seed() -> int:
    return random.randint(0, 2**48)


def _size(w, h, step=16, lo=256, hi=2048) -> tuple[int, int]:
    f = lambda v: max(lo, min(hi, int(v) // step * step))
    return f(w or 1024), f(h or 1024)


def _loaders(files, clip_type) -> dict:
    unet, clip, vae = files
    return {"unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
            "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": clip, "type": clip_type, "device": "default"}},
            "vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}}}


def missing(cfg_models: set[str], files) -> list[str]:
    return [f for f in files if f not in cfg_models]


def image(cfg: dict, prompt: str, style: str = "fast", width=1024, height=1024, lora: str = "",
          lora_strength: float = 1.0) -> dict:
    from .media import available_models
    files = CHROMA if style == "uncensored" else Z_IMAGE
    gone = missing(available_models(cfg), files)
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    w, h = _size(width, height)
    if style == "uncensored":
        g = _loaders(files, "chroma")
        g |= {
            "tok": {"class_type": "T5TokenizerOptions", "inputs": {"clip": ["clip", 0], "min_padding": 0, "min_length": 0}},
            "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["tok", 0], "text": prompt}},
            "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["tok", 0], "text": CHROMA_NEGATIVE}},
            "ms": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["unet", 0], "shift": 1}},
            "guide": {"class_type": "CFGGuider", "inputs": {"model": ["ms", 0], "positive": ["pos", 0],
                                                            "negative": ["neg", 0], "cfg": 3.5}},
            "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": _seed()}},
            "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
            "sigmas": {"class_type": "BasicScheduler", "inputs": {"model": ["ms", 0], "scheduler": "beta",
                                                                  "steps": 26, "denoise": 1}},
            "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
            "run": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["noise", 0], "guider": ["guide", 0],
                    "sampler": ["sampler", 0], "sigmas": ["sigmas", 0], "latent_image": ["latent", 0]}},
            "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
        }
    else:
        g = _loaders(files, "lumina2")
        if lora:                     # optional product adapter from harness/train.py
            g["lora"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": lora,
                                                                         "strength_model": lora_strength}}
        g |= {
            "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
            "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
            "ms": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["lora" if lora else "unet", 0], "shift": 3}},
            "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
            "run": {"class_type": "KSampler", "inputs": {"model": ["ms", 0], "positive": ["pos", 0], "negative": ["neg", 0],
                    "latent_image": ["latent", 0], "seed": _seed(), "steps": 8, "cfg": 1,
                    "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1}},
            "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
        }
    g["save"] = {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "vaultone"}}
    return g


def video(cfg: dict, prompt: str, seconds: int = 5, width=1280, height=704, image: str | None = None) -> dict:
    """Text-to-video, or image-to-video when `image` names an uploaded ComfyUI input
    (the clip starts from that picture: a real product photo stays that product)."""
    from .media import available_models
    gone = missing(available_models(cfg), WAN)
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    fps = 24
    frames = max(1, min(int(seconds or 5), 10)) * fps // 4 * 4 + 1    # Wan wants 4n+1 frames
    w, h = _size(width, height, step=32)
    g = _loaders(WAN, "wan")
    g |= {
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": WAN_NEGATIVE}},
        "ms": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": 8}},
        "latent": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"vae": ["vae", 0], "width": w, "height": h,
                                                                       "length": frames, "batch_size": 1,
                                                                       **({"start_image": ["img", 0]} if image else {})}},
        "run": {"class_type": "KSampler", "inputs": {"model": ["ms", 0], "positive": ["pos", 0], "negative": ["neg", 0],
                "latent_image": ["latent", 0], "seed": _seed(), "steps": 20, "cfg": 5,
                "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": fps}},
        **({"img": {"class_type": "LoadImage", "inputs": {"image": image}}} if image else {}),
        "save": {"class_type": "SaveVideo", "inputs": {"video": ["video", 0], "filename_prefix": "vaultone",
                                                       "format": "mp4", "codec": "h264"}},
    }
    return g


# ── the realistic ad pipeline: clean scene from the supplier photo -> 14B motion ──
Z_FULL = "z_image_turbo_bf16.safetensors"              # the same model unsqueezed, 12.3 GB, Apache-2.0


def _z(have) -> tuple[str, ...]:
    return (Z_FULL, *Z_IMAGE[1:]) if Z_FULL in have else Z_IMAGE


def realism(image: str, prompt: str, denoise: float = 0.25, have=()) -> dict:
    """Z-Image Turbo over a finished still at low strength: real fur, skin and
    fabric texture instead of the smooth AI sheen; 0.25 keeps the product as is."""
    g = _loaders(_z(have), "lumina2")
    g |= {"load": {"class_type": "LoadImage", "inputs": {"image": image}},
          "enc": {"class_type": "VAEEncode", "inputs": {"pixels": ["load", 0], "vae": ["vae", 0]}},
          "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
          "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
          "ms": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["unet", 0], "shift": 3}},
          "run": {"class_type": "KSampler", "inputs": {"model": ["ms", 0], "positive": ["pos", 0],
                  "negative": ["neg", 0], "latent_image": ["enc", 0], "seed": _seed(), "steps": 8, "cfg": 1,
                  "sampler_name": "res_multistep", "scheduler": "simple", "denoise": denoise}},
          "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
          "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "vaultone"}}}
    return g


Z_CONTROL = "Z-Image-Turbo-Fun-Controlnet-Union-2.1-2602-8steps.safetensors"         # Apache-2.0, alibaba-pai, 6.7 GB in model_patches


Z_LITE = "Z-Image-Turbo-Fun-Controlnet-Union-2.1-lite-2602-8steps.safetensors"       # the same on fewer layers, 2 GB


def shaped(depth: str, prompt: str, width: int, height: int, strength: float = 0.75, until: float = 0.75, have=(), fine: str = "", over: str = "", free: float = .75) -> dict:
    """Z-Image Turbo drawing over a depth picture (near is bright): camera, places and sizes come from it, the look from the words.
    After `until` of the steps it is let go, so faces and cloth are not as smooth as the blocks.
    With the light control model in `have` it holds on to the end at full strength: the only one of ten settings that kept a wide shot wide without
    turning a close one into a mannequin (12-23). The large one ignored the plan at 0.75, and painted a ghost of it at 1.0.
    `fine` (uploaded): what 256 greys lose, as mockup.py writes it. Without it the steps between two greys are drawn, as planks and rings."""
    # `over` (uploaded): a rough picture to start from instead of noise, and how `free` the model is to leave it
    w, h = _size(width, height)
    lite = Z_LITE in have and Z_FULL in have
    strength, until = (1.0, 1.0) if lite else (strength, until)
    g = _loaders(_z(have), "lumina2")
    if fine:
        g |= {"rest": {"class_type": "LoadImage", "inputs": {"image": fine}},
              "whole": {"class_type": "ImageBlend", "inputs": {"image1": ["load", 0], "image2": ["rest", 0], "blend_factor": 1 / 256, "blend_mode": "normal"}}}
    g |= {"load": {"class_type": "LoadImage", "inputs": {"image": depth}},
          "fit": {"class_type": "ImageScale", "inputs": {"image": ["whole" if fine else "load", 0], "upscale_method": "bicubic", "width": w, "height": h, "crop": "center"}},         # lanczos goes through 256 greys again
          "patch": {"class_type": "ModelPatchLoader", "inputs": {"name": Z_LITE if lite else Z_CONTROL}},
          "held": {"class_type": "ZImageFunControlnet", "inputs": {"model": ["unet", 0], "model_patch": ["patch", 0], "vae": ["vae", 0], "strength": strength,
                                                                   "image": ["fit", 0], "start_percent": 0, "end_percent": until}},
          "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
          "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
          "ms": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["held", 0], "shift": 3}},
          "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
          "run": {"class_type": "KSampler", "inputs": {"model": ["ms", 0], "positive": ["pos", 0], "negative": ["neg", 0], "latent_image": ["latent", 0], "seed": _seed(),
                  "steps": 8 if lite else 9, "cfg": 1, "sampler_name": "res_multistep", "scheduler": "simple", "denoise": 1}},
          "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
          "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "vaultone"}}}
    if over:
        g |= {"rough": {"class_type": "LoadImage", "inputs": {"image": over}},
              "laid": {"class_type": "ImageScale", "inputs": {"image": ["rough", 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "center"}},
              "latent": {"class_type": "VAEEncode", "inputs": {"pixels": ["laid", 0], "vae": ["vae", 0]}}}
        g["run"]["inputs"]["denoise"] = free
    return g


QWEN_EDIT = ("qwen_image_edit_2511_fp8_lightning_4step.safetensors", "qwen_2.5_vl_7b_fp8_scaled.safetensors",
             "qwen_image_vae.safetensors")
WAN14 = ("wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
         "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan_2.1_vae.safetensors",
         "wan22_i2v_high_lightx2v_4step_r64.safetensors", "wan22_i2v_low_lightx2v_4step_r64.safetensors")
RIFE = "rife_v4.26.safetensors"
SEEDVR2 = ("seedvr2_3b_int8_convrot.safetensors", "seedvr2_ema_vae_fp16.safetensors")
RELAYVSR = ("relayvsr_x2_lightx2v_int8_convrot.safetensors", "relayvsr_flash_vae_x2_fp32.safetensors")
ACE_STEP = "ace_step_1.5_turbo_aio.safetensors"


QWEN_FULL = "qwen_image_edit_2511_int8_convrot.safetensors"       # the same editor without the 4-step shortcut, which gives skin a plastic look
EDIT_NEGATIVE = ("plastic skin, waxy skin, airbrushed, beauty filter, oversaturated, CGI, 3D render, mannequin, extra fingers, extra limbs, a copied person, "
                 "text, watermark")


def scene(cfg: dict, image: str, prompt: str, width=768, height=1344, extra: list[str] = (), steps: int = 4) -> dict:
    """Qwen-Image-Edit 2511 (4-step): the uploaded product photo, re-shot as a
    realistic scene. The product keeps its look; supplier text and collage go.
    `extra`: up to two more uploaded photos of the same product (other angles).
    `steps` over 4: the full editor with real guidance, 20 to 40 steps, where it is installed; minutes instead of seconds, for films."""
    from .media import available_models
    have = available_models(cfg)
    full = steps > 4 and QWEN_FULL in have
    gone = missing(have, QWEN_EDIT[1:] if full else QWEN_EDIT)
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    w, h = _size(width, height)
    g = _loaders((QWEN_FULL, *QWEN_EDIT[1:]) if full else QWEN_EDIT, "qwen_image")
    refs = {"image1": ["scaled", 0]}
    for j, name in enumerate(list(extra)[:2], start=2):
        g[f"img{j}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[f"scaled{j}"] = {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": [f"img{j}", 0],
                           "upscale_method": "lanczos", "megapixels": 1.0, "resolution_steps": 1}}
        refs[f"image{j}"] = [f"scaled{j}", 0]
    g |= {
        "img": {"class_type": "LoadImage", "inputs": {"image": image}},
        "scaled": {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["img", 0], "upscale_method": "lanczos",
                                                                       "megapixels": 1.0, "resolution_steps": 1}},
        "pos0": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {"clip": ["clip", 0], "prompt": prompt,
                                                                          "vae": ["vae", 0], **refs}},
        "neg0": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": {"clip": ["clip", 0], "prompt": EDIT_NEGATIVE if full else "",
                                                                          "vae": ["vae", 0], **refs}},
        "pos": {"class_type": "FluxKontextMultiReferenceLatentMethod",
                "inputs": {"conditioning": ["pos0", 0], "reference_latents_method": "index_timestep_zero"}},
        "neg": {"class_type": "FluxKontextMultiReferenceLatentMethod",
                "inputs": {"conditioning": ["neg0", 0], "reference_latents_method": "index_timestep_zero"}},
        "ms": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["unet", 0], "shift": 3.1}},
        "norm": {"class_type": "CFGNorm", "inputs": {"model": ["ms", 0], "strength": 1}},
        "latent": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "run": {"class_type": "KSampler", "inputs": {"model": ["norm", 0], "positive": ["pos", 0], "negative": ["neg", 0],
                "latent_image": ["latent", 0], "seed": _seed(), "steps": steps if full else 4, "cfg": 4 if full else 1,
                "sampler_name": "euler", "scheduler": "simple", "denoise": 1}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "vaultone-scene"}},
    }
    return g


def motion(cfg: dict, image: str, prompt: str, seconds: float = 5, width=576, height=1024,
           upscale: tuple[int, int] | None = None, loras: tuple[str, str] | None = None,
           free_steps: int = 0) -> dict:
    """Wan 2.2 14B image-to-video with the 4-step lightx2v LoRAs (high-noise
    pass for motion, low-noise pass for detail), optionally SeedVR2 to restore
    detail at `upscale` size, then RIFE to double the frame rate: 16 -> 32 fps."""
    from .media import available_models
    have = available_models(cfg)
    gone = missing(have, WAN14 + (RIFE,))
    sharp = enhance(have, ["decode", 0], *upscale) if upscale else {}
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    high, low, te, vae, lora_hi, lora_lo = WAN14
    # the slow-mo fix pair moves about twice as much at the same speed
    lora_hi, lora_lo = loras or (MOTION_FIX if not missing(have, MOTION_FIX) else (lora_hi, lora_lo))
    frames = max(17, min(int(float(seconds) * 16), 81)) // 4 * 4 + 1
    w, h = _size(width, height)
    seed = _seed()

    def stage(name, unet, lora):
        return {f"{name}_unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
                f"{name}_lora": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": [f"{name}_unet", 0],
                                                                                "lora_name": lora, "strength_model": 1.0}},
                f"{name}_ms": {"class_type": "ModelSamplingSD3", "inputs": {"model": [f"{name}_lora", 0], "shift": 5.0}}}

    # `free_steps` > 0: the first steps run on the plain high-noise model at real CFG,
    # which brings back the full-speed motion the 4-step LoRAs flatten (the
    # "three sampler" recipe); the LoRA passes then finish in their usual steps.
    total, half = (8, 4) if free_steps else (4, 2)

    def sampler(model, latent, start, end, cfg_=1.0):
        return {"class_type": "KSamplerAdvanced", "inputs": {
            "model": [model, 0], "add_noise": "enable" if start == 0 else "disable",
            "noise_seed": seed if start == 0 else 0, "steps": total, "cfg": cfg_, "sampler_name": "euler",
            "scheduler": "simple", "positive": ["i2v", 0], "negative": ["i2v", 1], "latent_image": latent,
            "start_at_step": start, "end_at_step": end if end < total else 10000,
            "return_with_leftover_noise": "enable" if end < total else "disable"}}

    g = {**stage("hi", high, lora_hi), **stage("lo", low, lora_lo),
         "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": te, "type": "wan", "device": "default"}},
         "vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}},
         "img": {"class_type": "LoadImage", "inputs": {"image": image}},
         "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
         "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": WAN_NEGATIVE}},
         "i2v": {"class_type": "WanImageToVideo", "inputs": {"positive": ["pos", 0], "negative": ["neg", 0],
                 "vae": ["vae", 0], "start_image": ["img", 0], "width": w, "height": h, "length": frames,
                 "batch_size": 1}},
         "s1": sampler("hi_ms", ["s0", 0] if free_steps else ["i2v", 2], min(free_steps, half - 1), half),
         "s2": sampler("lo_ms", ["s1", 0], half, total),
         "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["s2", 0], "vae": ["vae", 0]}},
         "rife": {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": RIFE}},
         "smooth": {"class_type": "FrameInterpolate", "inputs": {"interp_model": ["rife", 0],
                    "images": ["sharp", 0] if sharp else ["decode", 0], "multiplier": 2}},
         "video": {"class_type": "CreateVideo", "inputs": {"images": ["smooth", 0], "fps": 32}},
         "save": {"class_type": "SaveVideo", "inputs": {"video": ["video", 0], "filename_prefix": "vaultone",
                                                        "format": "mp4", "codec": "h264"}}}
    if free_steps:
        g |= {"free_ms": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["hi_unet", 0], "shift": 5.0}},
              "s0": sampler("free_ms", ["i2v", 2], 0, min(free_steps, half - 1), 3.5)}
    return g | sharp


# On the same clip, SeedVR2 makes fur look oily and crunchy
# (the "too shiny" look); RelayVSR at 0.6 detail is natural and 20x faster.
RELAY_DETAIL = 0.6
MOTION_FIX = ("wan2.2_i2v_lightx2v_motion_fix_high.safetensors", "wan2.2_i2v_lightx2v_motion_fix_low.safetensors")


def enhance(have: set, images: list, width: int, height: int) -> dict:
    """The best installed upscaler for these frames (output node "sharp"); {} for none."""
    if not missing(have, RELAYVSR):
        return relayvsr(images, RELAY_DETAIL)
    if not missing(have, SEEDVR2):
        return seedvr2(images, width, height)
    return {}


LTX = ("ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",
       "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", "ltx-2.5-video-vae-bf16.safetensors",
       "ltx-2.5-audio-vae-bf16.safetensors", "ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors")
LTX_NEGATIVE = ("slow motion, oversharpened, glossy, greasy shine, plastic, waxy, cartoon, CGI, video game, "
                "morphing, extra limbs, flicker, text, watermark")


REFINE = "ltx-2.5-22b-ic-lora-refine-details-1.0.safetensors"
LTX_DEV = "ltx-2.5-22b-dev-transformer-comfy-int8-convrot.safetensors"   # off: won 1 of 6 against distilled, lost 3, at 2x the time
REFINE_LOOK = ("sharp photographic detail, crisp faces and clothing texture, natural grain, "
               "high resolution footage, real phone video")
REFINE_NEGATIVE = ("blurry, soft focus, shallow depth of field, bokeh, motion blur, low resolution, painting, "
                   "watermark, oversharpened, glossy, waxy skin, plastic, cartoon, CGI")


def refine(cfg: dict, video: str, frames: int, width: int = 1088, height: int = 1920, look: str = REFINE_LOOK,
           strength: float = 1.0, tile=(1088, 1920)) -> dict:
    """Lightricks' Refine-Details IC-LoRA (LTX-2.5 distilled, 8 steps): re-renders a
    clip frame for frame with the texture, edges and grain of a native capture,
    replacing the generated softness (official V2V tiled-fusion template). `video`
    is an uploaded .mp4; `frames` its frame count (made 8n+1 here). The look
    prompt names no objects: anything named stamps into every tile.
    Not in the ad pipeline: at the clip's own size (1088x1920) it smoothed skin
    rather than adding texture, at ~75 s per second of video. It is made for 2x
    upscaling (e.g. to 2176x3840 for a 4K master)."""
    from .media import available_models
    unet, te, vae = LTX[0], LTX[1], LTX[2]
    gone = missing(available_models(cfg), (unet, te, vae, REFINE))
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    w, h = _size(width, height, 32)
    n = max(9, (int(frames) - 1) // 8 * 8 + 1)
    tw, th = min(tile[0], w), min(tile[1], h)
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "lora": {"class_type": "LTXICLoRALoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": REFINE,
                                                                       "strength_model": strength}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": te, "type": "ltxv", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": look}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": REFINE_NEGATIVE}},
        "cond": {"class_type": "LTXVConditioning", "inputs": {"positive": ["pos", 0], "negative": ["neg", 0],
                                                               "frame_rate": 24}},
        "src": {"class_type": "LoadVideo", "inputs": {"file": video}},
        "parts": {"class_type": "GetVideoComponents", "inputs": {"video": ["src", 0]}},
        "fit": {"class_type": "ImageScale", "inputs": {"image": ["parts", 0], "upscale_method": "lanczos",
                                                        "width": w, "height": h, "crop": "center"}},
        "empty": {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": w, "height": h, "length": n,
                                                                    "batch_size": 1}},
        "guide": {"class_type": "LTXAddVideoICLoRAGuide", "inputs": {
            "positive": ["cond", 0], "negative": ["cond", 1], "vae": ["vae", 0], "latent": ["empty", 0],
            "image": ["fit", 0], "frame_idx": 0, "strength": 1.0, "latent_downscale_factor": ["lora", 1],
            "crop": "disabled", "use_tiled_encode": False, "tile_size": 256, "tile_overlap": 64,
            "use_streaming": True, "tile_frames": n}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "sigmas": {"class_type": "ManualSigmas", "inputs": {
            "sigmas": "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"}},
        "run": {"class_type": "LTXVTiledFusionSampler", "inputs": {
            "model": ["lora", 0], "positive": ["guide", 0], "negative": ["guide", 1], "latents": ["guide", 2],
            "sigmas": ["sigmas", 0], "sampler": ["sampler", 0], "seed": 42, "cfg": 1.0, "tile_width": tw,
            "tile_height": th, "overlap_frac": 0.5, "blend_var": 0.05, "grid_cycle": 1, "tile_frames": n,
            "vae": ["vae", 0]}},
        "decode": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["run", 0], "vae": ["vae", 0],
                                                               "tile_size": 512, "overlap": 64,
                                                               "temporal_size": 128, "temporal_overlap": 32}},
        "video_out": {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": 24}},
        "save": {"class_type": "SaveVideo", "inputs": {"video": ["video_out", 0], "filename_prefix": "vaultone-refine",
                                                        "format": "mp4", "codec": "h264"}},
    }


def ltx(cfg: dict, image: str, prompt: str, seconds: float = 5, width=704, height=1280,
        audio: str | None = None, last: str | None = None, hold: float = 0.7, seed: int | None = None,
        dev: bool = False, follow: str | None = None, freedom: float = 0.975) -> dict:
    """LTX-2.5 22B distilled image-to-video (Lightricks; free under $10M a year), the
    ComfyUI template: half size in 8 steps, latent 2x upscale, 3 refining steps, at
    24 fps. It makes sound too; the ad uses its own voice and music instead.
    `audio` (an uploaded wav): the person speaks exactly that, lips in sync; the
    voice is held fixed while the picture is made (ComfyUI's ia2v template).
    `last` (an uploaded image): the clip must end on it, as in ComfyUI's LTX-2.5 first/last-frame
    template (an LTXVAddGuide at frame -1, cropped off again before decoding). Pinned at both ends,
    the product cannot drift into another shape mid-shot, the way it did in every unpinned clip.
    `follow` (an uploaded clip, same length, 24 fps): the picture is painted over that clip instead of over noise, so
    its camera, positions and timing stay. `freedom` is the noise it starts from: at 0.985 the clip's camera is lost,
    at 0.96 its flat light and plain walls come through."""
    from .media import available_models
    gone = missing(available_models(cfg), LTX)
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    unet, te, vae, avae, up = LTX
    w, h = _size(width, height, 64)
    frames = max(17, min(int(float(seconds) * 24), 241)) // 8 * 8 + 1
    seed = _seed() if seed is None else seed

    def run(name, noise, sigmas, latent, cond="cond", full=False):
        # full: the undistilled dev model with real guidance over 30 steps, where the motion is decided
        return {f"{name}_guide": {"class_type": "LTXVDualCFGGuider", "inputs": {
                    "model": ["udev" if full else "unet", 0], "positive": [cond, 0], "negative": [cond, 1],
                    "video_cfg": 3 if full else 1, "audio_cfg": 7 if full else 1}},
                f"{name}_sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler" if full
                                                                                   else "euler_ancestral"}},
                f"{name}_sigmas": {"class_type": "LTXVScheduler", "inputs": {
                    "steps": 30, "max_shift": 2.05, "base_shift": 0.95, "stretch": True, "terminal": 0.1,
                    "latent": latent}} if full else {"class_type": "ManualSigmas", "inputs": {"sigmas": sigmas}},
                f"{name}_noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": noise}},
                f"{name}": {"class_type": "SamplerCustomAdvanced", "inputs": {
                    "noise": [f"{name}_noise", 0], "guider": [f"{name}_guide", 0], "sampler": [f"{name}_sampler", 0],
                    "sigmas": [f"{name}_sigmas", 0], "latent_image": latent}},
                f"{name}_split": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [name, 0]}}}

    end = bool(last) and not audio
    sigmas = list(LTX_STEPS)
    if follow:
        sigmas = [freedom] + [x for x in sigmas if x < freedom]

    def guide(name, latent, strength):            # the end frame, appended as a keyframe at -1
        return {name: {"class_type": "LTXVAddGuide", "inputs": {
            "positive": ["cond", 0], "negative": ["cond", 1], "vae": ["vae", 0], "latent": latent,
            "image": ["lpre", 0], "frame_idx": -1, "strength": strength}}} if end else {}

    def crop(name, g, latent):                    # the keyframe's latent comes off before it is used
        return {name: {"class_type": "LTXVCropGuides", "inputs": {
            "positive": [g, 0], "negative": [g, 1], "latent": latent}}} if end else {}

    return {
        **({"limg": {"class_type": "LoadImage", "inputs": {"image": last}},
            "lfit": {"class_type": "ImageScale", "inputs": {"image": ["limg", 0], "upscale_method": "lanczos",
                                                             "width": w, "height": h, "crop": "center"}},
            "lpre": {"class_type": "LTXVPreprocess", "inputs": {"image": ["lfit", 0], "img_compression": 18}}}
           if end else {}),
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        **({"udev": {"class_type": "UNETLoader", "inputs": {"unet_name": LTX_DEV, "weight_dtype": "default"}}}
           if dev else {}),
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": te, "type": "ltxv", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}},
        "avae": {"class_type": "VAELoader", "inputs": {"vae_name": avae}},
        "up": {"class_type": "LatentUpscaleModelLoader", "inputs": {"model_name": up}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0],
                "text": "Use the provided start image as the first frame"
                + (" and the provided end image as the final frame anchor. " if end else ". ") + prompt}},
        # distilled, guidance 1: this negative has no effect (the template wires one); rules go in the prompt
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": LTX_NEGATIVE}},
        "cond": {"class_type": "LTXVConditioning", "inputs": {"positive": ["pos", 0], "negative": ["neg", 0],
                                                              "frame_rate": 24}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image}},
        "fit": {"class_type": "ImageScale", "inputs": {"image": ["img", 0], "upscale_method": "lanczos",
                                                        "width": w, "height": h, "crop": "center"}},
        "pre": {"class_type": "LTXVPreprocess", "inputs": {"image": ["fit", 0], "img_compression": 18}},
        **({"clip_in": {"class_type": "LoadVideo", "inputs": {"file": follow}},
            "clip_parts": {"class_type": "GetVideoComponents", "inputs": {"video": ["clip_in", 0]}},
            "clip_fit": {"class_type": "ImageScale", "inputs": {"image": ["clip_parts", 0], "upscale_method": "lanczos",
                                                                "width": w // 2, "height": h // 2, "crop": "center"}},
            "empty": {"class_type": "VAEEncode", "inputs": {"pixels": ["clip_fit", 0], "vae": ["vae", 0]}}} if follow else
           {"empty": {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": w // 2, "height": h // 2,
                                                                       "length": frames, "batch_size": 1}}}),
        "first": {"class_type": "LTXVImgToVideoInplace", "inputs": {"vae": ["vae", 0], "image": ["pre", 0],
                  "latent": ["empty", 0], "strength": hold, "bypass": False}},
        **({"wav": {"class_type": "LoadAudio", "inputs": {"audio": audio}},
            # a voice that ends before the clip does pulls the lips out of time (sync 2 instead of 8): silence comes after it
            "quiet": {"class_type": "EmptyAudio", "inputs": {"duration": frames / 24, "sample_rate": 44100, "channels": 2}},
            "long": {"class_type": "AudioConcat", "inputs": {"audio1": ["wav", 0], "audio2": ["quiet", 0], "direction": "after"}},
            "cut": {"class_type": "TrimAudioDuration", "inputs": {"audio": ["long", 0], "start_index": 0,
                                                                  "duration": frames / 24}},   # exactly the video's length
            "heard": {"class_type": "LTXVAudioVAEEncode", "inputs": {"audio": ["cut", 0], "audio_vae": ["avae", 0]}},
            "keep": {"class_type": "SolidMask", "inputs": {"value": 0, "width": 1024, "height": 1024}},
            "sound": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["heard", 0], "mask": ["keep", 0]}}}
           if audio else
           {"sound": {"class_type": "LTXVEmptyLatentAudio", "inputs": {"frames_number": frames, "frame_rate": 24,
                                                                      "batch_size": 1, "audio_vae": ["avae", 0]}}}),
        **guide("g1", ["first", 0], 0.7),
        "av1": {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["g1", 2] if end else ["first", 0],
                                                               "audio_latent": ["sound", 0]}},
        **run("s1", seed, ", ".join(str(x) for x in sigmas), ["av1", 0],
              "g1" if end else "cond", full=dev),
        **crop("c1", "g1", ["s1_split", 0]),
        "big": {"class_type": "LTXVLatentUpsampler", "inputs": {"samples": ["c1", 2] if end else ["s1_split", 0],
                                                                 "upscale_model": ["up", 0],
                                                                 "vae": ["vae", 0]}},
        "again": {"class_type": "LTXVImgToVideoInplace", "inputs": {"vae": ["vae", 0], "image": ["pre", 0],
                  "latent": ["big", 0], "strength": 1, "bypass": False}},
        # with a given voice it stays fixed in the second pass too (Lightricks' A2V template);
        # unmasked, the refine pass re-made the audio and the lips followed that, not the voice you hear
        **({"held": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["s1_split", 1], "mask": ["keep", 0]}}}
           if audio else {}),
        **guide("g2", ["again", 0], 1.0),
        "av2": {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["g2", 2] if end else ["again", 0],
                                                               "audio_latent": ["held" if audio else "s1_split", 1 if not audio else 0]}},
        **run("s2", 42, "0.909375, 0.725, 0.421875, 0.0" if audio else "0.85, 0.7250, 0.4219, 0.0", ["av2", 0],
              "g2" if end else "cond"),
        **crop("c2", "g2", ["s2_split", 0]),
        "decode": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["c2", 2] if end else ["s2_split", 0],
                                                              "vae": ["vae", 0],
                   "tile_size": 512, "overlap": 64, "temporal_size": 64, "temporal_overlap": 16}},
        # without a given voice, LTX's own sound of the scene (made with the picture, in sync) is kept
        **({} if audio else {"sfx": {"class_type": "LTXVAudioVAEDecode", "inputs": {"samples": ["s2_split", 1],
                                                                                    "audio_vae": ["avae", 0]}}}),
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["decode", 0], "fps": 24,
                                                          **({} if audio else {"audio": ["sfx", 0]})}},
        "save": {"class_type": "SaveVideo", "inputs": {"video": ["video", 0], "filename_prefix": "vaultone-ltx",
                                                       "format": "mp4", "codec": "h264"}},
    }


LTX_DETAIL = "ltx-2.5-22b-ic-lora-pixel-spatial-upscaler-x2-1.0.safetensors"


def ltx_fine(g: dict, have) -> dict:
    """Lightricks' production recipe (DFR) laid over a graph of `ltx`: the half-size draft stays in view of the full-size pass as its reference, and
    one sharp keyframe a second is drawn with it. Bodies and objects keep their shape: with the plain second pass a seated man stood up and a
    coffee pot melted into a cup (12-23, 3 shots, same seeds). About half as long again. Not with a fixed last frame."""
    if LTX_DETAIL not in have or "g1" in g:
        return g
    node = lambda kind, **inputs: {"class_type": kind, "inputs": inputs}                                    # noqa: E731
    keys = lambda src, latent, **k: node("LTXVAddGeneratedKeyframes", positive=[src, 0], negative=[src, 1], vae=["vae", 0], latent=latent, interval_frames=24,      # noqa: E731
                                         frame_indices="", **k)
    apart = lambda src, latent: node("LTXVSeparateGeneratedKeyframes", positive=[src, 0], negative=[src, 1], latent=latent, keyframes_to_batch=False)               # noqa: E731
    g |= {"k1": keys("cond", ["first", 0]), "sep": apart("k1", ["s1_split", 0]),
          "bigk": node("LTXVLatentUpsampler", samples=["sep", 3], upscale_model=["up", 0], vae=["vae", 0]),
          "k2": keys("sep", ["again", 0], keyframes=["bigk", 0]),
          "ref": node("LTXVAddLatentGuide", positive=["k2", 0], negative=["k2", 1], vae=["vae", 0], latent=["k2", 2], guiding_latent=["sep", 2], latent_idx=0, strength=1.0),
          "detail": node("LoraLoaderModelOnly", model=["unet", 0], lora_name=LTX_DETAIL, strength_model=1.0),
          "sep2": apart("ref", ["s2_split", 0]), "crop2": node("LTXVCropGuides", positive=["sep2", 0], negative=["sep2", 1], latent=["sep2", 2])}
    for name, change in (("av1", {"video_latent": ["k1", 2]}), ("s1_guide", {"positive": ["k1", 0], "negative": ["k1", 1]}), ("s1_sampler", {"sampler_name": "euler"}),
                         ("big", {"samples": ["sep", 2]}), ("av2", {"video_latent": ["ref", 2]}),
                         ("s2_guide", {"model": ["detail", 0], "positive": ["ref", 0], "negative": ["ref", 1]}), ("s2_sampler", {"sampler_name": "euler"}),
                         ("s2_sigmas", {"sigmas": "0.909375, 0.725, 0.421875, 0.0"}), ("decode", {"samples": ["crop2", 2]})):
        g[name]["inputs"] |= change
    return g


LTX_CAST = "LTX-2.5-Licon-MSR-V2.safetensors"            # Apache-2.0, 2.2 GB; its nodes: github.com/liconstudio/ComfyUI-LTX2.5-MSR, Apache-2.0


def ltx_cast(g: dict, people: list[str], place: str = "") -> dict:
    """The faces of the people (uploaded, four at most) and the empty place stay in view of the video model over a whole shot of `ltx` that has a first
    frame. Without them it forgets who is who as soon as the camera moves: after 4 s the waitress was an older woman with a name badge (12-23). Never without a
    first frame: then it stages the shot itself, with one man twice. The words must say who is on which picture ("Image 1: ...")."""
    node = lambda kind, **inputs: {"class_type": kind, "inputs": inputs}                                    # noqa: E731
    g["cast"] = node("ComfyUILTX25MSRICLoRALoader", model=["unet", 0], lora_name=LTX_CAST, strength_model=1.0)
    who = {}
    for i, name in enumerate(people[:4]):
        g[f"who{i}"], who[f"pic{i + 1}"] = node("LoadImage", image=name), [f"who{i}", 0]
    if place:
        g["where"], who["background"] = node("LoadImage", image=place), ["where", 0]
    for k, latent, split in (("1", "first", "s1_split"), ("2", "again", "s2_split")):
        g[f"in{k}"] = node("ComfyUILTX25MSRMultiReferenceGuide", positive=["cond", 0], negative=["cond", 1], vae=["vae", 0], latent=[latent, 0], msr_parameters=["cast", 1],
                           strength=1.0, reference_frames="33", use_tiled_encode=False, tile_size=256, tile_overlap=64, **who)
        g[f"out{k}"] = node("LTXVCropGuides", positive=[f"in{k}", 0], negative=[f"in{k}", 1], latent=[split, 0])
        g[f"av{k}"]["inputs"]["video_latent"] = [f"in{k}", 2]
        g[f"s{k}_guide"]["inputs"] |= {"model": ["cast", 0], "positive": [f"in{k}", 0], "negative": [f"in{k}", 1]}
    g["big"]["inputs"]["samples"], g["decode"]["inputs"]["samples"] = ["out1", 2], ["out2", 2]
    return g


LTX_PLAN = "ltx-2.3-22b-ic-lora-union-control-ref0.5.safetensors"      # LTX-2 community licence, 654 MB; its nodes: github.com/Lightricks/ComfyUI-LTXVideo
LTX_STEPS = (1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0)


def ltx_plan(g: dict, depth: str, until: float = .909375) -> dict:
    """The moving 3D plan as distances (`depth`, an uploaded clip) holds the first steps of an `ltx` graph with its `ltx_cast`: they decide where the camera is and
    where and how large everything stands. From the step `until` on only the charts are in view, and they decide what it looks like. Held to the end, a man got the
    dummy's body; painted over the plan instead, only 2 to 4 % of it were left and a hand-sized bear came out as big as a child (12-27, one shot, same seed, 13 ways).
    The size of the graph must be a multiple of 128 both ways: the plan is seen at half the size of the draft."""
    node = lambda kind, **inputs: {"class_type": kind, "inputs": inputs}                                    # noqa: E731
    at = LTX_STEPS.index(until)
    sigmas = lambda part: ", ".join(map(str, part))                                                         # noqa: E731
    g["again"]["inputs"]["bypass"] = g["first"]["inputs"]["bypass"] = True                                  # no picture is the first frame
    g["pos"]["inputs"]["text"] = g["pos"]["inputs"]["text"].removeprefix("Use the provided start image as the first frame. ")
    charts = {k: v for k, v in g["in1"]["inputs"].items() if k not in ("positive", "negative", "latent")}
    g |= {"plan": node("LTXICLoRALoaderModelOnly", model=["cast", 0], lora_name=LTX_PLAN, strength_model=1.0),
          "deep_in": node("LoadVideo", file=depth), "deep": node("GetVideoComponents", video=["deep_in", 0]),
          "held1": node("LTXAddVideoICLoRAGuide", positive=["cond", 0], negative=["cond", 1], vae=["vae", 0], latent=["first", 0], image=["deep", 0], frame_idx=0, strength=1.0,
                        latent_downscale_factor=["plan", 1], crop="center", use_tiled_encode=False, tile_size=256, tile_overlap=64),
          # the second half of the draft: the same noise goes on, without the plan
          "free": node("LTXVCropGuides", positive=["in1", 0], negative=["in1", 1], latent=["s1_split", 0]),
          "in3": node("ComfyUILTX25MSRMultiReferenceGuide", positive=["cond", 0], negative=["cond", 1], latent=["free", 2], **charts),
          "av3": node("LTXVConcatAVLatent", video_latent=["in3", 2], audio_latent=["s1_split", 1]),
          "s3_guide": node("LTXVDualCFGGuider", model=["cast", 0], positive=["in3", 0], negative=["in3", 1], video_cfg=1, audio_cfg=1),
          "s3_sampler": node("KSamplerSelect", sampler_name="euler_ancestral"), "s3_sigmas": node("ManualSigmas", sigmas=sigmas(LTX_STEPS[at:])), "s3_noise": node("DisableNoise"),
          "s3": node("SamplerCustomAdvanced", noise=["s3_noise", 0], guider=["s3_guide", 0], sampler=["s3_sampler", 0], sigmas=["s3_sigmas", 0], latent_image=["av3", 0]),
          "s3_split": node("LTXVSeparateAVLatent", av_latent=["s3", 0])}
    g["in1"]["inputs"] |= {"positive": ["held1", 0], "negative": ["held1", 1], "latent": ["held1", 2]}
    g["s1_guide"]["inputs"]["model"], g["s1_sigmas"]["inputs"]["sigmas"] = ["plan", 0], sigmas(LTX_STEPS[:at + 1])
    g["out1"]["inputs"] = {"positive": ["in3", 0], "negative": ["in3", 1], "latent": ["s3_split", 0]}
    g["av2"]["inputs"]["audio_latent"] = ["s3_split", 1]
    return g


def seedvr2(images: list, width: int, height: int) -> dict:
    """SeedVR2 3B (one step, ComfyUI's own template): resize, then restore real
    detail at the new size; long clips are done in chunks to fit in VRAM."""
    unet, vae = SEEDVR2
    return {
        "vr_unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "vr_vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}},
        "vr_resize": {"class_type": "ImageScale", "inputs": {"image": images, "upscale_method": "lanczos",
                                                             "width": width, "height": height, "crop": "disabled"}},
        "vr_pre": {"class_type": "SeedVR2Preprocess", "inputs": {"resized_images": ["vr_resize", 0]}},
        "vr_enc": {"class_type": "VAEEncode", "inputs": {"pixels": ["vr_pre", 0], "vae": ["vr_vae", 0]}},
        "vr_chunk": {"class_type": "SeedVR2TemporalChunk", "inputs": {"latent": ["vr_enc", 0], "temporal_overlap": 0,
                                                                     "chunking_mode": "auto"}},
        "vr_cond": {"class_type": "SeedVR2Conditioning", "inputs": {"model": ["vr_unet", 0],
                                                                   "vae_conditioning": ["vr_chunk", 0]}},
        "vr_run": {"class_type": "KSampler", "inputs": {"model": ["vr_unet", 0], "positive": ["vr_cond", 0],
                   "negative": ["vr_cond", 1], "latent_image": ["vr_chunk", 0], "seed": _seed(), "steps": 1,
                   "cfg": 1, "sampler_name": "euler", "scheduler": "simple", "denoise": 1}},
        "vr_merge": {"class_type": "SeedVR2TemporalMerge", "inputs": {"latents": ["vr_run", 0], "temporal_overlap": 0}},
        "vr_dec": {"class_type": "VAEDecode", "inputs": {"samples": ["vr_merge", 0], "vae": ["vr_vae", 0]}},
        "sharp": {"class_type": "SeedVR2PostProcessing", "inputs": {"images": ["vr_dec", 0],
                  "original_resized_images": ["vr_resize", 0], "color_correction_method": "lab"}},
    }


def relayvsr(images: list, detail: float = 0.6) -> dict:
    """RelayVSR x2 (Apache-2.0, one step): twice the size with real detail.
    `detail` < 1 keeps part of the plain upscale: full detail reads as oversharpened
    fur and greasy highlights, which is what gives AI video away. Output: "sharp"."""
    unet, vae = RELAYVSR
    return {
        "vsr_unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "vsr_vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}},
        "vsr_cond": {"class_type": "RelayVSRConditioning", "inputs": {"model": ["vsr_unet", 0], "images": images}},
        "vsr_neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["vsr_cond", 0]}},
        "vsr_run": {"class_type": "KSampler", "inputs": {"model": ["vsr_unet", 0], "positive": ["vsr_cond", 0],
                    "negative": ["vsr_neg", 0], "latent_image": ["vsr_cond", 1], "seed": 0, "steps": 1, "cfg": 1,
                    "sampler_name": "euler", "scheduler": "simple", "denoise": 1}},
        "sharp": {"class_type": "VSRDecode", "inputs": {"vae": ["vsr_vae", 0], "samples": ["vsr_run", 0],
                  "images": images, "detail": detail}},
    }


def music(cfg: dict, tags: str, seconds: float, bpm: int = 110, lyrics: str = "") -> dict:
    """ACE-Step 1.5 turbo: an instrumental bed for an ad (MIT; the project says
    it was trained only on licensed and royalty-free music)."""
    from . import beat
    from .media import available_models
    tags, named = beat.sheet(tags)
    if ACE_STEP not in available_models(cfg):
        raise RuntimeError("model file not installed: " + ACE_STEP)
    secs = round(max(5.0, min(float(seconds), 240.0)), 1)
    seed = _seed() % 2**31
    return {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ACE_STEP}},
        "pos": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
            "clip": ["ckpt", 1], "tags": tags, "lyrics": lyrics.strip() or "[Instrumental]", "seed": seed, "bpm": int(bpm),
            "duration": secs, "timesignature": "4", "language": "en", "keyscale": "C major",
            "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0,
            "min_p": 0.0, **named}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
        "ms": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["ckpt", 0], "shift": 3}},
        "latent": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": secs, "batch_size": 1}},
        "run": {"class_type": "KSampler", "inputs": {"model": ["ms", 0], "positive": ["pos", 0], "negative": ["neg", 0],
                "latent_image": ["latent", 0], "seed": seed, "steps": 8, "cfg": 1, "sampler_name": "euler",
                "scheduler": "simple", "denoise": 1}},
        "decode": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["run", 0], "vae": ["ckpt", 2]}},
        "save": {"class_type": "SaveAudio", "inputs": {"audio": ["decode", 0], "filename_prefix": "vaultone-music"}},
    }


TALK = ("Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors", "wan2.1_infiniteTalk_multi_fp16.safetensors",
        "wav2vec2-chinese-base_fp16.safetensors", "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
        "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan_2.1_vae.safetensors")


def talk(cfg: dict, image: str, audio: str, prompt: str, seconds: float, width=480, height=832,
         upscale: tuple[int, int] | None = None) -> dict:
    """InfiniteTalk on Wan 2.1 14B (ComfyUI's template, 6 steps with lightx2v):
    the person in `image` says `audio` (an uploaded wav), lips in sync, at 25 fps.
    Optionally SeedVR2 to `upscale` size: faces gain the most from it."""
    from .media import available_models
    have = available_models(cfg)
    gone = missing(have, TALK)
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    sharp = enhance(have, ["decode", 0], *upscale) if upscale else {}
    unet, patch, enc, lora, te, vae = TALK
    frames = max(17, min(int(float(seconds) * 25) + 4, 81)) // 4 * 4 + 1
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "lora": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": lora,
                                                                 "strength_model": 1.0}},
        "patch": {"class_type": "ModelPatchLoader", "inputs": {"name": patch}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": te, "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image}},
        "wav": {"class_type": "LoadAudio", "inputs": {"audio": audio}},
        "enc": {"class_type": "AudioEncoderLoader", "inputs": {"audio_encoder_name": enc}},
        "heard": {"class_type": "AudioEncoderEncode", "inputs": {"audio_encoder": ["enc", 0], "audio": ["wav", 0]}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
        "it": {"class_type": "WanInfiniteTalkToVideo", "inputs": {
            "mode": "single_speaker", "model": ["lora", 0], "model_patch": ["patch", 0], "positive": ["pos", 0],
            "negative": ["neg", 0], "vae": ["vae", 0], "width": width, "height": height, "length": frames,
            "audio_encoder_output_1": ["heard", 0], "motion_frame_count": 9, "audio_scale": 1.0,
            "start_image": ["img", 0]}},
        "guide": {"class_type": "CFGGuider", "inputs": {"model": ["it", 0], "positive": ["it", 1],
                                                        "negative": ["it", 2], "cfg": 1}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "sigmas": {"class_type": "BasicScheduler", "inputs": {"model": ["it", 0], "scheduler": "normal",
                                                              "steps": 6, "denoise": 1}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": _seed()}},
        "run": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["noise", 0], "guider": ["guide", 0],
                "sampler": ["sampler", 0], "sigmas": ["sigmas", 0], "latent_image": ["it", 3]}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
        "video": {"class_type": "CreateVideo", "inputs": {"images": ["sharp", 0] if sharp else ["decode", 0],
                                                          "fps": 25}},
        "save": {"class_type": "SaveVideo", "inputs": {"video": ["video", 0], "filename_prefix": "vaultone-talk",
                                                       "format": "mp4", "codec": "h264"}},
    }
    return g | sharp


IDEOGRAM = ("ideogram_4.6_int8_convrot.safetensors", "qwen3vl_8b_int8_convrot.safetensors", "flux2-vae.safetensors",
            "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors")


CUTTER = "birefnet.safetensors"


def cutout_mask(image: str, model: str = CUTTER) -> dict:
    """BiRefNet's foreground mask of a photo: the product's own pixels, never redrawn (a Qwen-Edit cut-out
    turned G2's grey coat orange and put it on a man)."""
    return {"img": {"class_type": "LoadImage", "inputs": {"image": image}},
            "bg": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": model}},
            "mask": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["bg", 0], "image": ["img", 0]}},
            "pic": {"class_type": "MaskToImage", "inputs": {"mask": ["mask", 0]}},
            "save": {"class_type": "SaveImage", "inputs": {"images": ["pic", 0], "filename_prefix": "vaultone-mask"}}}


def cut_out(graph: dict, model: str = CUTTER) -> dict:
    """A picture workflow whose saved picture has a see-through ground: only the thing itself is left."""
    save = next(n for n in graph.values() if n["class_type"] == "SaveImage")
    made, save["inputs"]["images"] = save["inputs"]["images"], ["cut_out", 0]
    return {**graph, "cut_bg": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": model}},
            "cut_mask": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["cut_bg", 0], "image": made}},
            "cut_away": {"class_type": "InvertMask", "inputs": {"mask": ["cut_mask", 0]}},          # the next node wants what is see-through
            "cut_out": {"class_type": "JoinImageWithAlpha", "inputs": {"image": made, "alpha": ["cut_away", 0]}}}


FLUX3 = ("flux3-image-klein-bf16.safetensors", "qwen3vl_4b_bf16.safetensors", "flux2-vae.safetensors")


def flux3_ok(cfg: dict | None = None) -> bool:
    """FLUX 3 Klein has a licence with conditions, so it is an explicit switch, off by default: VAULTONE_FLUX3=on, or "flux3": true in <home>/media.json."""
    return os.environ.get("VAULTONE_FLUX3", "").lower() in ("on", "1", "true") or (cfg or {}).get("flux3") is True


def flux3(images: list[str], prompt: str, width: int, height: int, seed: int | None = None) -> dict:
    """FLUX 3 Klein: the first uploaded picture edited, with people or things from the others. It sets a known person into a picture better than any other
    editor here, but it does not read a 3D plan: the camera comes from whatever photograph it is given.
    Never the seed the first picture was drawn with: the same noise gives that picture back, whatever the words ask (eight of eight edits, 12-29: at most the product was put in)."""
    unet, te, vae = FLUX3
    n = lambda kind, **i: {"class_type": kind, "inputs": i}                                     # noqa: E731
    g = {"unet": n("UNETLoader", unet_name=unet, weight_dtype="default"), "clip": n("CLIPLoader", clip_name=te, type="flux3", device="default"),
         "vae": n("VAELoader", vae_name=vae), "pos": n("CLIPTextEncode", clip=["clip", 0], text=prompt)}
    last = ["pos", 0]
    for i, image in enumerate(images):
        g |= {f"img{i}": n("LoadImage", image=image),
              f"fit{i}": n("ImageScaleToTotalPixels", image=[f"img{i}", 0], upscale_method="lanczos", megapixels=1.0, resolution_steps=16),
              f"enc{i}": n("VAEEncode", pixels=[f"fit{i}", 0], vae=["vae", 0]), f"ref{i}": n("ReferenceLatent", conditioning=last, latent=[f"enc{i}", 0])}
        last = [f"ref{i}", 0]
    return g | {
        "latent": n("EmptyFlux2LatentImage", width=width, height=height, batch_size=1), "sigmas": n("Flux2Scheduler", steps=16, width=width, height=height),
        "guide": n("BasicGuider", model=["unet", 0], conditioning=last), "sampler": n("KSamplerSelect", sampler_name="euler"),
        "noise": n("RandomNoise", noise_seed=_seed() if seed is None else seed),
        "run": n("SamplerCustomAdvanced", noise=["noise", 0], guider=["guide", 0], sampler=["sampler", 0], sigmas=["sigmas", 0], latent_image=["latent", 0]),
        "decode": n("VAEDecode", samples=["run", 0], vae=["vae", 0]), "save": n("SaveImage", images=["decode", 0], filename_prefix="vaultone-flux3")}


def ideogram_clean(cfg: dict, image: str) -> dict:
    """Ideogram 4.6 as a precise editor: the supplier photo with every bit of
    text, badge, arrow and inset removed, everything else kept (its Snapback
    pastes back the untouched pixels). The clean photo then feeds the scenes."""
    g = ideogram_scene(cfg, image, "Remove all text, captions, logos, labels, icons, arrows, callout circles, inset "
                       "detail pictures and graphic overlays, and fill those areas naturally with the background. "
                       "Keep the product, the animal or person and the scene exactly as they are.", magic=False)
    g["decode"]["inputs"]["samples"] = ["run", 0]
    g["run"]["inputs"]["latent_image"] = ["refl", 2]          # the photo's own size
    g["sigmas"]["inputs"] |= {"width": ["size", 0], "height": ["size", 1]}
    g["size"] = {"class_type": "GetImageSize", "inputs": {"image": ["ref1", 0]}}
    g["snap"] = {"class_type": "Ideogram46Snapback", "inputs": {"image": ["decode", 0], "reference": ["ref1", 0],
                 "change_threshold": 15.0, "blur": 8.0, "feather": 60.0, "shade_match": True}}
    g["save"]["inputs"]["images"] = ["snap", 0]
    del g["latent"]
    return g


def ideogram_scene(cfg: dict, image: str, prompt: str, width=768, height=1344, extra: list[str] = (),
                   magic: bool = True) -> dict:
    """Ideogram 4.6 Dev (int8, ComfyUI's template, 12 steps): the uploaded
    product photo re-shot as the scene in `prompt`, at a 9:16 size of our own.
    `magic`: Ideogram's prompt writer (Qwen3-VL + its LoRA) looks at the photo
    and expands the prompt first, as Ideogram's own app does."""
    from .media import available_models
    gone = missing(available_models(cfg), IDEOGRAM)
    if gone:
        raise RuntimeError("model files not installed: " + ", ".join(gone))
    unet, te, vae, lora = IDEOGRAM
    w, h = _size(width, height, step=16)
    refs = [image] * bool(image) + list(extra)[:2]           # no picture: drawn from the words alone
    g = {"unet": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
         "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": te, "type": "ideogram4", "device": "default"}},
         "vae": {"class_type": "VAELoader", "inputs": {"vae_name": vae}}}
    for j, name in enumerate(refs, start=1):
        g[f"img{j}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g[f"ref{j}"] = {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": [f"img{j}", 0],
                        "upscale_method": "lanczos", "megapixels": 1.0, "resolution_steps": 32}}
    images = {f"images.image{j}": [f"ref{j}", 0] for j in range(1, len(refs) + 1)}
    text = prompt
    if magic:
        g["lora"] = {"class_type": "LoraLoader", "inputs": {"model": ["unet", 0], "clip": ["clip", 0],
                     "lora_name": lora, "strength_model": 0, "strength_clip": 1}}
        g["magic"] = {"class_type": "Ideogram46MagicPrompt", "inputs": {"clip": ["lora", 1], "prompt": prompt,
                      "seed": _seed() % 2**32, "max_length": 8192, "temperature": 0.7, "top_k": 20, "top_p": 0.8,
                      **images}}
        text = ["magic", 0]
    g |= {
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": text}},
        "refl": {"class_type": "ReferenceMultiLatent", "inputs": {"positive": ["pos", 0], "resolution": "keep resolution",
                 "vae": ["vae", 0], **images}},
        "latent": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "sigmas": {"class_type": "Ideogram4Scheduler", "inputs": {"steps": 12, "width": w, "height": h, "mu": 1.25,
                                                                 "std": 2.25, "alpha": 0.25}},
        "guide": {"class_type": "BasicGuider", "inputs": {"model": ["unet", 0], "conditioning": ["refl", 0]}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": _seed()}},
        "run": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["noise", 0], "guider": ["guide", 0],
                "sampler": ["sampler", 0], "sigmas": ["sigmas", 0], "latent_image": ["latent", 0]}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["run", 0], "vae": ["vae", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": "vaultone-ideogram"}},
    }
    if not refs:
        g.pop("refl")
        g["guide"]["inputs"]["conditioning"] = ["pos", 0]
    return g
