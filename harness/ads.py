"""Vertical video ads made on this PC, nothing leaves it:

    supplier photo(s) -> clean, realistic scenes of the product in use
                         (Qwen-Image-Edit 2511: text, badges and collage removed)
                      -> a moving shot of each, with a named camera move
                         (Wan 2.2 14B image-to-video, SeedVR2 to real 1080x1920, RIFE to 32 fps)
                      -> a voiceover in a voice described in words (Qwen3-TTS VoiceDesign;
                         Kokoro when that is not installed)
                      -> a music bed that ducks under the voice (ACE-Step 1.5)
                      -> hard cuts, short spoken-word captions, the title and price over
                         the last shot (ffmpeg)
                      -> media/<stamp>-<title>-ad.mp4 (+ -hook2, -hook3... variants), 1080x1920

The format follows what works in short-form ads: the hook is the first shot and
first line, a new shot every 2-3 seconds, it looks filmed rather than designed,
little text on screen. Hook variants share every shot and change only the
first line, which is how ads are tested: same body, different first 3 seconds.

Every piece is optional except Wan and ffmpeg: without Qwen-Edit/Wan 14B it
animates the photo with Wan 5B; without SeedVR2 it scales with lanczos;
without Qwen3-TTS it uses Kokoro; without ACE-Step there is no music.
"""
from __future__ import annotations

import glob
import importlib.util
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import time

import httpx

from .paths import AI_DIR

# Where the media tools and models live. Each path can also be set in <home>/media.json (keys below in setup()).
MODELS_DIR = os.environ.get("VAULTONE_MODELS_DIR") or ("C:/models/owned" if os.name == "nt"
                                                       else os.path.join(AI_DIR, "models"))
FFMPEG_GLOB = f"{AI_DIR}/ffmpeg/*/bin/ffmpeg*"
KOKORO_DIR = f"{AI_DIR}/kokoro"
KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
KOKORO_VOICES = ("af_heart", "af_bella", "af_nicole", "am_adam", "am_michael", "am_onyx")
QWEN_TTS_DIR = f"{AI_DIR}/qwen-tts"              # venv/ + models/Qwen3-TTS-12Hz-1.7B-VoiceDesign
PHONON_VOICES = {"Zoey", "Juniper", "Everly", "Harper", "Hadley", "Delia", "Easton", "Micah", "Trevor", "Russell",
                 "Preston", "Miles"}
MING_TTS_DIR = f"{AI_DIR}/ming-tts"              # the inclusionAI/Ming-3.0-tts code + .venv (with faster-whisper)
MING_MODEL = f"{MODELS_DIR}/hf/inclusionAI__Ming-3.0-tts-0.5B"
WHISPER_DIR = f"{MODELS_DIR}/hf/whisper"   # small.en, to time each line on the words actually spoken
FONT = "C:/Windows/Fonts/ariblk.ttf" if os.name == "nt" else "/usr/share/fonts/truetype/msttcorefonts/Arial_Black.ttf"         # Arial Black: the bold caption look
W, H, FPS = 1080, 1920, 24                   # LTX's own rate; 24 -> 30 repeats frames and judders
GAP = 0.25                                   # pause between spoken lines (Kokoro)
TAIL = 1.6                                   # seconds the last shot runs on after the voice, under the price
MAX_SHOTS = 6
MAX_SHOT = 5.0                               # Wan makes at most 81 frames at 16 fps
MUSIC_VOLUME = 0.22
AMBIENCE = 0.35                              # the clips' own scene sound, under the voice
# a real mic always hears the room: faint low noise under everything, so no pause is digital silence
ROOM_TONE = "anoisesrc=colour=brown:amplitude=0.02:sample_rate=48000,highpass=f=60,lowpass=f=900,volume=0.3"
VOICE = ("A friendly American woman in her late twenties talking casually to her phone camera: warm, genuine "
         "and a little excited, natural conversational pace, like a real person sharing something she loves.")
MUSIC = ("upbeat modern pop instrumental, light punchy drums, warm synths, bright and positive, "
         "social media ad background, no vocals")
SCENE_RULES = ("Remove every piece of text, logo, label, icon, arrow, callout circle and graphic overlay. "
               "Car plates, signs and screens are blank, turned away or out of frame: never made-up letters. "
               "The product is used only the way it is made to be used, by whoever it is made for (a dog's coat "
               "is worn by the dog, never by a person); if this shot does not mention it, it stays out of the "
               "person's hands and off their body. "
               "Move the product into this scene: never copy the supplier photo's background, framing or pose. "
               "No visual effects: no glow, sparks, goo, drips or smoke unless the product really makes them. "
               "Real physics: every object rests on, hangs from or is held by something; windows, doors and mirrors "
               "sit in their frames; shadows, reflections and contact points match the one light source. "
               "Keep the product exactly as it looks in the photo: same shape, colors, materials and details. ")
# Every still, whatever the look (prompting.LOOKS; "ugc", a customer's phone photo, is the default:
# gloss, bokeh and golden hour are what make a frame read as AI there).
FULL_FRAME = " Full-frame vertical, no borders, no device frame, no text."
# How the first frame is framed, for the moves that need a particular still.
# Said first: Ideogram weighs the start of the prompt most.
FRAMING = {"macro": "Extreme close-up photo: the detail fills the whole frame, nothing else visible. ",
           "pov": "First-person photo through the person's own eyes, only their hands and forearms in frame. ",
           "crash zoom": "A medium-wide photo with the subject in the centre. "}
# A silent shot of someone facing the lens while their voice plays reads as broken lip-sync: they look at the task.
AWAY = " The person looks at what they are doing, not at the camera."
# Every shot gets the character sheet (drawn first) as a reference, so it is the same
# dog or person throughout, shot 1 included.
SAME = (" The same animal or person as in the character sheet reference picture: same face, build, hair, "
        "clothes, colours and markings. Draw one single continuous scene: the sheet's grid, panels, extra views "
        "and grey backdrop never appear in it.")
# A still the check rejected is fixed by editing it (Qwen-Edit 2511 keeps what it is not told to change), so the
# person, pose and set that were right stay and only the flaw goes; a fresh redraw rolls all of them again.
REPAIR = ("Edit picture 1, a finished ad photo. Fix only this: {fix} Picture 2 is the real product: wherever the "
          "product shows, make it match picture 2 exactly (shape, colours, parts, proportions) and held "
          "naturally, with real hands, five fingers each. Keep the person, pose, set, light, framing and "
          "everything else of picture 1 exactly as it is. Real physics, no text.")
# The shot's last frame, edited from its checked first one: the clip is pinned at both ends (LTX keyframes, the
# start/end-frame method of Kling and Higgsfield), so the product cannot turn into another shape mid-shot.
END = ("Edit picture 1, a frame of a video shot. Show the same shot a moment later, after this has happened: {action} "
       "Same camera position, lens, framing, light and set; the same person or animal, face, hair and clothes; only "
       "their pose and what the action changed are different, and the change is small and physically real. Picture 2 "
       "is the real product: wherever it shows, it matches picture 2 exactly (shape, colours, parts, proportions), "
       "held naturally with real hands, five fingers each. Real physics, no text.")
# The sheet itself: one person or animal from every side, so no shot has to guess the back or the profile.
# The product's sheet, for the same reason: one supplier photo shows one side, and a scene that needs the
# back or the base guesses it. Checked against the real photo before any scene sees it.
# Every ad says what it is in its own metadata (TikTok and Meta read it; the AI label is planned for, not hidden)
AI_TAG = ["-metadata", "comment=AI-generated video ad (local open models); people shown are not real customers"]
PRODUCT_SHEETS = True                        # off only in tests that count graphs
# Off: the end frame is a Qwen-Edit pass, and that pass re-frames and paints over a real photo (see REPAIRS).
PIN_ENDS = False
PRODUCT_SHEET = ("A product reference sheet on a plain light-grey background: this exact product shown four times in "
                 "a row, front view, side view, back view and a three-quarter view from above, plus one close-up of "
                 "its most distinctive part. Same size, shape, colours, materials and parts in every view. Soft even "
                 "studio light, no hands, no text or labels.")
SHEET = ("A character reference sheet, a model turnaround on a plain light-grey background: the same single "
         "{who} ({frame}) shown as a full-body front view, a three-quarter view, a side profile and a back view, "
         "plus a head-and-shoulders close-up with a neutral expression and one with a natural smile. Same "
         "clothes, hair and build in every view. Soft even light, no text or labels.")
# The photo of who is in the ad, before it is cut out onto white (CUTOUT): whole, face and clothes clear.
# Ideogram copies the reference's gaze and expression into every shot (a cast photo staring into the lens with an
# open mouth gave a stare in every shot): the person is caught mid-task, looking away, mouth closed.
# eyes open and looking across the room: looking down at empty hands came out eyes-closed in R and shots copied
# it; dressed: N's man came out shirtless and stayed so in every shot
CANDID_SHEET = (" Their whole body is in frame and their face clearly visible and in focus, turned three-quarters away "
                "from the camera, eyes open, looking off to one side at something across the room, mouth closed, relaxed, "
                "dressed in ordinary everyday clothes unless the clothes are described: an ordinary real person as "
                "described, natural skin and hair, no makeup unless described.")
EMPTY_HANDS = (" Their hands are empty and relaxed at their sides; they hold and wear nothing but their clothes. "
               "Head to toe in frame, shoes and all, with space above the head and below the feet.")
SHEET_BLANK = True                     # A/B 12-13: off a blank card the person follows the pose and cannot wear the product


def blank() -> bytes:
    """A plain light-grey card: a reference that gives the image model nothing to copy."""
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (1024, 1024), (200, 200, 200)).save(b, "PNG")
    return b.getvalue()


CANDID_ANIMAL = " The whole animal is in frame, side-on and in focus, its markings clearly visible."
# The product on its own, cut out of the supplier photo: that photo can carry a model, a dog, other items or
# callout lines (G's was an AI composite, a labrador head on a black-and-tan body with orange dashed lines, and
# every scene copied both). Checked against the supplier photo before it is used.
ISOLATE = ("Edit picture 1: the product on a plain white background, as a clean catalogue photo. Keep its exact "
           "shape, colours, parts, proportions and details. Only if it is clothing worn by an animal or a person (a "
           "coat, a collar, a harness) does it stay on them, and they become one ordinary real animal or person, "
           "the same colour and kind all over. A glove or mitt stays on one plain hand and forearm, nothing more "
           "(the hand is its wearer). Anything held or used in the hand "
           "stands alone, with no hands or person. Take away everything else: other items, text, lines, arrows and graphics. Solid white "
           "behind it, never a checkerboard.")
CUTOUT_SCENE = ("The product alone on a plain white background, with no hands or person holding it; only clothing "
                "stays on whoever wears it (a glove or mitt on one hand and forearm, with no other animal or "
                "person), and that is one ordinary real animal or person, one breed and colour all "
                "over, every leg and paw its own.")
GARMENT_ALONE = ("Edit picture 1: only the product itself on a plain white background, holding the shape it has "
                 "when worn, as if on an invisible body: no animal or person, no head, legs, paws or hands. Keep its "
                 "exact shape, colours, parts, trims and straps. Take away everything else: text, lines, arrows and "
                 "graphics. Solid white behind it.")
DRESS = ("Edit picture 1: this exact product worn by one {kind}, standing side-on on a plain white background. "
         "Keep the product's exact shape, colours, parts, trims and straps. One ordinary real {kind}, one breed and "
         "colour all over, every leg and paw its own, nothing else in the picture.")
GARMENT_SCENE = ("The product alone on a plain white background, keeping the shape it has when worn, with no animal "
                 "or person in or around it.")
# Who is in the ad, cut out onto white: a reference with a background was copied whole (pose, framing, set) into
# most shots; one on white gave the same person in a new composition every shot (bench 2026-12-12).
CUTOUT = ("Edit picture 1: show only the {who}, their whole body, on a plain white background, standing naturally. "
          "Keep the face, hair, build, clothes, colours and markings exactly. Remove everything else.")
PRESENTER_ON_FAIL = True                     # ...unless there is a presenter: they say its line on camera
STILL_ON_FAIL = True                         # a clip that fails every take becomes a push in on its still
DROP_FAILED_CUTAWAYS = False                 # pending a full no-presenter comparison
SETTLE_LAST = True                           # ...unless its last take asked only for small movements (it ships)
# A/B 2026-12-13 (gloves, raincoat; 3 rounds): with the presenter saying most lines on camera and cutaways cut to
# 1.4-1.8 s the ads moved; tonight's 4-5 s cutaways were living photos. Takes for just the words seen synced first
# try 4 of 5 (a 5 s take had failed 3 times)
AROLL = True                                 # every line said on camera; cutaways cut to their first BROLL s
# A line that points at the product stays on it: "Look at the reflective piping" said in an empty hallway (A/B 3).
# Only a real pointing phrase: "these" and "it's" matched every gloves line, and that ad lost its A-roll (A/B 4)
POINTS = re.compile(r"\b(look at|see how|see this|watch (?:this|how|it)|check (?:this|it) out|check out|right here)\b", re.I)
BROLL, MIN_BROLL = 1.8, 1.4                  # s of a cutaway kept: BROLL, down to MIN_BROLL in a short one
MIN_TALK = 1.2                               # s of the presenter after a cutaway, or the cutaway runs whole
# The presenter's A-roll takes come off their talking still with the hands emptied: the raincoat A/B's presenter
# clutched a crumpled coat that read as a black dog, and the A-roll put it on screen four times
EMPTY_EDIT = ("Edit picture 1: the same person in the same place, same face, hair, clothes, light and framing, "
              "now with empty hands resting low and relaxed: they hold nothing. Everything else stays exactly as it is.")
# Talking shots are made off their still with the hands emptied: a held product in a talking take morphs and no
# check sees it (J2; A/B 9's flat mitt became a five-fingered glove as she raised it). The product shows in cutaways
EMPTY_TALK = True
CLOSE_PRESENTER = True
QUIET_ON_FAIL = True                         # a talking shot no take syncs becomes a closed-mouth voice-over
ALWAYS_TALK = True                           # a real-world ad with a person always lip-syncs one shot
ISOLATE_PRODUCT = True                       # off in tests that count graphs
# The reference for a candid look is that one photo; naming a "sheet" there drew panels.
SAME_PHOTO = (" The same person or animal as in the reference photo: same face, build, hair, clothes, colours and "
              "markings, in this new moment and pose.")
# With nobody in the ad, draw its close-ups from the first still too, so they keep the same room (without it, a
# gym ad got a different floor in every close-up). Off by default until it wins an A/B; callers may turn it on.
CLOSEUP_ROOM = False
SAME_PLACE = (" The same product in the same place as in the reference photo, seen from much closer: the same surface, "
              "the same things behind it, the same light.")
# Each still is specified like a shot: angle and lens (the light comes from the look).
CAMERA_SPEC = {"push in": "Medium shot, 35mm lens, the subject centred with room to move in",
               "crash zoom": "Medium-wide shot, 28mm lens, the subject in the centre",
               "pull back": "Wide shot, 24mm lens, the whole scene visible",
               "orbit": "Three-quarter angle, 35mm lens, the subject in the round",
               "handheld": "Eye-level, 28mm lens, slightly off-centre like a handheld shot",
               "dolly": "Side-on, 35mm lens, the subject in profile with layered depth behind",
               "tilt up": "Low angle from the ground, 24mm lens, the subject rising above",
               "fpv": "Low wide angle, 16mm lens, the subject ahead in the distance",
               "macro": "Extreme close-up, macro lens, shallow focus on the detail",
               "pov": "First-person, 24mm, the person's hands at the bottom of frame",
               "static": "Eye-level, 35mm lens, locked-off and centred",
               "talk": "Eye-level, 26mm phone lens at arm's length, chest-up framing",
               "freeze": "Three-quarter angle, 35mm lens, the subject caught mid-action",
               "dive": "Top-down from high above, 24mm lens, the subject small in the centre"}
# The realism pass (Z-Image at low strength) is told what it is looking at.
REAL = ("A candid, unedited photo: {}. Natural light, real fur, hair, skin and fabric with fine detail and stray "
        "hairs, true-to-life colours, slight sensor noise, ordinary everyday look, not retouched.")
LTX_SIZE = (1088, 1920)                     # native, no upscaler: 80 s per 4 s shot on a 16 GB card
# Camera moves that keep the framing: their last frame can be drawn from the first one (a push, orbit or dive
# changes the framing, so it is left unpinned).
PINNED = frozenset({"handheld", "static", "macro", "pov"})
STILL_TRIES, CLIP_TRIES = 4, 3              # every take is judged; one still failing after the last is flagged
# Repairing a rejected still with Qwen-Edit (4-step) zooms the frame a little and paints the skin smooth on every
# pass; after 12-12 05:00 most final realistic stills were a repair of a repair, which is what made that night's
# ads look warped, cut off and AI (measured 2026-12-12). Realistic looks redraw fresh instead, and retake clips on
# LTX (a Wan re-roll, 576p upscaled, looks painted and morphs). Styled looks keep both.
REAL_FRESH = True
LUFS = -14                                   # TikTok / Reels / Shorts playback level
# the voice like a phone mic through a light broadcast chain: rumble cut, gentle compression
VOICE_CHAIN = "highpass=f=70,acompressor=threshold=-21dB:ratio=2.5:attack=8:release=150:makeup=2"
TALK_TRIES = 3
LEAD = 0.3                                   # s of stillness before a talking shot's first word (cut off after)                               # takes of a talking shot until SyncNet says the lips follow the voice
# Named camera moves, Higgsfield-style, written the way Wan understands them.
# A scene can start with one ("orbit: the dog ..."); otherwise they go by position.
# No "slowly", "shallow depth of field" or "slow drift": those words make slow motion.
CAMERAS = {
    "push in": "the camera pushes in toward the subject",
    "crash zoom": "a fast sudden zoom in onto the subject, energetic",
    "pull back": "the camera pulls back, revealing the whole scene",
    "orbit": "the camera arcs around the subject",
    "handheld": "handheld camera following the action, natural slight shake",
    "dolly": "the camera tracks sideways alongside the subject, with parallax",
    "tilt up": "the camera tilts up from the ground to reveal the subject",
    "fpv": "fast FPV drone-style glide toward the subject",
    "macro": "extreme close-up, the camera almost still, fine real texture",
    "pov": "first-person point of view, the person's hands in frame",
    "static": "locked-off static camera, only the subject moves",
    "talk": "the person talks to the camera with natural head movement and small hand gestures",
    "freeze": "time freezes mid-action while the camera arcs around the frozen moment",
    "dive": "the camera dives from high above down to the subject",
}
PRESENTER = (" A medium close-up from the chest up, like a vertical selfie video: the person faces the camera and "
             "looks straight into the lens, "
             "mouth slightly open mid-sentence, natural skin texture, a warm relaxed expression with a hint of a "
             "smile, like chatting with a friend (not staring, not frowning). Real, unretouched face: a small natural "
             "asymmetry, flyaway hairs, slightly uneven skin tone, a real lived-in room behind them. If they hold the product it rests "
             "naturally in one hand at chest height, not held out toward the lens.")
PUNCH = 1.12                                 # jump-cut punch-in on a long talking shot: same audio, tighter frame
# Handheld: every shot drifts like a phone in a hand, a slow sway with a little tremor, cropped from a 6% larger
# frame. LTX ignored "handheld" in the prompt: in A/B 11, 10 of 12 shots had a dead-still camera (median flow
# under 0.15 px/frame) and the ad read as a slideshow of photos. Added after rendering, it can't morph anything.
HANDHELD = True
CALM_BEAT = True                             # a cut-short cutaway does its action's first beat, calmly
HAND_ZOOM, HAND_PX = 1.06, (14, 20)          # crop margin, and the sway's reach in px (x, y) at 1080x1920
PUNCH_MIN = 3.0                              # s: shorter talking shots are not worth a punch-in
WHOOSH = 0.30                                # s of synthesised whoosh that ends on each cut
WHOOSH_VOLUME = 0.22
HOT = "&H00D7FF"                             # the caption keyword's colour (gold, as the price)
SMALL = frozenset("this that with your have from they them then there what when will just about into like "
                  "been were here some more very only also than".split())
ORDER = ("push in", "handheld", "macro", "dolly", "orbit", "pov")       # by position; the last shot is static
_kokoro = None


def setup(cfg: dict | None) -> dict | None:
    """ffmpeg + a voice, or None when either is missing (then make_ad is not offered)."""
    if cfg is None:
        return None
    ff = cfg.get("ffmpeg") or next(iter(sorted(glob.glob(FFMPEG_GLOB))), None) or shutil.which("ffmpeg")
    kd = cfg.get("kokoro_dir", KOKORO_DIR)
    kokoro = (all(os.path.isfile(os.path.join(kd, f)) for f in KOKORO_FILES)
              and importlib.util.find_spec("kokoro_onnx") is not None)
    qd = cfg.get("qwen_tts_dir", QWEN_TTS_DIR)
    qpy, qmodel = os.path.join(qd, "venv", "Scripts", "python.exe"), os.path.join(qd, "models",
                                                                                   "Qwen3-TTS-12Hz-1.7B-VoiceDesign")
    qwen = os.path.isfile(qpy) and os.path.isfile(os.path.join(qmodel, "config.json"))
    md, mm = cfg.get("ming_tts_dir", MING_TTS_DIR), cfg.get("ming_tts_model", MING_MODEL)
    mpy = os.path.join(md, ".venv", "Scripts", "python.exe") if os.name == "nt" else os.path.join(md, ".venv", "bin",
                                                                                                    "python")
    ming = os.path.isfile(mpy) and os.path.isfile(os.path.join(mm, "config.json"))
    if not (ff and os.path.isfile(ff) and (kokoro or qwen or ming)):
        return None
    return {"ffmpeg": ff, "kokoro_dir": kd if kokoro else None, "qwen_tts": (qpy, qmodel) if qwen else None,
            "ming_tts": (mpy, mm, md, cfg.get("whisper_dir", WHISPER_DIR)) if ming else None,
            # which described-voice engine reads the script: "qwen" (default) or "ming"
            # phonon: Zoey / Miles, the user's picks on 12-12 (Phonon 31M, Apache-2.0, runs in the Ming venv)
            "voice_engine": cfg.get("voice_engine", "phonon" if ming else "qwen"),
            # {"wav": path, "text": its transcript}: a real voice to clone, recorded with its owner's consent
            "voice_ref": cfg.get("voice_ref")}


# ── pieces ───────────────────────────────────────────────────────────────────
def frame(photo: bytes) -> bytes:
    """Fallback still: the photo on a 1080x1920 canvas, fitted over a blurred,
    darkened copy of itself (no stretching, no black bars). PNG bytes."""
    from PIL import Image, ImageEnhance, ImageFilter
    im = Image.open(io.BytesIO(photo)).convert("RGB")
    bg = im.copy()
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((math.ceil(bg.width * s), math.ceil(bg.height * s)))
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(40))).enhance(0.6)
    s = min(W * 0.92 / im.width, H * 0.6 / im.height)
    fg = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2 - 120))
    out = io.BytesIO()
    bg.save(out, "PNG")
    return out.getvalue()


# Ideogram 4's current licence is non-commercial; versions differ, so it is the owner's switch (off by default).
def ideogram_ok(cfg: dict | None = None) -> bool:
    """On when the owner says their Ideogram licence covers it: VAULTONE_IDEOGRAM=on|noncommercial, or
    "ideogram": true in <home>/media.json."""
    return (os.environ.get("VAULTONE_IDEOGRAM", "").lower() in ("on", "noncommercial", "1", "true")
            or bool((cfg or {}).get("ideogram")))
CUT_SHARE = 0.75  # of the reference's side the product fills: Ideogram copies its size (R's frame-filling
#                   cut-out came back head-sized beside her face and pasted whole over a car)


def white_cut(photo: bytes, mask: bytes, share: float = CUT_SHARE) -> bytes:
    """The photo's foreground (BiRefNet's mask) on solid white, centred small on a square canvas. PNG bytes."""
    from PIL import Image
    im = Image.open(io.BytesIO(photo)).convert("RGB")
    mk = Image.open(io.BytesIO(mask)).convert("L").resize(im.size)
    out = Image.new("RGB", im.size, "white")
    out.paste(im, mask=mk)
    box = mk.point(lambda v: 255 if v > 128 else 0).getbbox()
    if box:
        out = out.crop(box)
        side = round(max(out.size) / share)
        canvas = Image.new("RGB", (side, side), "white")
        canvas.paste(out, ((side - out.width) // 2, (side - out.height) // 2))
        out = canvas.resize((1024, 1024), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


MEN = re.compile(r"\b(man|male|guy|dad|father|husband|boyfriend|he|his|grandpa|brother)\b", re.I)


def speaker(voice: str) -> str:
    """The Phonon voice for a description: Miles for a man, Zoey otherwise (or a catalogue name given outright)."""
    name = voice.strip().split()[0].strip(",.").capitalize() if voice.strip() else ""
    if name in PHONON_VOICES:
        return name
    return "Miles" if MEN.search(voice) and not re.search(r"\b(woman|female|girl|lady|she|her)\b", voice, re.I) \
        else "Zoey"


def speak(tools: dict, lines: list[str], path: str, voice: str = "") -> list[tuple]:
    """The script as one voice track; returns each line's (start, end) seconds.
    `voice`: a Kokoro voice name, or a description of the voice for Qwen3-TTS."""
    ming = (tools.get("ming_tts") if tools.get("voice_engine") in ("ming", "phonon") or not tools.get("qwen_tts")
            else None)                       # Phonon runs in the Ming worker too
    if voice in KOKORO_VOICES or not (tools.get("qwen_tts") or ming):
        if not tools.get("kokoro_dir"):
            raise ValueError("Kokoro voices are not installed here; describe the voice in words instead")
        return speak_kokoro(tools["kokoro_dir"], lines, path, voice if voice in KOKORO_VOICES else "af_heart")
    job = {"lines": lines, "voice": voice or VOICE, "out": path}
    if ming:
        py, model, code, whisper = ming
        job.update(model=model, code=code, whisper=whisper, ref=tools.get("voice_ref"))
        if tools.get("voice_engine") == "phonon" and not job["ref"]:
            job["speaker"] = speaker(voice or VOICE)
    else:
        py, job["model"] = tools["qwen_tts"]
    name = "Ming-3.0-tts" if ming else "Qwen3-TTS"
    with open(path + ".job.json", "w", encoding="utf-8") as f:
        json.dump(job, f)
    worker = os.path.join(os.path.dirname(__file__), "tts_ming.py" if ming else "tts_qwen.py")
    p = subprocess.run([py, "-I", worker, path + ".job.json"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return [tuple(s) for s in json.loads(p.stdout.strip().splitlines()[-1])["spans"]]
    except (ValueError, IndexError, KeyError):
        raise RuntimeError(f"{name} failed: {(p.stderr or p.stdout).strip()[-600:]}") from None


def speak_kokoro(kokoro_dir: str, lines: list[str], path: str, voice: str = "af_heart",
                 speed: float = 1.1) -> list[tuple]:
    global _kokoro
    import numpy as np
    import soundfile as sf
    from kokoro_onnx import Kokoro
    if _kokoro is None:
        _kokoro = Kokoro(*(os.path.join(kokoro_dir, f) for f in KOKORO_FILES))
    parts, spans, t, sr = [], [], 0.0, 24000
    for line in lines:
        s, sr = _kokoro.create(line, voice=voice, speed=speed, lang="en-us")
        spans.append((t, t + len(s) / sr))
        t += len(s) / sr + GAP
        parts += [s, np.zeros(int(sr * GAP), dtype=s.dtype)]
    sf.write(path, np.concatenate(parts), sr)
    return spans


def plan(spans: list[tuple], shots: int) -> list[float]:
    """How long each shot plays: the voice plus the tail in n shots, each within
    what Wan makes (more shots when the voice runs long). Each cut moves to the
    pause between two lines nearest to it, like an editor cutting on a breath, so a
    talking shot starts and ends on whole words."""
    total = spans[-1][1] + TAIL
    n = max(int(shots), math.ceil(total / MAX_SHOT))
    even = total / n
    pauses = [(a[1] + b[0]) / 2 for a, b in zip(spans, spans[1:])]
    cuts, last = [], 0.0
    for j in range(1, n):
        want = even * j
        near = [p for p in pauses if abs(p - want) < 0.35 * even and p - last >= 1.5
                and p - last <= MAX_SHOT and total - p >= 1.5]
        cut = min(near, key=lambda p: abs(p - want)) if near else want
        if cut - last > MAX_SHOT or cut <= last:
            cut = want
        cuts.append(cut)
        last = cut
    edges = [0.0] + cuts + [total]
    return [b - a for a, b in zip(edges, edges[1:])]


def spoken(lines: list[str], spans: list[tuple], a: float, b: float) -> str:
    """The words heard between a and b seconds (each word timed by its share of its line)."""
    out = []
    for line, (s, e) in zip(lines, spans):
        for w, ws, we in chunks(line, s, e, words=1):
            if a <= (ws + we) / 2 < b:
                out.append(w)
    return " ".join(out)


def parts(scene: str) -> tuple[str, str, str]:
    """(first frame, what moves, what must be seen) from a shot written as
    "<the first frame> | moves: <the action, beat by beat> | show: <the selling point>".
    Plain text is all three at once."""
    still, action, show = [], [], []
    for k, bit in enumerate(scene.split("|")):
        m = re.match(r"\s*(moves?|action|motion|show|proof|sound)\s*:\s*(.*)", bit, re.S | re.I)
        key = m.group(1).lower() if m else ("frame" if k == 0 else "moves")
        if key == "sound":
            continue                                  # sound_of() reads it
        (show if key in ("show", "proof") else action if key != "frame" else still).append(
            (m.group(2) if m else bit).strip())
    join = lambda x: " ".join(t.rstrip(". ") + "." for t in x if t)          # noqa: E731
    return join(still), join(action), join(show)


def sound_of(scene: str) -> str:
    """The "sound: ..." part of a shot, if it has one."""
    m = re.search(r"\|\s*sound\s*:\s*([^|]*)", scene, re.I)
    return m.group(1).strip() if m else ""


def camera(scene: str, i: int, n: int) -> tuple[str, str]:
    """(scene text, camera move) from "orbit: the dog ..." or by position."""
    m = re.match(r"\s*\[?([a-z ]+?)\]?\s*:\s*(.+)", scene, re.S | re.I)
    if m and m.group(1).lower() in CAMERAS:
        return m.group(2).strip(), CAMERAS[m.group(1).lower()]
    return scene, CAMERAS["static" if i == n - 1 and n > 1 else ORDER[i % len(ORDER)]]


def _ts(t: float) -> str:
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _esc(text: str) -> str:
    return " ".join(text.replace("\\", "").replace("{", "(").replace("}", ")").split())


def chunks(line: str, a: float, b: float, words: int = 3) -> list[tuple]:
    """A spoken line as 1-3 word captions, each timed by its share of the letters.
    A caption ends at punctuation, so none runs across a sentence ("gone. It")."""
    parts, cur = [], []
    for x in line.split():
        cur.append(x)
        if len(cur) == words or x[-1] in ".,!?;:\u2014":
            if words > 1 and len(cur) == 1 and parts and parts[-1][-1] not in ".,!?;:\u2014":
                parts[-1] += " " + x                    # no lone last word ("routine.")
            else:
                parts.append(" ".join(cur))
            cur = []
    parts = parts + [" ".join(cur)] if cur else parts or [line]
    total = sum(len(p) + 1 for p in parts)
    out, t = [], a
    for p in parts:
        d = (b - a) * (len(p) + 1) / total
        out.append((p, t, t + d))
        t += d
    return out


def hot(text: str) -> str:
    """One keyword of a caption in the accent colour, the way Captions/CapCut styles do it: the longest word
    that is not filler (a price or number wins). Lone words and plain text stay white."""
    words = text.split()
    if len(words) < 2:
        return text
    score = lambda w: 99 if re.search(r"\d", w) else len(re.sub(r"\W", "", w)) * (w.lower().strip(".,!?;:") not in SMALL)  # noqa: E731
    k = max(range(len(words)), key=lambda j: (score(words[j]), -j))
    if score(words[k]) < 4:
        return text
    words[k] = f"{{\\1c{HOT}&}}{words[k]}{{\\1c&HFFFFFF&}}"
    return " ".join(words)


def captions(lines: list[str], spans: list[tuple], title: str, price: str, cta: str, end: float) -> str:
    """ASS subtitles in the short-form style: the hook as one line high on the
    screen, then the voice as quick 1-3 word captions, then a small title,
    price and call to action over the last shot. Sized like native captions
    (not a banner) and kept above the app's own buttons and caption."""
    style = "Arial Black,{size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,{o},2,{al},70,70,{mv},1"
    head = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding",
            "Style: Hook," + style.format(size=62, o=4, al=8, mv=300),
            # bottom margins clear TikTok's buttons and caption (the lowest 25%, 480 px), top margins its header (15%)
            "Style: Cap," + style.format(size=56, o=4, al=2, mv=700),
            "Style: Title," + style.format(size=38, o=3, al=2, mv=615),
            "Style: Price," + style.format(size=60, o=4, al=2, mv=532).replace("&H00FFFFFF", "&H0000D7FF", 1),
            "Style: Cta," + style.format(size=36, o=3, al=2, mv=486), "",
            "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    _, b = spans[0]
    ev = [f"Dialogue: 0,{_ts(0)},{_ts(b + 0.2)},Hook,,0,0,0,,{{\\fad(80,0)}}{_esc(lines[0])}"]
    for line, (a, b) in zip(lines[1:], spans[1:]):
        ev += [f"Dialogue: 0,{_ts(s)},{_ts(e)},Cap,,0,0,0,,{{\\fscx88\\fscy88\\t(0,90,\\fscx100\\fscy100)}}{hot(_esc(p))}" for p, s, e in chunks(line, a, b)]
    start = max(spans[-1][1] - 0.4, end - TAIL - 1.2)
    for st, text in (("Title", title), ("Price", price), ("Cta", cta)):
        if text:
            ev.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},{st},,0,0,0,,{{\\fad(200,0)}}{_esc(text)}")
    return "\n".join(head + ev) + "\n"


def split(sec: float, nth: int) -> tuple[bool, float] | None:
    """How a cutaway of `sec` s shares its line with the presenter: (cutaway first?, its seconds), or None when it
    is too short to share. The cutaway comes first on every other one, so the ad doesn't fall into a pattern."""
    b = min(BROLL, sec - MIN_TALK)
    return (nth % 2 == 0, b) if b >= MIN_BROLL else None


def aroll(clips: list[str], arolls: list[str], lengths: list[float],
          talks: list[bool]) -> tuple[list[str], list[float], list[bool]]:
    """Each cutaway with a presenter take becomes two cuts: its first seconds, and the presenter saying the rest
    of the line (the take was made for just those words, so lips and voice share one clock)."""
    out, lens, tk = [], [], []
    for i, (c, a, sec) in enumerate(zip(clips, arolls, lengths)):
        share = split(sec, sum(not t for t in talks[:i])) if a else None
        if not share:
            out.append(c); lens.append(sec); tk.append(talks[i])
            continue
        first, b = share
        # after the presenter, the cutaway's own first seconds: it starts where its motion starts
        out += [c, a] if first else [a, c]
        lens += [b, sec - b] if first else [sec - b, b]
        tk += [False, True] if first else [True, False]
    return out, lens, tk


def _video_duration(ffmpeg: str, work: str, clip: str) -> float:
    """Only the video stream counts. A longer audio track cannot cover a cut."""
    probe = os.path.join(os.path.dirname(ffmpeg), "ffprobe" + os.path.splitext(ffmpeg)[1])
    try:
        seconds = float(subprocess.check_output(
            [probe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
             "-of", "csv=p=0", clip], cwd=work, timeout=10, stderr=subprocess.DEVNULL))
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0
    return seconds if math.isfinite(seconds) else 0.0


def drop_failed(lengths: list[list[float]], durations: dict[int, float], failed: list[int]
                ) -> tuple[set[int], list[list[float]]]:
    """Share each drop across passing cutaways only if every hook can cover it."""
    edited = [row.copy() for row in lengths]
    dropped = set()
    if not durations:
        return dropped, edited
    for shot in failed:
        nearest = sorted(durations, key=lambda i: abs(i - shot))
        left = next((i for i in nearest if i < shot), None)
        right = next((i for i in nearest if i > shot), None)
        neighbours = [i for i in (left, right) if i is not None]
        trial = [row.copy() for row in edited]
        for row in trial:
            remaining = row[shot]
            # Split evenly first, then spend any spare footage in distance order.
            for group, share in ((neighbours, remaining / len(neighbours)), (nearest, remaining)):
                for i in group:
                    if row[i] < durations[i]:
                        before = row[i]
                        row[i] = min(durations[i], before + min(share, remaining))
                        remaining = max(0.0, remaining - (row[i] - before))
            if remaining > 1e-9:
                break
        else:
            dropped.add(shot)
            edited = trial
    return dropped, edited


def assemble(ffmpeg: str, work: str, clip_files: list[str], lengths: list[float], out: str,
             voice: str = "voice.wav", subs: str = "captions.ass", music: str | None = None,
             mic: str = "", talks: list[bool] | None = None, grade: str = "noise=alls=4:allf=t") -> float:
    """Shots cut hard (each scaled to 1080x1920 and held to its length), a light
    film grain so it reads as camera footage, captions burned in, the voice
    padded to the end, and the music (if any) ducked under the voice and faded
    out. A whoosh (synthesised here, no assets) ends on every cut, and a long talking shot (`talks`)
    punches in 12% halfway through, a jump cut on the same audio: the picture is only cropped, never
    retimed, so lips stay on the voice. Runs in `work` with relative paths, so Windows drive letters never
    reach ffmpeg's filter syntax."""
    end = sum(lengths)
    sound = [_has_audio(ffmpeg, os.path.join(work, c)) for c in clip_files]
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for c in clip_files:
        args += ["-i", c]
    args += ["-i", voice] + (["-i", music] if music else [])
    n = len(clip_files)
    f = [f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps={FPS},setsar=1,"
         f"tpad=stop_mode=clone:stop_duration={MAX_SHOT},trim=duration={lengths[i]:.3f},setpts=PTS-STARTPTS"
         + punch(lengths[i], i < len(talks or []) and talks[i]) + (hand(i) if HANDHELD else "") + f"[v{i}]"
         for i in range(n)]
    f.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,"
             f"{grade + ',' if grade else ''}subtitles={subs}:fontsdir=fonts,format=yuv420p[vout]")
    stereo = "aformat=sample_rates=48000:channel_layouts=stereo"
    # each shot's own sound (silence where it has none: a talking shot, a re-roll without audio), cut with it
    for i in range(n):
        f.append((f"[{i}:a]{stereo},apad=whole_dur={lengths[i]:.3f}," if sound[i] else
                  "anullsrc=r=48000:cl=stereo,") + f"atrim=duration={lengths[i]:.3f},asetpts=PTS-STARTPTS[s{i}]")
    f.append("".join(f"[s{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1,volume={AMBIENCE}[amb]")
    f.append(f"{ROOM_TONE},{stereo},atrim=duration={end:.3f}[room]")
    # `mic`: how the look's voice was "recorded" (prompting.LOOKS), before the light broadcast chain
    f.append(f"[{n}:a]{mic + ',' if mic else ''}{VOICE_CHAIN},{stereo},apad=whole_dur={end:.3f},asplit=2[vo][key]")
    if music:
        f.append(f"[{n + 1}:a]{stereo},volume={MUSIC_VOLUME},"
                 f"apad=whole_dur={end:.3f},atrim=duration={end:.3f},afade=t=out:st={max(end - 0.8, 0):.3f}:d=0.8[bed]")
        f.append("[bed][amb]amix=inputs=2:duration=first:normalize=0[under]")
    else:
        f.append("[amb]anull[under]")
    # music and scene sound dip under the voice, like an editor riding the faders
    f.append("[under][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=300[duck]")
    cuts = [sum(lengths[:i + 1]) for i in range(n - 1)]
    for j, t in enumerate(cuts):                       # pink noise swelling into the cut, then gone
        f.append(f"anoisesrc=d={WHOOSH}:c=pink:a=0.5:r=48000,highpass=f=400,lowpass=f=7000,"
                 f"afade=t=in:d={WHOOSH * 0.8:.2f},afade=t=out:st={WHOOSH * 0.8:.2f}:d={WHOOSH * 0.2:.2f},"
                 f"{stereo},adelay={max(0, round((t - WHOOSH) * 1000))}:all=1,apad=whole_dur={end:.3f},"
                 f"atrim=duration={end:.3f}[w{j}]")
    if cuts:
        f.append("".join(f"[w{j}]" for j in range(len(cuts))) + f"amix=inputs={len(cuts)}:normalize=0,"
                 f"volume={WHOOSH_VOLUME}[sfx]")
    f.append(f"[vo][duck][room]{'[sfx]' if cuts else ''}amix=inputs={3 + bool(cuts)}:duration=first:normalize=0[aout]")
    args += ["-filter_complex", ";".join(f), "-map", "[vout]", "-map", "[aout]", "-t", f"{end:.3f}",
             "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-maxrate", "12M", "-bufsize", "24M",
             "-c:a", "aac", "-b:a", "192k", *AI_TAG,
             "-movflags", "+faststart", out]
    p = subprocess.run(args, cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {p.stderr.strip()[-600:]}")
    loudness(ffmpeg, work, out)
    return end


def punch(length: float, talking: bool) -> str:
    """Filter tail that zooms a talking shot in by PUNCH from its middle on (a jump cut), or nothing."""
    if not talking or length < PUNCH_MIN:
        return ""
    on = f"gte(t\\,{length / 2:.3f})"
    return (f",scale=w='trunc({W}*if({on}\\,{PUNCH}\\,1)/2)*2':h='trunc({H}*if({on}\\,{PUNCH}\\,1)/2)*2':"
            f"eval=frame:flags=bilinear,crop={W}:{H}")


def hand(i: int) -> str:
    """Filter tail that sways shot i like a handheld phone: three slow sines per axis (0.2-2.3 Hz, different
    phases per shot), cropped back to the frame from a HAND_ZOOM larger copy."""
    r = random.Random(i * 7919)

    def axis(px: int) -> str:
        return "+".join(f"{px * a:.1f}*sin(2*PI*({f * r.uniform(0.8, 1.25):.3f}*t+{r.random():.3f}))"
                        for a, f in ((0.6, 0.27), (0.3, 0.71), (0.1, 2.3)))
    return (f",scale={round(W * HAND_ZOOM / 2) * 2}:{round(H * HAND_ZOOM / 2) * 2}:flags=bicubic,"
            f"crop={W}:{H}:x='(iw-ow)/2+{axis(HAND_PX[0])}':y='(ih-oh)/2+{axis(HAND_PX[1])}'")


def _has_audio(ffmpeg: str, path: str) -> bool:
    p = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return "Audio:" in p.stderr


def loudness(ffmpeg: str, work: str, out: str) -> None:
    """Two-pass EBU R128 normalisation to the level short-form apps play at
    (-14 LUFS, peaks under -1 dBTP); the picture is copied untouched."""
    run = dict(cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace",
               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    target = f"I={LUFS}:TP=-1.0:LRA=11"
    p = subprocess.run([ffmpeg, "-hide_banner", "-i", out, "-af", f"loudnorm={target}:print_format=json",
                        "-f", "null", "-"], **run)
    m = json.loads(p.stderr[p.stderr.rindex("{"):p.stderr.rindex("}") + 1])
    tmp = out[:-4] + ".loud.mp4"
    af = (f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
          f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000")
    p = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", out, "-af", af, "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-map_metadata", "0", "-movflags", "+faststart", tmp], **run)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {p.stderr.strip()[-600:]}")
    os.replace(os.path.join(work, tmp) if not os.path.isabs(tmp) else tmp,
               os.path.join(work, out) if not os.path.isabs(out) else out)


def poster(ffmpeg: str, work: str, video: str, out: str, at: float = 1.0) -> None:
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", video,
                    "-frames:v", "1", "-q:v", "3", out], cwd=work, capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def cut(ffmpeg: str, work: str, src: str, start: float, dur: float, out: str, rate: int = 16000) -> None:
    """A slice of the voice track (silence-padded before 0 and past its end) for a talking shot."""
    pre = max(0.0, -start)
    start = max(0.0, start)
    p = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-i", src,
                        "-af", (f"adelay={int(pre * 1000)}:all=1," if pre else "") + f"apad=whole_dur={dur:.3f}", "-t", f"{dur:.3f}", "-ar", str(rate), "-ac", "1", out],
                       cwd=work, capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {p.stderr.strip()[-300:]}")


def push(ffmpeg: str, png: str, seconds: float, out: str, w: int = 1088, h: int = 1920) -> None:
    """A slow 4% push in on a still: the shot when every animated take broke its physics. Nothing in it moves,
    so nothing can float, slide or morph (the user saw P's scraper slide off the glass and the dad vanish)."""
    frames = max(2, round(seconds * FPS))
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i", png, "-vf",
                    f"scale={w * 4}:{h * 4}:force_original_aspect_ratio=increase,crop={w * 4}:{h * 4},"
                    f"zoompan=z='1+0.04*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:"
                    f"s={w}x{h}:fps={FPS},format=yuv420p", "-frames:v", str(frames), "-c:v", "libx264", "-crf", "16",
                    out], check=True, capture_output=True)


def _shot(c, work: str, name: str, graph: dict) -> None:
    files = c.run(graph, timeout=3600)
    if not files:
        raise RuntimeError("a clip finished without an output file")
    with open(os.path.join(work, name), "wb") as f:
        f.write(c.fetch(files[0]))


def realistic(cfg: dict) -> bool:
    """Are the scene (Qwen-Edit) and 14B motion model files installed?"""
    from . import media, workflows
    have = media.available_models(cfg)
    return not workflows.missing(have, workflows.QWEN_EDIT + workflows.WAN14 + (workflows.RIFE,))


# ── the whole ad ─────────────────────────────────────────────────────────────
def make_ad(cfg: dict, tools: dict, workspace: str, photo: bytes, lines: list[str], *, scenes=None, hooks=None,
            more_photos=(), title: str = "", price: str = "", cta: str = "Link in bio", motion: str = "",
            voice: str = "", music: str = "", clips: int | None = None, comfy=None, unload=None,
            source: str = "", look: str = "ugc", clean: bool = True) -> dict:
    """`clean`: take supplier text and badges off the photos first. Turn it off for a plain photo: cleaning one can
    remove real parts of the product (a clear lid on an iced latte vanished from every scene)."""
    from . import lipsync, media, prompting, qa, workflows
    from .hardlines import check
    style = prompting.look(look)
    check(title, motion, *lines, *(scenes or []), *(hooks or []))
    lines = [x.strip() for x in lines if x and x.strip()]
    if not 1 <= len(lines) <= 8:
        raise ValueError("give 1-8 short spoken lines (the first one is the hook)")
    scenes = [s.strip() for s in (scenes or []) if s and s.strip()][:MAX_SHOTS]
    variants = [lines] + [[h.strip()] + lines[1:] for h in (hooks or []) if h and h.strip()][:4]
    real = realistic(cfg)
    have = media.available_models(cfg)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{media._slug(title or lines[0])}"
    work = os.path.join(workspace, "media", "ad-work", name)
    os.makedirs(os.path.join(work, "fonts"), exist_ok=True)
    if os.path.isfile(FONT):
        shutil.copy(FONT, os.path.join(work, "fonts"))

    from .claims import check as check_claims
    from .live import stage
    claims = check_claims([*lines, *(hooks or [])], [title, *scenes])   # in the ad's record, for the reviewer
    stage(work, "Writing the voice-over")
    (unload or media.unload_llms)()                  # the voice model wants the GPU too
    spans = [speak(tools, v, os.path.join(work, f"voice{k + 1}.wav"), voice) for k, v in enumerate(variants)]
    want = len(scenes) or int(clips or 0) or (math.ceil((spans[0][-1][1] + TAIL) / 2.6) if real else 2)
    n = max(len(plan(s, min(max(want, 1), MAX_SHOTS))) for s in spans)
    lengths = [plan(s, n) for s in spans]                # n covers every variant, so each gets n shots
    longest = [max(L[i] for L in lengths) for i in range(n)]
    if not scenes:                                   # no direction given: the product in use
        scenes = ["The product in use in a real everyday setting, the moment it solves the problem."]
    shots = [camera(scenes[i % len(scenes)], i, n) for i in range(n)]
    if ALWAYS_TALK and real and style["real"] and CAMERAS["talk"] not in (m for _, m in shots):
        # the user's pick is LTX lip-sync scored by SyncNet, and it only runs on talk shots: O and N were drafted
        # as all-voiceover, so nobody was lip-synced; the first shot with a person in it says its line
        people = [i for i, (s, _) in enumerate(shots) if prompting.subject(parts(s)[0])[1] in ("she", "he", "they")]
        if people:
            shots[people[0]] = (shots[people[0]][0], CAMERAS["talk"])
    frames_, actions, shows = zip(*(parts(s) for s, _ in shots))
    sounds = [sound_of(s) for s, _ in shots]
    end_max = max(sum(L) for L in lengths)

    has_ltx, used_ltx = not workflows.missing(have, workflows.LTX), False
    can_talk = real and (has_ltx or not workflows.missing(have, workflows.TALK))
    c = comfy or media.Comfy(cfg)
    c.start()
    clips, bed, talked, cleaned = [[""] * n for _ in variants], None, False, False   # clips[variant][shot]
    arolls = [[""] * n for _ in variants]            # the presenter saying a cutaway's line (AROLL)
    gone: set[int] = set()                            # cutaways no take could make: the presenter says their line
    dropped: set[int] = set()                         # failed cutaways removed when there is no presenter
    unresolved: list[dict] = []                   # flaws no take could fix, reported with the ad
    synced = False
    lips = [[] for _ in variants]                    # the kept take's sync score, per hook and talking shot
    ideo = real and ideogram_ok(cfg) and not workflows.missing(have, workflows.IDEOGRAM)    # most lifelike; see ideogram_ok
    refine = style["real"] and not ideo and not workflows.missing(have, workflows.Z_IMAGE)  # Qwen-Edit stills need the texture pass
    can_edit = not workflows.missing(have, workflows.QWEN_EDIT)    # the repair pass
    checks = []                                      # what the QA model said about each take
    try:
        photos = [media.as_png(p) for p in [photo] + list(more_photos)[:2]]
        desc = ""
        if ideo and not clean:
            c.stop()
            desc = qa.describe(photos[0])
            qa.unload()
            c.start()
        elif ideo:                                   # strip supplier text first
            stage(work, "Cleaning text and badges off the product photo")
            raw = list(photos)
            for j, png in enumerate(photos):
                photos[j] = c.fetch(c.run(workflows.ideogram_clean(cfg, c.upload(png, f"{name}-raw{j + 1}.png")))[0])
                open(os.path.join(work, f"clean{j + 1}.png"), "wb").write(photos[j])
            c.stop()                                  # a small product can be erased with the text
            for j in range(len(photos)):
                v = qa.kept(raw[j], photos[j])
                checks.append({"shot": 0, "of": "clean", "try": j + 1, **v})
                if not v["ok"]:
                    photos[j] = raw[j]
            desc = qa.describe(photos[0]) if real else ""    # while the judge is loaded anyway
            qa.unload()
            c.start()
            cleaned = True
        ref = c.upload(photos[0] if real else frame(photo), f"{name}.png")
        extra = [c.upload(p, f"{name}-ref{j + 2}.png") for j, p in enumerate(photos[1:])]
        up = (W, H) if workflows.enhance(have, [], W, H) else None
        upname = "relayvsr" if not workflows.missing(have, workflows.RELAYVSR) else "seedvr2"
        talks = [move == CAMERAS["talk"] and can_talk for _, move in shots]
        # written the way the video models read them (harness/prompting.py); a talking shot's
        # prompt is made per hook below, with the words heard in its slot
        keys = [next((k for k, v in CAMERAS.items() if v == move), "static") for _, move in shots]
        # the product's first sentence, so the video model keeps it rigid while hands and camera move
        held = f" The product, {desc.split('. ')[0].rstrip('.')}, keeps exactly its shape, size and colour the whole time." \
            if desc else ""
        prompts = [prompting.motion(frames_[i], (actions[i] or frames_[i]) + (" " + motion if motion else ""),
                                    shows[i], keys[i], look, sounds[i]) + held
                   for i in range(n)]
        if not real:
            for i, sec in enumerate(longest):
                _shot(c, work, f"clip{i + 1}.mp4", workflows.video(cfg, prompts[i], math.ceil(sec), 704, 1280,
                                                                   image=ref))
                for row in clips:
                    row[i] = f"clip{i + 1}.mp4"
        else:
            anchor = []                               # the character sheet, when a person or animal is in a shot

            look_name, candid = look, look in prompting.CANDID
            # the product named in a few words (the description's first sentence); the photo shows the rest
            noun = " ".join(re.split(r"(?<=[.!?])\s", desc.strip(), maxsplit=1)[0].split()[:30]) if desc else ""

            def draw(i, avoid, fix=None):             # Ideogram, else Qwen-Edit roughened up by Z-Image
                shot = " ".join(x for x in (frames_[i], shows[i]) if x)
                # no sheet: shot 1's first still is the anchor, and a redrawn shot 1 keeps it too
                # a hands-only close-up or POV never gets the sheet: it pulls the whole person into frame
                close = keys[i] in ("macro", "pov")
                same = SAME if anchor and (sheet or i or avoid) and (not close or CLOSEUP_ROOM and not who) else ""
                # FRAMING already says it for the moves that need a particular still
                cam = FRAMING.get(keys[i]) if not talks[i] and keys[i] in FRAMING else CAMERA_SPEC[keys[i]] + ". "
                if candid:                            # a caption of a real photo: rules here made stock photos
                    look = (prompting.candid(look_name, keys[i], frames_[i], shows[i], noun, talks[i])
                            + ((SAME_PLACE if close else SAME_PHOTO) if same else "") + avoid)
                else:
                    look = cam + SCENE_RULES + (f"The product is exactly this: {desc} " if desc else "") + shot + (
                        PRESENTER if talks[i] else AWAY if prompting.subject(frames_[i])[0] != "the subject" else ""
                    ) + same + " " + style["still"] + FULL_FRAME + avoid
                refs = (anchor + extra)[:2] if same else extra
                if fix:                               # the rejected still, edited: only the flaw changes
                    g = workflows.scene(cfg, c.upload(fix, f"{name}-fix-s{i + 1}.png"),
                                        REPAIR.format(fix=avoid.strip()), extra=[ref])
                else:
                    g = (workflows.ideogram_scene(cfg, ref, look, extra=refs, magic=not candid) if ideo else
                         workflows.scene(cfg, ref, look, extra=refs))
                still = c.fetch(c.run(g)[0])
                if refine or fix and style["real"] and not workflows.missing(have, workflows.Z_IMAGE):
                    raw = c.upload(still, f"{name}-raw-s{i + 1}.png")
                    still = c.fetch(c.run(workflows.realism(cfg, raw, REAL.format(shot.rstrip(". "))))[0])
                return still

            def judge(kind, todo, look):              # ComfyUI steps aside while the QA model looks
                stage(work, f"Checking {len(todo)} {kind}{'s' if len(todo) > 1 else ''} for mistakes")
                c.stop()                              # 64 GB can't hold ComfyUI's models and a 56B judge
                verdicts = {i: look(i) for i in todo}
                qa.unload()
                c.start()
                checks.extend({"shot": i + 1, "of": kind, "try": t + 1, **v} for i, v in verdicts.items())
                return [i for i, v in verdicts.items() if not v["ok"]], verdicts

            extra_free = []                           # cut-outs with nothing but the product (and its wearer) in

            def cut_ok(png, scene):
                # anything besides the product, asked on its own first: the gloves' supplier cat passed the cut-out
                # checklist in all 5 A/B gloves ads and became a sticker cat in every scene. Labelled by eye, this
                # agreed on 11 of 13 cut-outs, the same both times asked; the checklist alone on 8
                v = qa.alone(png)
                if v["ok"]:
                    extra_free.append(png)
                return qa.still(png, scene, "", bar=style["qa"], scene_photo=False) if v["ok"] else v

            who = next((f for f in frames_ if prompting.subject(f)[0] != "the subject"), "")
            if candid and can_edit and ISOLATE_PRODUCT:
                png, v, src, own = b"", {"ok": False}, ref, b""
                # a worn product's wearer is the ad's own animal or person (O's came back a red dog, the ad's
                # was a yellow labrador)
                wearer = f" If it is worn, its wearer is one {prompting.subject(who)[0][4:]}." if who else ""
                if workflows.CUTTER in have:          # its own pixels first: never a changed colour or shape
                    stage(work, "Cutting the product out of the supplier photo")
                    png = own = white_cut(photos[0], c.fetch(c.run(workflows.cutout_mask(ref))[0]))
                    c.stop()
                    v = cut_ok(png, CUTOUT_SCENE)
                    qa.unload()
                    c.start()
                    checks.append({"shot": 0, "of": "product cut-out", "try": 0, **v})
                    # what it kept besides the product (a hand, a cat, a two-part dog) is edited out of
                    # the clean cut-out, an easier edit than the busy photo
                    src = ref if v["ok"] else c.upload(png, f"{name}-cut.png")
                for t in range(0 if v["ok"] else 2):  # a second take starts again from the same source:
                    stage(work, "Cleaning up the product cut-out" + (" again" if t else ""))
                    # editing the failed take compounded it (G2's grey coat came back orange, on a man,
                    # over a painted transparency checkerboard)
                    png = c.fetch(c.run(workflows.scene(cfg, src, ISOLATE + wearer + (" " + v["fix"] if v.get("fix")
                                                                                      else ""),
                                                        width=1024, height=1024))[0])
                    c.stop()
                    v = qa.same_item(photos[0], png)  # the real product, and one real body under it
                    if v["ok"]:                       # (G's supplier dog was a labrador head on another dog)
                        v = cut_ok(png, CUTOUT_SCENE)
                    qa.unload()
                    c.start()
                    checks.append({"shot": 0, "of": "product cut-out", "try": t + 1, **v})
                    v["fix"] = v.get("fix") or "Make sure this does not happen: " + v.get("problem", "")
                    if v["ok"]:
                        break
                # A/B 6: the description said "dog raincoat", never "worn", so a mixed dog failed every cut-out and
                # this never ran; every still copied that dog. The failure naming its wearer is enough
                wearer = re.search(r"\b(worn|wears?|wearing)\b", desc, re.I) or \
                    re.search(r"\b(animal|dog|cat|person|look-alike|hands?)\b", v.get("problem", ""), re.I)
                for t in range(2 if not v["ok"] and wearer else 0):   # 1 of 3 bench tries came out clean
                    # a worn product whose wearer can't be made whole (the raincoat's supplier dog was a
                    # labrador front on a black-and-tan back, and every still copied it): the garment alone
                    stage(work, "Showing the product on its own")
                    alone = c.fetch(c.run(workflows.scene(cfg, ref, GARMENT_ALONE, width=1024, height=1024))[0])
                    c.stop()
                    v = qa.same_item(photos[0], alone)
                    if v["ok"]:
                        v = cut_ok(alone, GARMENT_SCENE)
                    qa.unload()
                    c.start()
                    checks.append({"shot": 0, "of": "product cut-out", "try": 3 + t, **v})
                    if v["ok"]:
                        png = alone
                        break
                pet = next((f for f in frames_ if prompting.subject(f)[1] == "it" and prompting.subject(f)[0] != "the subject"), "")
                if v["ok"] and png is not own and wearer and pet:
                    # the coat alone left no dog to copy, and A/B 10 drew a retriever, a labrador and a brown mixed
                    # dog in one ad: it is put back on one ordinary animal of the kind the ad names, on white
                    noun = prompting.subject(pet)[0][4:]
                    kind = (re.search(rf"(\w+\s+)?{noun}", pet, re.I) or re.search(noun, noun)).group(0)
                    stage(work, f"Dressing one {kind} in the product")
                    dressed = c.fetch(c.run(workflows.scene(cfg, c.upload(png, f"{name}-alone.png"),
                                                            DRESS.format(kind=kind), width=1024, height=1024))[0])
                    c.stop()
                    d = qa.same_item(photos[0], dressed)
                    if d["ok"]:
                        d = cut_ok(dressed, CUTOUT_SCENE)
                    qa.unload()
                    c.start()
                    checks.append({"shot": 0, "of": "product cut-out", "try": 5, "dressed": kind, **d})
                    if d["ok"]:
                        png = dressed
                if not v["ok"] and extra_free and own not in extra_free:   # a try with nothing extra beats the
                    v, png = {"ok": True}, extra_free[-1]                     # supplier's pixels with a cat (A/B 10)
                open(os.path.join(work, "product.png"), "wb").write(png)
                if v["ok"]:                           # every scene and the cast photo see the product alone
                    ref = c.upload(png, f"{name}-alone.png")
                elif own:                             # at worst its own pixels on white: the supplier photo's
                    ref = c.upload(own, f"{name}-cut.png")    # scene was copied whole (G2, N, O)
            sheet = False
            if who:                                   # one sheet first, so every shot draws the same person
                stage(work, "Drawing the character sheet")
                kind = prompting.subject(who)[0][4:]
                # Candid: one real photo of them, then cut out onto white. A turnaround grid as the reference was
                # copied as panels, and a photo with a background was copied whole, pose, framing and set.
                if candid and can_edit:
                    text = prompting.candid(look_name, "handheld", who, "", "", False) + (
                        CANDID_ANIMAL if prompting.subject(who)[1] == "it" else CANDID_SHEET)
                    # drawn off the product photo, the person came out wearing the product (a scraper stuck to her
                    # chest), and every shot copied it; off a blank card they come out as just themselves
                    base = c.upload(blank(), f"{name}-blank.png") if SHEET_BLANK else ref
                    if SHEET_BLANK:
                        text += EMPTY_HANDS
                    png = c.fetch(c.run(workflows.ideogram_scene(cfg, base, text, magic=False) if ideo
                                        else workflows.scene(cfg, base, text))[0])
                    png = c.fetch(c.run(workflows.scene(cfg, c.upload(png, f"{name}-who.png"),
                                                        CUTOUT.format(who=kind)))[0])
                else:
                    text = SHEET.format(who=kind, frame=who.rstrip(". ")) + " " + style["still"]
                    png = c.fetch(c.run((workflows.ideogram_scene if ideo else workflows.scene)(cfg, ref, text,
                                                                                                extra=extra))[0])
                open(os.path.join(work, "cast.png"), "wb").write(png)
                anchor, sheet = [c.upload(png, f"{name}-cast.png")], True
            if PRODUCT_SHEETS and not extra and ideo and not candid:   # one photo: a sheet fills in the other sides
                stage(work, "Drawing the product sheet")
                png = c.fetch(c.run(workflows.ideogram_scene(cfg, ref, PRODUCT_SHEET + (
                    f" The product: {desc}" if desc else ""), width=1344, height=768))[0])
                open(os.path.join(work, "product.png"), "wb").write(png)
                c.stop()
                v = qa.same(photos[0], png)
                qa.unload()
                c.start()
                checks.append({"shot": 0, "of": "product sheet", "try": 1, **v})
                if v["ok"]:                           # a wrong sheet would teach every scene the wrong product
                    extra = [c.upload(png, f"{name}-product.png")]
            stills, avoid, todo = [b""] * n, [""] * n, list(range(n))
            for t in range(STILL_TRIES):              # draw them all, judge them all, redraw the bad ones
                for i in todo:
                    stage(work, f"Drawing scene {i + 1} of {n}" + (f" again: {avoid[i][:110].strip()}" if t else ""))
                    # takes 2 and 4 repair the rejected still; take 3 is a fresh draw, in case the edit didn't take
                    edit = can_edit and not (REAL_FRESH and style["real"]) and t % 2 == 1 and avoid[i]
                    drawn = draw(i, avoid[i], stills[i] if edit else None)
                    # a try boxed in white bands never replaces an earlier one that fills the frame: raincoat A/B 5's
                    # shot 3 failed 3 tries on a doubtful "mixed animal" and shipped its 4th, letterboxed in white
                    if not (t and stills[i] is not None and qa.framed(stills[i])["ok"] and not qa.framed(drawn)["ok"]):
                        stills[i] = drawn
                    if i == 0 and t == 0 and n > 1 and not sheet:
                        anchor = [c.upload(stills[0], f"{name}-cast.png")]
                todo, verdicts = judge("still", todo, lambda i: qa.still(stills[i], frames_[i], shows[i],
                                                                         product=photos[0], bar=style["qa"]))
                for i in todo:
                    # said positively: naming the mistake ("no tape strips") tends to draw it again
                    v = verdicts[i]
                    avoid[i] = " " + v["fix"] if v.get("fix") else " Make sure this does not happen: " + v["problem"]
                if not todo:
                    break
            # a still no take could fix is never shipped silently: the ad says so, and nothing posts it unseen
            unresolved = [{"shot": i + 1, "of": "still", "problem": verdicts[i]["problem"]} for i in todo]
            pics = []
            for i, still in enumerate(stills):
                open(os.path.join(work, f"scene{i + 1}.png"), "wb").write(still)
                pics.append(c.upload(still, f"{name}-s{i + 1}.png"))
            synced = lipsync.available(cfg)
            presenter = next((i for i in range(n) if talks[i]), None)
            arolled = AROLL and presenter is not None and has_ltx and synced

            def shares(i, k):                         # (cutaway first?, its seconds) when the presenter takes part
                L = lengths[k]
                share = split(L[i], sum(not t for t in talks[:i])) if arolled and i < n - 1 and not talks[i] else None
                return None if not share or POINTS.search(spoken(variants[k], spans[k], sum(L[:i]),
                                                                 sum(L[:i + 1]))) else share
            # a cutaway the presenter shares is made only as long as the part that ships: all four A/B re-makes'
            # cutaways failed every take on morphs from frame 3 on (past 1.5 s) and went out as photos
            keep = [max(s[1] for s in sh) if all(sh) else longest[i]
                    for i, sh in enumerate([shares(i, k) for k in range(len(lengths))] for i in range(n))]
            # a cut-short cutaway asks only for small real movements: its action never finishes on screen anyway
            # ...its first beat, slowly and calmly; a shot with no action settles (bench 2026-12-14: settled
            # cutaways barely moved and the ad read as photos)
            prompts = [(prompting.beat(actions[i], frames_[i], look, sounds[i]) if actions[i] and CALM_BEAT else
                        prompting.settle(frames_[i], look, sounds[i])) if keep[i] < longest[i] else p
                       for i, p in enumerate(prompts)]
            # the last frame of each pinnable shot, edited from its checked first and checked the same way;
            # a cut-short cutaway isn't pinned: the cut shows the result, not a 2 s transformation
            ends = [None] * n
            pin = [i for i in range(n) if not talks[i] and keys[i] in PINNED and style["real"] and can_edit
                   and has_ltx and PIN_ENDS and actions[i] and keep[i] == longest[i]]
            ask = {i: f"{frames_[i]} A moment later, after this: {actions[i]}" for i in pin}
            last = {}
            for t in range(2):
                for i in pin:
                    stage(work, f"Drawing the last frame of shot {i + 1}" + (" again" if t else ""))
                    g = workflows.scene(cfg, c.upload(last[i] if t else stills[i], f"{name}-e{i + 1}.png"),
                                        (REPAIR.format(fix=avoid[i].strip()) if t else END.format(action=actions[i])),
                                        extra=[ref])
                    last[i] = c.fetch(c.run(g)[0])
                pin, verdicts = judge("last frame", pin, lambda i: qa.still(last[i], ask[i], shows[i],
                                                                           product=photos[0], bar=style["qa"]))
                for i in pin:
                    v = verdicts[i]
                    avoid[i] = " " + v["fix"] if v.get("fix") else " Make sure this does not happen: " + v["problem"]
                if not pin:
                    break
            for i, png in last.items():
                if i not in pin:                      # a last frame that failed its check is not used: unpinned
                    open(os.path.join(work, f"end{i + 1}.png"), "wb").write(png)
                    ends[i] = c.upload(png, f"{name}-end{i + 1}.png")
            todo, fixes = [i for i in range(n) if not talks[i]], [""] * n
            for t in range(CLIP_TRIES):               # a fresh seed where limbs pop in or morph
                for i in todo:
                    # LTX-2.5 at native 1088x1920 looks like camera footage (A/B 2026-12-11: Wan at
                    # 576 + upscaling read as smooth and painted); a take the check rejects is
                    # re-rolled on the other engine, since each fails on different shots.
                    lt = has_ltx and (t % 2 == 0 or ends[i] or REAL_FRESH and style["real"])
                    if SETTLE_LAST and t == CLIP_TRIES - 1 and style["real"] and "stays where it is" not in prompts[i]:
                        # the last try asks for small movements: a scripted action that broke twice would break again
                        prompts[i], ends[i], fixes[i] = prompting.settle(frames_[i], look, sounds[i]), None, ""
                    stage(work, f"Animating shot {i + 1} of {n}" + (" again (the check found a glitch)" if t else "")
                          + (" with LTX-2.5" if lt else " with Wan 2.2"))
                    try:
                        _shot(c, work, f"clip{i + 1}.mp4",
                              workflows.ltx(cfg, pics[i], prompts[i] + fixes[i], keep[i] + 0.4, *LTX_SIZE,
                                            last=ends[i]) if lt else
                              workflows.motion(cfg, pics[i], prompts[i] + fixes[i], keep[i] + 0.4, upscale=up))
                    except (RuntimeError, httpx.HTTPError, OSError) as e:
                        if not t:
                            raise                     # no take yet: nothing to fall back on
                        # a re-roll that failed (ComfyUI lost the job, restarted...) keeps the earlier take
                        checks.append({"shot": i + 1, "of": "clip", "try": t + 1, "ok": True, "problem": "",
                                       "reroll_failed": str(e)[:300]})
                        todo = [j for j in todo if j != i]
                        continue
                    used_ltx = used_ltx or lt
                    for row in clips:
                        row[i] = f"clip{i + 1}.mp4"
                if not todo:
                    break
                # judged on morphs alone: with the supplier photo and the shot's selling point added, the check
                # agreed with eye labels on 4 of 16 bench clips and failed all 8 good ones; without, 10 of 16.
                # Both are checked on the still already
                todo, verdicts = judge("clip", todo, lambda i: qa.clip(tools["ffmpeg"], os.path.join(work, f"clip{i + 1}.mp4"),
                                                               keep[i] + 0.4, "", "",
                                                               bar=qa.REAL_CLIP if style["real"] else style["qa"]))
                for i in todo:                        # the next take is told how to move, not what went wrong
                    fixes[i] = " " + verdicts[i]["fix"] if verdicts[i].get("fix") else ""
            if arolled and PRESENTER_ON_FAIL and style["real"] and todo:
                # a cutaway no take could make is neither shipped broken nor held as a photo: the presenter says its
                # line on camera (the paw balm ad, made live 2026-12-14, held 3 of 4 cutaways as photos, one the
                # bare stick on white, and read as a montage). Calm takes go too: a fused hand moving gently is
                # still cursed, and a talking take is the cheap, reliable shot
                gone = set(todo)
                checks += [{"shot": i + 1, "of": "clip", "ok": True, "presenter_instead": True,
                            "problem": "every take failed: " + verdicts[i]["problem"]} for i in todo]
                todo = []
            if not arolled and DROP_FAILED_CUTAWAYS and style["real"] and todo:
                # Cutaways are shared across hooks. Keep talking takes on their original words.
                durations = {i: _video_duration(tools["ffmpeg"], work, clip)
                             for i, clip in enumerate(clips[0]) if not talks[i] and i not in todo}
                dropped, edited = drop_failed(lengths, durations, todo)
                checks += [{"shot": i + 1, "of": "clip", "ok": True, "dropped": True,
                            "problem": "every take failed: " + verdicts[i]["problem"]} for i in sorted(dropped)]
                todo = [i for i in todo if i not in dropped]
            if STILL_ON_FAIL and style["real"]:
                stills = []                           # not `held`: that is the product sentence talking shots add
                # a take of small movements ships even when the check flags it: on the bench all 8 read as phone
                # footage by eye and the check failed 3, mostly on dog legs; a held still is the slideshow the user saw
                settled = [i for i in todo if "stays where it is" in prompts[i]]
                todo = [i for i in todo if i not in settled]
                for i in todo:                        # never ship broken physics: hold the approved still instead
                    try:
                        push(tools["ffmpeg"], os.path.join(work, f"scene{i + 1}.png"), keep[i] + 0.4,
                             os.path.join(work, f"clip{i + 1}.mp4"))
                    except (subprocess.CalledProcessError, OSError):
                        continue                      # the last take stays, reported below
                    stills.append(i)
                    checks.append({"shot": i + 1, "of": "clip", "ok": True, "held_still": True,
                                   "problem": "every take failed: " + verdicts[i]["problem"]})
                todo = [i for i in todo if i not in stills] + settled     # shipped moving, still reported
            unresolved += [{"shot": i + 1, "of": "clip", "problem": verdicts[i]["problem"]} for i in todo]
            # A-roll: the presenter also says every other line on camera, off their own talking still; the
            # cutaway keeps only its first seconds (a 4 s cutaway was a living photo, every flaw on show)
            jobs = [(i, i, clips) for i in range(n) if talks[i]] + (
                [(i, presenter, arolls) for i in range(n) if i in gone or any(shares(i, k) for k in range(len(lengths)))])
            calm = {}                                 # talking still -> the same still with empty hands
            for j in sorted({j for _, j, into in jobs if into is arolls or EMPTY_TALK and style["real"]}):
                stage(work, f"Emptying the presenter's hands in shot {j + 1}")
                out = c.run(workflows.scene(cfg, pics[j], EMPTY_EDIT))
                if not out:
                    calm[j] = pics[j]
                    unresolved.append({"shot": j + 1, "of": "presenter", "problem": "Empty-hand edit returned no image."})
                    continue
                png = c.fetch(out[0])
                if CLOSE_PRESENTER and synced and has_ltx and look_name == "ugc":
                    png, box = lipsync.portrait(cfg, png)
                    checks.append({"shot": j + 1, "of": "presenter framing", "crop": box,
                                   "ok": box is not None})
                    if box is None:
                        unresolved.append({"shot": j + 1, "of": "presenter",
                                           "problem": "Original framing retained. Check the face, arms and hands."})
                with open(os.path.join(work, f"presenter{j + 1}.png"), "wb") as f:
                    f.write(png)
                calm[j] = c.upload(png, f"{name}-calm{j + 1}.png")
            for i, j, into in jobs:
                talked = True
                stage(work, f"Lip-syncing the presenter in shot {i + 1}")
                for k, L in enumerate(lengths):       # lips follow this variant's own words in this slot
                    wav = f"talk{i + 1}-{k + 1}.wav"
                    a, sec, pic, prod = sum(L[:i]), L[i], pics[j], held   # J2's talking shots morphed the product
                    if j in calm:                     # ...and A/B 9's mitt became a glove as she raised it
                        pic, prod = calm[j], ""
                    if into is arolls:                # only the words the presenter is seen saying: the 5 s
                        share = (True, 0.0) if i in gone else shares(i, k)   # gloves take never synced, short ones did
                        if not share:
                            continue
                        first, b = share
                        a, sec, pic, prod = a + (b if first else 0), sec - b, calm[j], ""
                    # the slice covers the whole clip LTX makes, so lips and voice share one clock; it starts
                    # LEAD early, a still beat for the sync to lock onto, cut off again below
                    cut(tools["ffmpeg"], work, f"voice{k + 1}.wav", a - LEAD, sec + 0.2 + LEAD, wav,
                        48000 if has_ltx else 16000)          # InfiniteTalk's wav2vec wants 16 kHz
                    said = prompting.talking(frames_[j], spoken(variants[k], spans[k], a, a + sec),
                                             voice or VOICE, look) + prod
                    audio = c.upload(open(os.path.join(work, wav), "rb").read(), f"{name}-{wav}")
                    into[k][i] = f"{'clip' if into is clips else 'aroll'}{i + 1}-{k + 1}.mp4"
                    best = None
                    for t in range(TALK_TRIES if synced else 1):
                        take = f"clip{i + 1}-{k + 1}-take{t + 1}.mp4"
                        # LTX-2.5 speaks the given voice at native 1080p with a real face;
                        # InfiniteTalk (480p, barely moves) only when LTX is not installed
                        _shot(c, work, take,
                              workflows.ltx(cfg, pic, said, sec + 0.2 + LEAD, *LTX_SIZE, audio=audio) if has_ltx
                              else workflows.talk(cfg, pic, audio, said, sec + 0.2 + LEAD, upscale=up))
                        if not synced:
                            os.replace(os.path.join(work, take), os.path.join(work, into[k][i]))
                            break
                        # SyncNet on the CPU: do the lips follow this hook's own words?
                        s = lipsync.score(cfg, tools["ffmpeg"], os.path.join(work, take), os.path.join(work, wav))
                        checks.append({"shot": i + 1, "of": "sync", "variant": k + 1, "try": t + 1,
                                       "ok": lipsync.good(s), **s})
                        if lipsync.better(best, s):
                            best = s
                            os.replace(os.path.join(work, take), os.path.join(work, into[k][i]))
                        if lipsync.good(s):
                            break
                    if into is arolls and keep[i] == longest[i] and i not in gone and not (best and lipsync.good(best)):
                        into[k][i] = ""               # no lips on the words: the cutaway runs whole instead
                        continue
                    if synced and has_ltx and QUIET_ON_FAIL and best and not lipsync.good(best):
                        # lips that never followed the words (U's closing shot, 3 takes under conf 1) read
                        # as fake at once: the same person with a closed mouth, the voice heard over them
                        stage(work, f"Shot {i + 1}'s lips would not follow the words: a quiet take instead")
                        _shot(c, work, into[k][i], workflows.ltx(cfg, pic, prompting.quiet(frames_[j], look),
                                                                  sec + 0.2 + LEAD, *LTX_SIZE))
                        if into is clips:             # a cut-short cutaway's presenter goes quiet the same way
                            lips[k].append({"shot": i + 1, "ok": True, "quiet": True, "conf": best.get("conf")})
                        best = None
                    # drop the lead beat, and move the picture onto the voice if SyncNet found it a few frames off
                    lipsync.shift(tools["ffmpeg"], os.path.join(work, into[k][i]),
                                  best["offset"] if best and lipsync.good(best) else 0, LEAD)
                    if best and into is clips:
                        lips[k].append({"shot": i + 1, "ok": lipsync.good(best), "conf": best.get("conf"),
                                        "shifted": best.get("offset", 0) if lipsync.good(best) else 0})
        if music.strip().lower() not in ("none", "off", "no") and workflows.ACE_STEP in have:
            stage(work, "Making the music")
            out = c.run(workflows.music(cfg, music or MUSIC, end_max + 1))
            if out:
                bed = "music.flac"
                open(os.path.join(work, bed), "wb").write(c.fetch(out[0]))
    finally:
        c.free()
        media._stop_later()

    results = []
    pipeline = (("ideogram clean + " if cleaned else "") + ("ideogram" if ideo else "qwen-edit") + " scenes + wan 14b" + (" + ltx-2.5" if used_ltx else "") + (" + " + ("ltx lip-sync" if has_ltx else "infinitetalk") + (" + syncnet" if synced else "") if talked else "")
                + (f" + {upname}" if up else "") + (" + z-image realism" if refine else "") + " + qa" if real else "wan 5b on the photo") + (" + music" if bed else "")
    for k, (v, sp, L) in enumerate(zip(variants, spans, lengths)):
        stage(work, f"Editing version {k + 1} of {len(variants)}: cuts, captions, sound")
        end = sum(L)
        subs = f"captions{k + 1}.ass"
        open(os.path.join(work, subs), "w", encoding="utf-8").write(captions(v, sp, title, price, cta, end))
        tag = "" if k == 0 else f"-hook{k + 1}"
        out_rel = f"media/{name}-ad{tag}.mp4"
        out_abs = os.path.join(workspace, out_rel)
        # a cutaway that is gone is the presenter's take, whole, in its place
        shots_k, lens_k, talks_k = aroll([arolls[k][i] if i in gone and arolls[k][i] else c_ for i, c_ in enumerate(clips[k])],
                                         [a_ if i not in gone else "" for i, a_ in enumerate(arolls[k])], L,
                                         [t or i in gone for i, t in enumerate(talks)])
        if dropped:
            kept = [i for i in range(n) if i not in dropped]
            shots_k = [shots_k[i] for i in kept]
            lens_k = [edited[k][i] for i in kept]
            talks_k = [talks_k[i] for i in kept]
        assemble(tools["ffmpeg"], work, shots_k, lens_k, out_abs, f"voice{k + 1}.wav", subs, bed, style["mic"],
                 talks_k, prompting.grade(look))
        poster_rel = f"media/{name}-ad{tag}.jpg"
        poster(tools["ffmpeg"], work, out_abs, os.path.join(workspace, poster_rel), at=min(0.8, sp[0][1]))
        media.write_meta(workspace, out_rel, {
            "tool": "make_ad", "lines": v, "spans": sp, "scenes": [f"{s}  [{m}]" for s, m in shots], "title": title,
            "price": price, "cta": cta, "voice": voice or (VOICE if tools.get("qwen_tts") else "af_heart"),
            "music": (music or MUSIC) if bed else "none", "source": source, "clips": len(L),
            "seconds": round(end, 1), "pipeline": pipeline, "look": look, "qa": checks, "unresolved": unresolved,
            "claims": claims, **({"lipsync": lips[k]} if lips[k] else {}), **({"variant_of": f"media/{name}-ad.mp4"} if k else {})})
        results.append({"video": out_rel, "poster": poster_rel, "seconds": round(end, 1), "hook": v[0],
                        **({"lipsync": lips[k]} if lips[k] else {})})
    stage(work, "Done")
    return {**results[0], "clips": n, "pipeline": pipeline, "variants": results, "qa": checks,
            "unresolved": unresolved, "claims": claims}
