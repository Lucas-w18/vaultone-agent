# Images and video on your PC

Agents with `generate_image` / `generate_video` make media locally. Nothing
leaves the machine and no account is needed. Results land in the agent's
`media/` folder and show inline in the phone chat.

## Create from a phone

Open **Media ? Create** and choose a destination under **Save to**. Select the main
workspace if the result belongs in your personal gallery. Jobs run locally, one at a
time. The page can be closed while a job runs.

| Tool | Input | Result |
| --- | --- | --- |
| Product photo | One photo and a setting, lighting and camera angle | A vertical scene made with Qwen or Ideogram |
| Clip | One vertical photo and a motion description | A five-second LTX shot at 576 ? 1024 |
| Voiceover | Up to 800 characters, with a new line per phrase | A WAV in Zoey or Miles, plus phrase timings in its JSON sidecar |
| Image | Description, shape and optional taught product | A still from the installed image model |
| Music | Genre, instruments, duration and optional lyrics | A local audio track |
| Ad | Product photos or link and a script | Edited ad variants |
| 3D | Product reference | A GLB model to inspect from every angle |
| Teach | 8–30 photos of the same item | A product adapter to test in Image |
| Game | Game idea and controls | A Godot project with a browser build when checks pass |

Start with **Product photo** and a reference showing just one copy of the item.
**Auto** uses words in your prompt to pick an installed, enabled model. Try “studio
close-up” for Ideogram or “wide shot” for Qwen. Wide framing takes priority.
You can select either available model directly. Gallery details show which one ran.

Check the exact weights before using images in ads. The original
[Ideogram 4 agreement](https://huggingface.co/ideogram-ai/ideogram-4-fp8/blob/main/LICENSE.md)
requires separate commercial permission. The [4.6 Dev agreement, sections 1 and 2](https://ideogram.ai/legal/ideogram-4-6-non-commercial-model-agreement/)
allows qualifying commercial use below US$1 million in gross revenue including
affiliates over the last 12 completed calendar months. Keep eligibility records.
Check employer and client coverage, the exception for delivering finished
outputs and the separate restrictions on model services before enabling it.

Inspect the product against the original, especially lettering,
contact shadows and scale. Open a good image in Gallery, choose **Animate**, and describe
one camera move. This fills in the Clip form without queuing a render until you press
**Make clip**. Save to the same workspace to keep the shots together. Product photo and
Clip share a single reference picker separate from the ad photos. New settings and clips
are AI drafts. Review before using them and enable disclosure when posting.

## Talking to it

Tap the microphone beside the message box, talk, tap again. The words appear in the box, so a misheard one is seen before it is
sent. It runs on the CPU and never waits for a render: under a second for a sentence on a 20-core desktop. Nothing leaves the computer.

1. `pip install -e .[speech]`
2. Put these five files of [istupakov/parakeet-tdt-0.6b-v3-onnx](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx)
   (0.7 GB) into `C:/ai/parakeet` (`~/ai/parakeet` outside Windows): `encoder-model.int8.onnx`, `decoder_joint-model.int8.onnx`,
   `nemo128.onnx`, `vocab.txt`, `config.json`.

A browser gives the microphone only to a local or https address. On a phone that means `tailscale serve` in front of the app,
or the microphone key of the phone's own keyboard, which needs no setup.

## Test product training without replacing a taught product

Use photos of a single variant from different angles. Count original views
separately from crops. Avoid mirroring labels and ribbon lettering. Check for
other products, boxes and overlaid text before training.

From a checkout with the local Musubi and ComfyUI models installed, compare
one shared description with reviewed captions on the same photos.

```sh
python scripts/train_trial.py runs/shared photos teapot --subject "blue ceramic teapot"
python scripts/train_trial.py runs/reviewed photos teapot --captions captions
```

Use a fresh output directory for each run. For `photos/front.jpg`, write
`captions/front.txt` as one UTF-8 line such as `teapot, blue ceramic teapot on
a wooden table, handle on the left`. Every caption starts with the normalized
trigger word and a comma. The script checks the inputs before taking a GPU
turn. It saves `comfy-100.safetensors`, `comfy-200.safetensors` and
`comfy-300.safetensors` in each run directory. Add `--steps 400` for one more
checkpoint. The trial leaves the installed adapters alone.

To compare, point a separate ComfyUI test configuration at one run directory
as a LoRA search path. Use Z-Image Turbo with the same prompt including the
trigger, seed, dimensions and sampler for each checkpoint and a plain control.
Compare captions at the same step and strength. Then vary strength alone.
Check shape, markings, missing or invented features and the requested scene
against the source photos before using a result in an ad.

### Compare a taught product across ad shots

From a checkout, keep the original ad JSON and its sibling `ad-work` directory
together. Choose the shot numbers where the product is visible on its own.
For example, to review the second and fourth shots of a UGC ad, run

```sh
python scripts/product_stills.py media/demo-ad.json runs/check teapot --shots 2 4 --seed 42
```

The new directory contains a plan, full-size PNGs and `comparison.png`.
Each row shows the saved ad still, plain Z-Image and Z-Image with the
installed product LoRA. Both new images use the same trigger word, shot
description and seed. The seed advances by original shot number. The two
new images have no photo or cast reference. Use the original as a visual
baseline and the plain column to isolate the effect of the LoRA.

Use a candid photo style (UGC, documentary, cinematic or film). Talking shots
are excluded. Inspect lettering at full size and compare adjacent shots for
changes in scale, shape and setting. This review leaves the original ad
and automatic scene generation unchanged.

## How it fits together

```
phone chat ──> agent (local model)     ──> generate_image / generate_video
                                          │  harness/media.py: unload Ollama's model,
                                          │  start ComfyUI if needed, send the graph,
                                          ▼  save the output, free VRAM
                                   ComfyUI (C:/ai/ComfyUI_windows_portable, 127.0.0.1:8188)
```

* **ComfyUI** is the engine: the standard local runtime for diffusion models. It
  gets new models first and runs well on 16 GB through fp8/nvfp4 weights and
  offloading. Its UI is at http://127.0.0.1:8188 on the PC if you want to build
  workflows by hand.
* **The harness is the front end.** The language model turns "make me X" into
  a detailed prompt, picks the tool and shows the result. This is the same
  structure Higgsfield uses (a prompt-writing front end over diffusion models),
  except here it runs on your hardware. Higgsfield itself is a
  closed cloud service: there is nothing of it to run locally.
* **ComfyUI stops after 10 idle minutes** (idle it still holds ~0.5 GB of VRAM
  that the language model can use).
* **One GPU, one job.** The model lock means a generation never collides with a
  chat. Ollama reloads its model about 15 s after the generation finishes.

## Installed (2026-12-09)

| Tool / style | Model | License | Speed on the 5070 Ti |
|---|---|---|---|
| image `fast` | Z-Image Turbo (6B, nvfp4) + Qwen3-4B encoder | Apache-2.0 | ~28 s per image; ~40 s when ComfyUI has to start |
| image `uncensored` | Chroma1-HD (8.9B, fp8) + T5-XXL fp8 | Apache-2.0 | 35 s per image |
| video | Wan 2.2 TI2V 5B (fp16) + UMT5 fp8 | Apache-2.0 | 5 s of 1280×704 at 24 fps in ~4.6 min |

Model files are under `ComfyUI/models/`. Graphs are in `harness/workflows.py`
and follow ComfyUI's own templates for each model.

**Uncensored:** Chroma was trained without a content filter and is the
community base for NSFW fine-tunes. Z-Image and Wan have no runtime filter
either. The hard lines still hold, and are checked in code before any model
runs (`harness/hardlines.py`): nothing sexual involving minors, and no sexual
imagery of real people. Setup steps are in `docs/SETUP-MEDIA.md`.

## Video ads: `make_ad` (v3, 2026-12-11)

One call turns a supplier photo, a script, scene directions and hook variants
into finished, postable vertical ads. Everything runs on your PC
(`harness/ads.py`, graphs in `harness/workflows.py`, voice in `harness/tts_qwen.py`).

```
supplier photo (+ up to 2 more angles)
  -> (opt-in, VAULTONE_IDEOGRAM=on) Ideogram 4.6 Dev cleans each photo: text, badges, arrows and insets removed,
     every other pixel kept (Snapback); the clean photo is saved in ad-work/
  -> each scene: Qwen-Image-Edit 2511 (Apache-2.0) re-shoots the product as a real photo
     of that moment (optionally Ideogram 4.6 with magic prompt), then a Z-Image Turbo
     pass at 0.25 strength for real fur, skin and fabric texture
  -> QA: ComfyUI frees the GPU and a local vision model (Qwen4-35B; set
     VAULTONE_QA_MODEL) inspects every still: limbs counted and traced to the body,
     product, leftover text. A bad still is redrawn with the problem added to the prompt
     ("Make sure this does not happen: ..."), up to 3 draws
  -> each still becomes a shot:
       camera move ("orbit: ...", "macro: ...", or by position) -> LTX-2.5 22B distilled
         at 1088x1920, 24 fps (half size in 8 steps, latent 2x upscale, 3 refining steps)
       QA again on 6 frames of each clip (limbs popping in or melting, hands without a
         person, the "show" item missing): re-rolled on Wan 2.2 14B I2V (4-step LoRAs)
         -> RelayVSR x2 (SeedVR2 if RelayVSR is missing) -> RIFE x2
       "talk: ..." -> LTX-2.5 speaks that slot's own voice, once per hook variant: the
         voice is held fixed in both passes and trimmed to the clip, the person faces
         the lens and the scripted action is dropped (InfiniteTalk without LTX)
       lip-sync check: SyncNet scores every talking take (offset in frames, confidence,
         share of frames with the face in view); out of sync or face turned away = a new
         take (up to 3, best kept); 1-4 frames early or late = the clip is moved onto
         the voice (LTX runs about 3 frames ahead)
  -> voice: Qwen3-TTS VoiceDesign (or Ming-3.0-tts with `voice_engine: ming`: breaths
     between long lines, each line timed on Whisper's word timestamps) reads the whole
     script in one take, in a voice described in words; Kokoro is the fallback
  -> music: ACE-Step 1.5 turbo, an instrumental bed ducked under the voice
  -> ffmpeg: hard cuts, hook line on the first shot, 1-3 word captions that end at
     punctuation, light grain, title/price/CTA over the last shot; the voice through a
     light compressor over each shot's own LTX scene sound and a faint room tone (no
     pause is digital silence), then two-pass loudness to -14 LUFS / -1 dBTP (feed level)
  -> media/<stamp>-<title>-ad.mp4, -ad-hook2.mp4 ... (same shots, different first line)
     + posters + .json (script, scenes, camera, voice, music, source, every QA verdict)
```

The creative side, covering hooks, formats, voice-of-customer mirroring and
honesty rules, lives with the agent that uses it:
`playbook/ads.md` in that agent's workspace.

### Editing a 15-second spot

Run `python scripts/spot.py plan.json NEW_DIR` with FFmpeg and ffprobe installed together.
The editor accepts inspected 24 fps takes and an existing narration. Copy the spoken lines
and their time spans in seconds from the local speech pass. Keep the plan next to the media.

To save a finished draft in the phone gallery, append `--gallery WORKSPACE --label "Rose bear / Quiz"`.
Use the main workspace directory, one level above `media`. Only the MP4, poster and a small
title and disclosure record go there. Plans, voice samples, file paths and review intermediates
stay in the render folder. Freeze warnings block this copy. Identical video bytes keep the
original entry. The destination needs hard link support within its media directory.

Open Media and select All or main. Two recent Studio previews appear above Gallery. Show more
opens the Studio posting controls. The grid checks for new exports every 30 seconds while
Media is open. A gallery draft still needs a visual review and platform AI disclosure.

```json
{
  "title": "Rose bear",
  "voice": "voice.wav",
  "music": "music.flac",
  "delay": 4,
  "lines": ["Flowers or a teddy bear?", "Look at those little ears.", "See the black bow?", "Leave a note next to it.", "Save this idea for your anniversary."],
  "spans": [[0, 1.5], [2, 4], [4.7, 6.2], [7, 9], [10, 13]],
  "shots": [
    {"file": "presenter.mp4", "frames": 44, "y": 1340},
    {"file": "ears.mp4", "limit": 76},
    {"file": "bow.mp4", "start": 6, "limit": 62, "on_line": 3},
    {"file": "table.mp4"},
    {"file": "side.mp4"},
    {"file": "wide.mp4"}
  ]
}
```

Set `delay` to the number of silent opening frames kept before speech. It moves the narration
and captions together. Each shot's `start` is zero-based. Use `frames` to lock a cut and
`limit` to exclude a bad tail. The editor shares remaining time among unlocked shots up to
their limits. Set `y` to the caption centre in a 1920-pixel frame. Clip audio is discarded.
Omit `music` for voice only.
The optional top-level `style` selects captions. Use `classic` (default), `minimal`
(small white type), `editorial` (warm serif), `note` (italic), or `bold` (yellow
capitals with two-word groups after the hook). Check the rendered opening for
line wraps and font substitutions on the target machine.

Use `on_line` to match a product detail to the start of a spoken line. Count lines from one.
In this example the bow appears with line three at frame 117, including the four-frame delay.
The presenter keeps 44 frames and the ears get 73. Cues must follow each other in order.
If a section runs out of footage, the editor reports which shots need more frames. Choose a
longer take or move the cue. Plans without cues still distribute time across the full edit.

Spot and recut exports keep the AI disclosure in MP4 metadata without burning a watermark
into the picture. Enable the platform AI-generated label before publishing. The spot editor
checks metadata and audio and video duration on export.

Check `review.mp4`, `sheet.jpg` and `review.json`. The editor decodes all 360 output frames
and reports possible freezes of 0.75 seconds or longer in each cut and in the mix. Watch for
changing details, impossible movement and audio drift before using a cut. The contact sheet
samples three frames per second and can miss a blink or a bad transition.

### Preparing a 12 fps cutaway

For a single uncut, constant-rate 12 fps shot, use a separate Python environment with
`pip install opencv-python-headless==4.13.0.92 numpy`. OpenCV's dense inverse search
(DIS) runs on CPU without model weights. OpenCV uses Apache-2.0 and the Python packaging
uses MIT. Keep the bundled third-party notices and check FFmpeg terms if redistributing.

```sh
python scripts/interpolate.py shot.mp4 repeat.avi
python scripts/interpolate.py shot.mp4 smooth.avi --interpolate
```

Both commands write silent 24 fps FFV1 files. Use a new filename on a drive with
hard link support and space for lossless video. The control repeats each frame.
The second command estimates motion in both directions and blends the two warped views.
Both repeat the last frame once to preserve duration. Inspect moving edges and small
features before using the chosen AVI as a shot in the spot plan. Use native 24 fps
footage when available. Never interpolate across cuts or through captions.

### Bendable props

Ask the agent to call `generate_3d(image="prop.png", rig="spine")` for a single
upright soft prop. The default `none` keeps the normal static exports. The
optional CPU step adds a separate `-spine.glb` beside the largest GLB, with
three joints and blended weights. No extra models or Blender installation.

In Godot or Blender rotate Middle slightly and check the silhouette, texture
and base contact. The joints run vertically through the bounding box. All
parts at the same height bend together, including any stray background
geometry. Use a clean single-object photo. This rig has no limb detection
or animation clips. Keep rigid products static and move the camera.

### Review limb placement

For a character with a known skeleton, export a trusted, self-contained
GLB in its upright bind pose. Use Y up and X positive toward the character's
left. Mark the joints independently in the same world coordinates. With
NumPy and trimesh installed, run either comparison offline on the CPU.

```sh
python scripts/limb_review.py body.glb marks.json
python scripts/limb_review.py body.glb marks.json --candidate joints.json
```

Both JSON inputs map `arm_L`, `arm_R`, `leg_L` and `leg_R` to three XYZ
points each. Use shoulder, elbow, wrist for arms and hip, knee, ankle for
legs. For example, one entry could be
`"arm_L": [[0.15, 1.4, 0], [0.45, 1.2, 0], [0.7, 1, 0.1]]`.
Mark all four chains. Omit undetected chains in the candidate file.

The default estimates joints from mesh sections and body proportions.
Use a single figure in an A or T pose with clear gaps between limbs.
Bent arms, clothing and props can distort the sections or hide a limb.
The tool prints predictions and 3D errors as fractions of mesh height.
Missing chains count as three misses against the 5% review threshold
and are excluded from the mean. Inspect each side and depth by eye.
This check leaves the mesh and skin weights untouched.

### Check product colour

Compare a tightly framed RGB photo with the two coloured GLBs from
`generate_3d`. Skip the coarse shape preview. Use trusted local exports
and an environment with NumPy, Pillow and trimesh.

```sh
python scripts/mesh_color.py photo.png painted.glb textured.glb
```

The tool reverses ComfyUI PaintMesh's linear encoding and reads the
embedded base colour PNG at mesh vertices before lighting. It reports
median RGB, median HSV saturation and the fraction of samples whose
strongest and weakest channels differ by more than 50 on a 0–255 scale.
Photo counts include background pixels. Mesh counts depend on vertex
density and UV seams. Compare broad colour changes and inspect the
actual surfaces by eye.

If both exports look grey, check the masked input in ComfyUI first.
If that still has strong colour, inspect texture generation before
adjusting the viewer. If only the textured GLB loses colour, check
the bake and base colour map. If both exports measure correctly,
review the material, lighting and viewer settings.

### Review a photo on the visible mesh

Use a front photo and a matching grayscale mask (white product, black
background). In the turntable environment below, run this from the repo
root with a trusted, self-contained textured GLB. FFmpeg is optional here.

```sh
python scripts/project_color.py textured.glb front.png mask.png NEW_DIR --elevation 0
```

The camera looks from positive Z. Set elevation in degrees above that
view. The script fits the mask's bounding box to the front silhouette,
scaling width and height independently. Check the alignment of small
features in `reference.png` and `base-000.png` before interpreting colour.
The fit can stretch details if the camera or shape differs from the photo.

The script takes the shared GPU lock and saves six views without scene
lighting. Compare each `base` PNG with its `projected` counterpart. In
the coverage maps, white means a photo sample passed the mask and depth
checks, grey means the original texture remains and black is background.
The boundary measurement compares mean absolute RGB channel differences
on the same neighbouring pixel pairs before and after projection (0–255).
Inspect both sides at 30 and 60 degrees for abrupt changes in colour,
stretched print and shadows carried over from the photo.

The front view reuses the source pixels. A close match there only checks
the projection. Thin surfaces and holes can expose the wrong side.
Treat all unseen surfaces as unverified. This review leaves the GLB and
generation settings unchanged.

### Product turntables

Use a trusted, self-contained textured GLB from `generate_3d` (usually the
largest output). In a separate environment with trimesh, pyrender, NumPy,
Pillow, an OpenGL context and FFmpeg, run the following from the repo root.

```sh
python scripts/turntable.py product.glb NEW_DIR --ffmpeg ffmpeg
```

This takes the shared GPU lock. It writes four square PNGs at 90-degree
intervals, 120 numbered JPEGs for a draggable preview, and a five-second
silent loop in `orbit.mp4`. Zero degrees is the model's positive Z view.
Inspect both sides, the back and any lettering against real product photos.
Single-view reconstruction invents hidden surfaces. Keep unverified renders
as concept previews and label AI-generated material when sharing it.

### How this compares with Higgsfield

Higgsfield is a harness, not a model. It routes to closed models (Kling,
Veo, Seedance and others), puts its own camera presets, presenter library and
ad templates on top, and turns a product link into a 15 s UGC ad.

| Higgsfield piece | Here |
|---|---|
| Product link -> ad (Marketing Studio) | the income agent: browse the listing, mine reviews, write script/scenes/hooks, `make_ad` |
| Camera presets (DoP) | named camera moves per shot, written for Wan 2.2 14B |
| Product kept consistent | Qwen-Edit 2511 re-shoots from the real photo (up to 3 reference angles) |
| UGC presenters / talking heads | `talk:` shots: a presenter still + LTX-2.5 speaking the voice, checked by SyncNet |
| Cloud video models | LTX-2.5 and Wan 2.2 14B locally (open weights). Raw motion is still below Kling/Veo |
| Upscale / enhance | RelayVSR x2 at 0.6 detail (SeedVR2 made fur oily and crunchy) |
| Voices | Qwen3-TTS VoiceDesign (any voice, described in words) |
| Templates / A-B | playbook formats + `hooks` variants (same body, new first 3 s) |

The gap that is left is raw motion quality on complex actions, such as hands
and fast motion. That is the closed models' lead. If an ad needs it, the
`talk:`/scene stills are a good input for a paid Kling or Veo shot, and the rest
of the pipeline stays the same.

| Piece | File(s) in ComfyUI/models | License |
|---|---|---|
| Qwen-Image-Edit 2511, Lightning 4-step fp8 | `diffusion_models/qwen_image_edit_2511_fp8_lightning_4step.safetensors`, `text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors`, `vae/qwen_image_vae.safetensors` | Apache-2.0 |
| LTX-2.5 22B distilled int8 (+ Gemma 4 12B encoder, video/audio VAEs, 2x latent upscaler) | `diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors`, `text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors`, `vae/ltx-2.5-{video,audio}-vae-bf16.safetensors`, `latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors` | **LTX-2 Community**: free below $10M annual revenue |
| Wan 2.2 I2V 14B fp8 (high + low noise) + lightx2v 4-step LoRAs | `diffusion_models/wan2.2_i2v_{high,low}_noise_14B_fp8_scaled.safetensors`, `loras/wan22_i2v_{high,low}_lightx2v_4step_r64.safetensors`, `vae/wan_2.1_vae.safetensors`, `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors` | Apache-2.0 |
| SeedVR2 3B int8 | `diffusion_models/seedvr2_3b_int8_convrot.safetensors`, `vae/seedvr2_ema_vae_fp16.safetensors` | Apache-2.0 |
| RIFE v4.26 | `frame_interpolation/rife_v4.26.safetensors` | MIT |
| InfiniteTalk (Wan 2.1 I2V 14B 480p fp8) | `diffusion_models/Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors`, `model_patches/wan2.1_infiniteTalk_multi_fp16.safetensors`, `audio_encoders/wav2vec2-chinese-base_fp16.safetensors`, `loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` | Apache-2.0 |
| ACE-Step 1.5 turbo | `checkpoints/ace_step_1.5_turbo_aio.safetensors` | MIT |
| Ideogram 4.6 Dev int8 (+ its Qwen3-VL 8B encoder and magic-prompt LoRA) | `diffusion_models/ideogram_4.6_int8_convrot.safetensors`, `text_encoders/qwen3vl_8b_int8_convrot.safetensors`, `vae/flux2-vae.safetensors`, `loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors` | Check the [model agreement](https://ideogram.ai/models/4.6-dev) for revenue, hosting and output restrictions before enabling this model. Off by default. Get the weights from Ideogram's official repo (accept its license there). Needs ComfyUI >= 0.48 |
| Z-Image Turbo bf16 + its light Fun ControlNet (films: stills that keep to the 3D plan) | `diffusion_models/z_image_turbo_bf16.safetensors`, `model_patches/Z-Image-Turbo-Fun-Controlnet-Union-2.1-lite-2602-8steps.safetensors` | Apache-2.0 |
| Licon MSR V2 for LTX-2.5 (films: cast and place stay the same while the camera moves) + the [ComfyUI-LTX2.5-MSR](https://github.com/liconstudio/ComfyUI-LTX2.5-MSR) nodes in `custom_nodes` | `loras/LTX-2.5-Licon-MSR-V2.safetensors` | Apache-2.0 |
| LTX-2.3 Union Control, works with LTX-2.5 (films: camera, places and sizes come from the 3D plan) + the [ComfyUI-LTXVideo](https://github.com/Lightricks/ComfyUI-LTXVideo) nodes in `custom_nodes` | `loras/ltx-2.3-22b-ic-lora-union-control-ref0.5.safetensors` | [LTX-2 Community](https://huggingface.co/Lightricks/LTX-2.3-22b-IC-LoRA-Union-Control): free under $10M revenue a year |
| FLUX 3 Klein (films: the same face and clothes in every still) | `diffusion_models/flux3-image-klein-bf16.safetensors`, `text_encoders/qwen3vl_4b_bf16.safetensors`, `vae/flux2-vae.safetensors` | Own licence with a revenue limit, and its pictures must not train other models: read it at [black-forest-labs](https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy) before enabling. Off by default: `"flux3": true` in `<home>/media.json` or `VAULTONE_FLUX3=on` |
| Qwen3-TTS 1.7B VoiceDesign | `C:/ai/qwen-tts/models/` (own venv: `C:/ai/qwen-tts/venv`, Python 3.11) | Apache-2.0 |
| Ming-3.0-tts 0.5B (optional voice) | `C:/models/owned/hf/inclusionAI__Ming-3.0-tts-0.5B`, code `C:/ai/ming-tts` (own `.venv`, Python 3.11, torch 2.7.1 cu128) | MIT |
| Whisper small.en (faster-whisper, line timing for Ming) | `C:/models/owned/hf/whisper` | MIT |
| Parakeet TDT 0.6B v3, int8 ONNX (talking to the app) | `C:/ai/parakeet` | CC-BY-4.0, by NVIDIA |
| Kokoro-82M (fallback voice) | `C:/ai/kokoro` | Apache-2.0 |
| SyncNet v2 + S3FD face detector (lip-sync check) | `C:/ai/syncnet` (own CPU venv; docs/SETUP-MEDIA.md) | MIT |
| ffmpeg (BtbN, with libass) | `C:/ai/ffmpeg/*/bin` | GPL |

**Ideogram 4.6 vs. Qwen-Edit (A/B on the raincoat, 2026-12-11):**

| | Ideogram 4.6 | Qwen-Edit |
|---|---|---|
| Strength | Product accuracy; precise local edits | Moving the product into a new scene and following the prompt |
| Weakness | Anchored to the original photo (without its magic prompt it rebuilt the forest); with the magic prompt it dropped scene details and turned a callout circle into a dog boot | Invents details when the product is held up flat |

At first Ideogram only cleaned the photo and Qwen-Edit shot the scenes. Side by side,
Ideogram looked clearly more lifelike for people and dogs, and the QA pass (below) now catches
the details it invents. So since 2026-12-11 Ideogram shoots the scenes too, and
Qwen-Edit is the fallback.

Measured on the RTX 5070 Ti:

| Step | Time |
|---|---|
| Scene still | 12-20 s |
| 3 s Wan 14B shot | ~75 s (~145 s with SeedVR2) |
| Voice, whole script | ~40 s |
| 12 s of music | ~12 s |

Every piece is optional except Wan and ffmpeg. Without it, `make_ad` falls back:

| Missing | Fallback |
|---|---|
| Qwen-Edit / Wan 14B | Wan 5B on the photo |
| SeedVR2 | lanczos scaling |
| Qwen3-TTS | Kokoro |
| ACE-Step | no music |
| LTX-2.5 | Wan 14B for every shot, InfiniteTalk for talking ones |
| InfiniteTalk (and no LTX) | a normal shot |
| SyncNet | talking shots made once, unscored |

### Why QA (2026-12-11)

An ad showed small dog legs on top of the coat in the close-up. The still was already
wrong; motion only animated it. Closed tools hide this by letting a person pick the good
take out of several. Here the vision model does that pick. Calibrated on that still:
Qwen4-35B-A3B (sees images) found the extra leg and passed the good stills, at about
7 s per image plus about 40 s to load once per batch. An 8B Qwen3-VL missed it and looped.
The model gets a structured checklist ("list each leg and where it joins the body") rather
than "anything wrong?", which it answers too generously.

### Shots: the format (after Higgsfield's prompt rules, 2026-12-11)

`<camera>: <first frame> | moves: <one action, 3-5 beats> | show: <the selling point>`.
The first frame (+ show) draws the still, `moves` drives the motion with "Real-time
speed" appended, and `show` is checked by QA on both still and clip. The look is a
customer's phone photo: one light source, deep focus, matte textures, no gloss,
no golden hour, no bystanders. "Slowly", "slow drift" and "shallow depth of field"
were removed from the camera moves: they produced slow motion. A/B (same still and
seed, mean frame change): old LoRAs 9.4, slow-mo fix 17.6, three-sampler 19.4.

### LTX-2.5 as the second engine (2026-12-11)

LTX-2.5 22B distilled int8 (Lightricks, free under $10M a year; files from the official
`Lightricks/LTX-2.5` repo) runs
the ComfyUI template in `workflows.ltx`: 704x1280, 24 fps, ~50 s per 5 s clip.
On the same stills it held a dog trotting toward the camera together where Wan
melted, but swapped the dog's look in a body shake and swung the camera off the
subject at night. So Wan takes the first shot and a take the check rejects is
re-rolled on LTX (then Wan again).

Every later shot also gets the first shot's still as an Ideogram reference so it
is the same animal or person, and framing ("Extreme close-up photo...") is said
first. "Phone" is never in a motion prompt: Wan drew a hand holding one.

### Checked and not used

| Model | Why not |
|---|---|
| MiniMax H3 / FastH3 / Pika H3 Flex (top trending open video model, Dec 2026) | Its license excludes the United States, the EU, the UK and South Korea outright |
| Qwen-Image 2.1 | "qwen-research" license: research use only |
| Krea 2 | License is gated (could not read it); not tried |
| SeedVR2 3B as the default upscaler | Over-sharpens: hard, greasy-looking fur, the "too shiny" AI look. Kept as fallback |

| "Three-sampler" (2 plain CFG 3.5 steps first) | As much motion as the fix LoRAs but twice the time and warps bodies. `motion(free_steps=2)` keeps it as an option |

## Research notes: what is best right now

* **Video.** Lightricks **LTX-2.5** (22B, July 2026, 14.8k likes, the most-liked
  open video model) makes video with synchronized audio. It ships a distilled
  nvfp4 transformer and an int8 Gemma-4-12B encoder that are meant for
  16 GB cards. Downsides: the repo is gated (you need a free Hugging Face login
  and must accept the license), it is free only under $10M in revenue, and the
  download is about 35 GB. **This is the next upgrade.** After you accept the
  license on huggingface.co/Lightricks/LTX-2.5, I can add it as
  `generate_video(quality="high")`.
* **Wan 2.2 14B** (Apache) is now installed as fp8 with the 4-step lightx2v
  LoRAs. It runs on 16 GB with ComfyUI's own offloading, at about 2 minutes a
  shot. HunyuanVideo 1.5 has the lowest VRAM floor but is older.
* **Images.** Z-Image Turbo is the most-downloaded local model of the year
  (13M downloads). FLUX.2 klein 4B (Apache) is the alternative. Qwen-Image is
  strong for text in images, but its newest version has a non-commercial license.
* **LoRAs** (small style or character add-ons from Civitai or Hugging Face) are
  the next lever for quality and look. Drop them in `ComfyUI/models/loras/`;
  adding a `lora` argument to the tools is a small change.

Sources: Hugging Face model pages and download counts (checked 2026-12-09);
[vdf.ai local video guide](https://vdf.ai/blog/best-local-video-generation-models/);
[localaimaster: Wan 2.2 vs LTX-2 vs Hunyuan](https://localaimaster.com/blog/local-ai-video-generation);
[vdf.ai local image guide](https://vdf.ai/blog/best-local-image-generation-models/);
[awesome-uncensored-ai-image-models](https://github.com/Anil-matcha/awesome-uncensored-ai-image-models);
[Higgsfield "open source": the truth](https://www.blog.brightcoding.dev/2026/11/25/higgsfield-ai-open-source-the-truth-best-free-alternatives).
