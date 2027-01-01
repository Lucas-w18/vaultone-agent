# Setting up images, video and ads

The agent harness works without any of this. Follow these steps if you want
`generate_image`, `generate_video` and the ad studio (`make_ad`, the Studio
form in the phone app).

**The easy way:** `vaultone media setup`. It looks at your graphics card, memory and disk, shows the best piece for each kind of thing
(pictures, video, films, music), and gets them and ComfyUI on one yes; a download that breaks off goes on where it was. The rest of
this page is for doing it by hand, and for the ad studio's voices.

**What you need for everything:** Windows 10/11, an NVIDIA GPU with 16 GB of VRAM (tested on
an RTX 5070 Ti), 64 GB of RAM, and about 200 GB of disk for every model
(30 GB is enough for images plus simple video; a good ad setup is about 120 GB). Linux should work for
images and video but the ad voice setup below is Windows-only so far.

Check where you are at any point with:

```
python -m harness media
```

It lists every piece, says what is missing, and where to get it.

## 1. ComfyUI

ComfyUI runs the image and video models. Download the Windows portable build
for NVIDIA (`ComfyUI_windows_portable_nvidia.7z`, version 0.48 or newer) from
<https://github.com/Comfy-Org/ComfyUI/releases> and extract it to
`C:\ai\ComfyUI_windows_portable`.

Put it somewhere else? The harness also looks in your home folder, Desktop and
Downloads, the root of C:, D: and E:, and the folder in `VAULTONE_COMFY_DIR`.
Anywhere else, create `~/.vaultone/media.json`:

```json
{"comfy_dir": "D:/tools/ComfyUI_windows_portable"}
```

You don't need to start ComfyUI yourself: the harness starts it when a tool
needs it and stops it after 10 idle minutes.

## 2. Models

Each piece is a set of files from its official repo. Download them with:

```
python -m harness media get images wan5b            # images + simple video (~29 GB)
python -m harness media get wan14 qwen_edit music   # real-looking ads (~77 GB)
python -m harness media get upscale                 # sharper ads (~5 GB)
```

Downloads resume if interrupted; run the same command again.

| Piece | What it does | License |
|---|---|---|
| `images` | image generation, realism pass | Apache-2.0 |
| `chroma` | image generation, unfiltered style | Apache-2.0 |
| `wan5b` | video generation | Apache-2.0 |
| `wan14` + `qwen_edit` | the real-looking ad mode | Apache-2.0 |
| `ltx` | the best video engine, and lip-sync for people talking to camera | free under $10M a year revenue |
| `ideogram` | cleans supplier photos, most lifelike scene stills | free under $1M a year revenue |
| `music` | ACE-Step music bed | MIT |
| `upscale` | RelayVSR / SeedVR2 upscaling | Apache-2.0 |
| `talk` | lip-sync fallback when `ltx` is missing | Apache-2.0 |

**LTX and Ideogram are gated.** Their makers ask you to accept the license
first. Make a free Hugging Face account, open
<https://huggingface.co/Lightricks/LTX-2.5> and
<https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy>, accept, create a
read token at <https://huggingface.co/settings/tokens>, and then:

```
set HF_TOKEN=hf_...                        # PowerShell: $env:HF_TOKEN="hf_..."
python -m harness media get ltx ideogram    # ~60 GB
```

Both are optional: without them the ads use Wan and Qwen-Edit.

## 3. ffmpeg

The ads are cut and captioned with ffmpeg. Download a Windows build with
libass (`ffmpeg-master-latest-win64-gpl.zip` from
<https://github.com/BtbN/FFmpeg-Builds/releases>) and extract it to
`C:\ai\ffmpeg\`. Any `ffmpeg` on your PATH works too.

## 4. The voice

**Qwen3-TTS** (best; designs a voice from a description like "a woman around
30, casual and direct"). It runs in its own Python so its packages never clash
with the harness:

```
py -3.11 -m venv C:\ai\qwen-tts\venv
C:\ai\qwen-tts\venv\Scripts\pip install torch --index-url https://download.pytorch.org/whl/cu128
C:\ai\qwen-tts\venv\Scripts\pip install qwen-tts soundfile
C:\ai\qwen-tts\venv\Scripts\pip install huggingface_hub
C:\ai\qwen-tts\venv\Scripts\hf download Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign --local-dir C:\ai\qwen-tts\models\Qwen3-TTS-12Hz-1.7B-VoiceDesign
```

**Kokoro** (smaller, fixed voices) is the fallback:

```
pip install -e ".[ads]"
```

then put `kokoro-v1.0.onnx` and `voices-v1.0.bin` from
<https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0>
in `C:\ai\kokoro\`.

Different folders? Add `"ffmpeg"`, `"qwen_tts_dir"` or `"kokoro_dir"` to
`~/.vaultone/media.json`.

## 5. A vision model for the quality checks

The ad pipeline has a local vision model look at every still and clip and
redo the bad ones. It uses the local model you chose in `vaultone setup`. To
use another one that can see images, set `VAULTONE_QA_MODEL` to its name in
`~/.vaultone/models.yaml` or in Ollama.
Without one, every take passes unchecked.

## 6. Lip-sync check (optional, recommended for talking shots)

SyncNet (Oxford VGG, MIT) measures whether a talking face's lips follow the
voice, the same score lip-sync research reports. With it, every talking clip
of every hook is scored; one that is out of sync is made again (up to 3
takes), and one a few frames early or late is shifted onto the voice. It runs
on the CPU and needs about 1 GB (PyTorch CPU plus 145 MB of weights).

Windows (Linux: use `~/syncnet`, `.venv/bin/python`):

```
git clone https://github.com/joonson/syncnet_python C:\ai\syncnet\src
cd C:\ai\syncnet
python -m venv .venv
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install numpy scipy opencv-python-headless python_speech_features
curl -L -o src\data\syncnet_v2.model https://www.robots.ox.ac.uk/~vgg/software/lipsync/data/syncnet_v2.model
curl -L -o src\detectors\s3fd\weights\sfd_face.pth https://www.robots.ox.ac.uk/~vgg/software/lipsync/data/sfd_face.pth
```

Somewhere else? Add `"syncnet_dir"` to `~/.vaultone/media.json`. Each ad's
`.json` lists the score of every take under `qa` (`"of": "sync"`): `conf`
is 6-9 for real footage, and `offset` is in frames at 25 fps.

## 7. Try it

```
python -m harness media          # everything you want should say ok
python -m harness serve          # open the app on your phone, then "Make an ad"
```

Add a product photo, type an idea in a sentence, pick a video type and press
**Write it for me**. Change anything you like, then **Make video**. An ad takes
about 15-40 minutes on a 16 GB card.
