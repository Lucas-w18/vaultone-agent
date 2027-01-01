"""Studio: make an ad from the phone.

Product photos in, a drafted script (vision model + the ads playbook) to edit,
then make_ad in a background queue. Flagged cuts get review notes. Others get a post kit: caption,
hashtags, where and when to post. "I posted it" adds a row to the results log
that the income agent learns from."""
from __future__ import annotations

import base64
import contextlib
import csv
import dataclasses
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import httpx

from .. import crew, director, placement, prompting, reel
from ..paths import AI_DIR

PLAYBOOK = ("playbook/ads.md", "playbook/loop.md")
RESULTS = "research/results.csv"
RESULT_COLS = ["date", "platform", "product", "concept", "hook", "video", "url", "views_24h", "views_72h", "likes",
               "comments", "shares", "buy_comments", "link_clicks", "orders", "notes"]
WHERE = ("TikTok first, then the same video on Instagram Reels, YouTube Shorts and Facebook Reels. "
         "Best times: 7-9 am, 12-1 pm or 7-10 pm US Eastern. Turn on the \"AI-generated\" label. "
         "At most 3 posts per account per day.")

# Video types the draft can follow; "auto" lets the model pick what suits the product.
STYLES = {
    "object": "The product talks: in shot 1 the product itself, in its real setting, has simple cartoon eyes and a "
              "mouth and complains straight to camera in a tired, sassy voice about the problem it solves (talk "
              "shots; describe it as 'the <product> with cartoon eyes and a mouth'). Four beats: setup, complaint, "
              "escalation, a tag line that lands the benefit. Under 40 words, 8-15 s. The voice is a character "
              "voice, not a narrator.",
    "asmr": "Satisfying ASMR demo: 3 macro or top-down static shots of the product doing its job up close (a "
            "cut, a press, a scrape, a pour), each ending in a clean end state; the real sound is the star (name it "
            "in sound:), the music is 'none', and there are at most two short spoken lines.",
    "auto": "Pick the type below that would stop a scroll best for this product and say which in \"style\".",
    "talking": "UGC talking to camera: one real-looking person holds the phone at arm's length or props it up and "
               "talks straight into the lens about the problem and how this fixed it; cut to 2-3 shots of the "
               "product in use. Use camera 'talk' for every shot where they speak.",
    "problem": "Problem then solution: open on the annoying moment (show it, don't explain it), then the product "
               "fixing it, then the calm payoff.",
    "pov": "POV: the camera is the buyer's eyes (hands in frame, their home, their car); the hook starts with "
           "'POV:'. Nobody talks to camera.",
    "story": "A tiny story or skit with a twist: a relatable moment between two people or a person and their pet, "
             "the product saves the day, a light funny ending.",
    "before_after": "Before and after: the same place and person, first without the product, then with it; "
                    "the change must be obvious in one glance.",
    "demo": "Satisfying close-up demo: hands using the product, close and tactile, real sounds; few words.",
    "reasons": "'3 reasons' list: each line is one reason, each shot shows exactly that reason.",
    "unboxing": "Unboxing and first try: hands open the package on a kitchen table, take it out, try it right away.",
}
HOOK_TYPES = ("call-out (\"If you have a dog that...\"), curiosity gap (\"I didn't think this would work\"), "
              "pattern interrupt (a surprising first image or line), POV, \"stop doing X\" / mistake, "
              "a result first (\"I tested this for a week and...\"), a bold claim a viewer wants to argue with, "
              "unpopular opinion, storytime (\"So this happened at 6am\"), and a question viewers want to answer "
              "in the comments (\"Which one would you pick?\"); not \"comment YES\" or \"like if\", which the "
              "apps push down")

DRAFT = """You write short vertical video ads for a small online store, following this playbook:

{playbook}

The product (photo attached): {title}
Price: {price}
About it / who it is for: {about}
The seller's idea for this video (build on it, keep what they asked for): {idea}
Video type: {style}
Look: {look} (write every first frame and action to suit this look)

Plan ONE ad. Return only JSON:
{{"title": "the product's short name if not given above",
  "style": "the video type you followed",
  "lines": ["3-5 short spoken lines; the first is the hook; sounds like a real person, not an ad"],
  "hooks": ["4 alternative first lines, each a different kind: {hook_types}"],
  "setting": "where the whole story happens, when, and the light, as one phrase, e.g. 'in a dark gravel driveway
              at dawn, flat blue light'; every shot happens there",
  "scenes": ["4-5 shots in story order. Write each as
             '<camera>: <first frame: who, where, light> | moves: <ONE action as 3-5 beats in order, joined with
             "then", ending in a clear end state> | sound: <the real sounds you would hear, e.g. boots on snow, plastic
             scraping ice> | show: <the selling point that must be visible>'. A talk shot has no moves and no
             sound: talking is its action and the voice is its sound. Camera is one of talk, push in, handheld, orbit, macro, dolly,
             pov, static, freeze (bullet time: the action hangs mid-air while the camera arcs; a hook), dive (the
             camera plunges from high above down to the subject; a hook) ('talk' = the person speaks the line to camera, lips in sync; their face stays toward the
             camera for the whole shot, so no turning around or walking off in a talk shot). Show the product worn or in
             use; describe people and animals concretely (age, build, clothes), where each hand and foot is, what
             holds or carries each object; one person or animal per shot unless the story needs two; everyday light,
             no golden hour, no 'slowly', no 'slow motion', no crowds, nothing in the air; no effects: nothing
             glows, oozes, melts, steams, sparks or transforms on screen (the video model turns that into goo); show
             the before and the after (frosted glass, then clear glass), not the process"],
  "voice": "a voice described in words (age, accent, tone, pace); the same person as the one on camera",
  "music": "an instrumental music style for the bed",
  "caption": "one line for the post in the buyer's words, plus a question that invites comments",
  "hashtags": ["3-5: one broad, two niche, one about the problem"]}}
{craft}"""


def craft() -> str:
    """The ugc-ad-shots skill's rules, the one place they live (agents load the same skill)."""
    from ..skills import split_frontmatter
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "builtin_skills", "ugc-ad-shots", "SKILL.md")
    body = split_frontmatter(Path(path).read_text(encoding="utf-8"))[1]
    return body[body.index("How a scroll-stopping ad is built"):]


def review_notes(result: dict, variant: int) -> list[str]:
    """Shared cutaways, but each hook has independent presenter takes."""
    notes = [f"Shot {u['shot']} ({u['of']}): {u['problem']}" for u in result.get("unresolved", [])]
    attempts = {}
    for q in result.get("qa", []):
        if q.get("variant", variant) != variant:
            continue
        if q.get("held_still"):
            notes.append(f"Shot {q['shot']} uses a still after motion failed.")
        if q.get("of") == "sync":
            attempts.setdefault(q["shot"], []).append(q["ok"])
    for shot, tries in attempts.items():
        if not any(tries):
            notes.append(f"Shot {shot} passed 0/{len(tries)} sync checks. Inspect the final cut.")
    return notes


QUICK_PROMPTS = {"image": "describe the picture", "music": "describe the music (genre, mood, instruments)",
                 "photo": "describe the new setting", "clip": "describe the camera move",
                 "voice": "enter the narration", "game": "describe the game", "film": "tell the idea",
                 "animation": "tell the idea", "cut": "say in a sentence what the video should be"}
PLAN_TOKENS = 20000
STYLES_CODE = ("toy town story", "low-poly host show", "embroidery", "flat vector explainer", "whiteboard doodle", "stick figure comedy", "paper cut-out", "motion poster", "kinetic type", "physics toy", "generative loop", "data race",
               "isometric world", "pixel art", "one line", "retro poster", "clay or toy 3D", "code or terminal")


MAX_CLIPS = 12


class StudioError(Exception):
    pass


def _video(form: dict) -> bytes:
    """The uploaded video, checked by its first bytes."""
    try:
        data = base64.b64decode(str(form.get("video") or ""), validate=True)
    except ValueError:
        raise StudioError("the video did not arrive whole") from None
    if len(data) < 10_000 or not (data[4:8] == b"ftyp" or data[:4] == b"\x1aE\xdf\xa3"):
        raise StudioError("send a video file (MP4, MOV or WebM)")
    return data


PHOTO_MODELS = {"ideogram": "Ideogram 4.6 Dev", "qwen": "Qwen Image Edit"}


def photo_models(cfg):
    from .. import ads, media, workflows
    if not cfg:
        return []
    have = media.available_models(cfg)
    available = []
    if not workflows.missing(have, workflows.QWEN_EDIT):
        available.append("qwen")
    if ads.ideogram_ok(cfg) and not workflows.missing(have, workflows.IDEOGRAM):
        available.append("ideogram")
    return available


def choose_photo_model(requested, prompt, available):
    """Prefer close product detail only when requested. Wide framing takes precedence."""
    if requested != "auto":
        if requested not in available:
            raise StudioError("Selected model is unavailable. Check the installed weights and local model settings.")
        return requested
    if not available:
        raise StudioError("No product photo model is enabled and installed")
    wide = re.search(r"\b(wide|establishing|full room|negative space|environmental|distant)\b", prompt, re.I)
    detail = re.search(r"\b(hero|macro|close[ -]?up|close framing|studio|packshot|beauty shot)\b", prompt, re.I)
    preferred = "ideogram" if detail and not wide else "qwen"
    return preferred if preferred in available else available[0]


def plainly(e: Exception) -> str:
    """Why a job failed, for somebody on a phone (12-30: "StudioError: httpx.ReadTimeout: timed out" told the owner nothing)."""
    if isinstance(e, TimeoutError):                      # the line for the card gave up, no model was asked yet
        return "The graphics card was busy with other work for too long. Try again."
    if re.search(r"(?:Read|Connect|Pool)Timeout|timed out", f"{type(e).__name__}: {e}"):
        return "The AI model on this PC stopped answering. Try again."
    if isinstance(e, FileNotFoundError) and e.filename:
        return f"A file this needs is not there: {os.path.basename(str(e.filename))}"
    return str(e) if isinstance(e, (StudioError, httpx.ConnectError, httpx.HTTPStatusError)) else f"{type(e).__name__}: {e}"


class Studio:

    def __init__(self, home: str, workspace_of, *, make=None, ask=None):
        self.home, self.workspace_of = home, workspace_of
        self.path = os.path.join(home, "studio-jobs.json")
        self._make, self._ask = make or self._make_ad, ask or self._ask_model
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self.jobs = self._load()
        for j in self.jobs:                        # a restart interrupts what was running; the queue waits on
            if j["status"] == "running":
                j.update(status="error", error="VaultOne was restarted while this was being made. Try again.")
        self._save()                               # on disk too: anything reading the file saw "running" forever
        threading.Thread(target=self._worker, daemon=True, name="studio").start()

    # ── persistence ──────────────────────────────────────────────────────────
    def _load(self) -> list[dict]:
        try:
            return [j for j in json.loads(Path(self.path).read_text(encoding="utf-8")) if j["id"] and j["status"]]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError, KeyError):
            with contextlib.suppress(OSError):      # the next save would write over the list of everything made
                os.replace(self.path, self.path + ".damaged")
            return []

    def _save(self) -> None:
        from ..tools import _write_text
        with self._lock:                           # a film saves how far it is while a tap adds a job: both wrote the same temporary file
            keep = [j for i, j in enumerate(self.jobs) if i >= len(self.jobs) - 50 or j["status"] in ("queued", "running")]
            # a program that had the list open ended the worker, and nothing was made after it (12-31)
            # without `indent` the text is made in one go: a job that changed halfway ended this
            _write_text(self.path, json.dumps(keep, ensure_ascii=False))

    def list(self) -> dict:
        from .. import media, train
        cfg = media.config(self.home)
        with self._lock:
            return {"jobs": [j for i, j in enumerate(reversed(self.jobs)) if i < 30 or j["status"] in ("queued", "running")], "where": WHERE,
                    "photo_models": photo_models(cfg),
                    "shots": {kind: {g: list(names) for g, names in director.options(kind).items()}
                              for kind in ("photo", "clip")},
                    "media": list(crew.MEDIA), "moves": list(crew.MOVES), "styles": list(STYLES_CODE),
                    "placed": placement.listed(self.home),
                    "products": train.trained(cfg["comfy_dir"]) if cfg else []}

    # ── quick jobs: an image, a song, a game ─────────────────────────────────
    def submit_quick(self, form: dict) -> dict:
        kind = form.get("kind")
        text = str(form.get("prompt") or "").strip()
        if not isinstance(kind, str) or kind not in QUICK_PROMPTS:
            raise StudioError("unknown kind")
        if not text:
            raise StudioError(QUICK_PROMPTS[kind])
        if kind == "voice" and len(text) > 800:
            raise StudioError("use at most 800 characters per voiceover")
        to = form.get("to") or ""
        self.workspace_of(to)
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        opts = self._quick_opts(kind, form)
        photos = self._save_reference(jid, form) if kind in ("photo", "clip") else []
        if kind == "cut":
            photos = [os.path.join(self.home, "studio", "clips", n) for n in form["clips"]]
        job = {"id": jid, "kind": kind, "status": "queued", "created": time.time(), "to": to, "photos": photos,
               "title": text[:80], "prompt": text[:4000], "opts": opts, "lines": [], "hashtags": [], "videos": [],
               "error": ""}
        with self._lock:
            self.jobs.append(job)
            self._save()
        self._wake.set()
        return job

    def submit_reel(self, form: dict) -> dict:
        """A video from the phone to take apart. It stays on this PC, under <home>/studio."""
        medium = str(form.get("medium") or "")
        if medium and medium not in crew.MEDIA:
            raise StudioError("unknown medium")
        self._product(form)
        url = reel.link(str(form.get("link") or "")[:4000])
        if form.get("link") and not url:
            raise StudioError("paste a link to a video on TikTok, Instagram, Facebook, YouTube, X, Pinterest, Reddit or Vimeo")
        data = b"" if url else _video(form)
        to = form.get("to") or ""
        self.workspace_of(to)
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        os.makedirs(os.path.join(self.home, "studio"), exist_ok=True)
        path = os.path.join(self.home, "studio", jid + "-reel.mp4")
        if not url:
            with open(path, "xb") as f:
                f.write(data)
        idea = " ".join(str(form.get("idea") or "").split())[:3000]
        job = {"id": jid, "kind": "reel", "status": "queued", "created": time.time(), "to": to, "photos": [path], "title": (idea or "A reel, taken apart")[:80],
               "prompt": idea, "opts": {"medium": medium, "link": url, "product": str(form.get("product") or "")}, "lines": [], "hashtags": [], "videos": [], "error": ""}
        with self._lock:
            self.jobs.append(job)
            self._save()
        self._wake.set()
        return job

    def keep_clip(self, form: dict) -> dict:
        """One of the owner's clips, sent ahead of the edit it is for: several together would not fit one request."""
        data, name = _video(form), uuid.uuid4().hex + ".mp4"
        os.makedirs(os.path.join(self.home, "studio", "clips"), exist_ok=True)
        with open(os.path.join(self.home, "studio", "clips", name), "xb") as f:
            f.write(data)
        return {"clip": name}

    def _make_cut(self, job: dict) -> list[dict]:
        """The clips become one finished video, in a process of its own: it picks its own model and holds the card in turns."""
        import subprocess

        from .. import media
        folder, o = os.path.join(self.home, "studio", job["id"] + "-cut"), job["opts"]
        p = subprocess.Popen([sys.executable, "-m", "harness.clip_edit", "--seconds", str(o["seconds"]), "--voice", o["voice"], "--look", o.get("look") or "", "--", folder, job["prompt"], *job["photos"]],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                             cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             env={**os.environ, "VAULTONE_HOME": self.home, "PYTHONIOENCODING": "utf-8"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        last, end = "", threading.Timer(6 * 3600, lambda: p.kill())      # an edit that hangs held back everything queued behind it
        end.daemon = True
        end.start()
        with p:
            for line in p.stdout:
                if line.strip():
                    last = line.strip()
                    job["stage"] = last[:160]
                    with self._lock:
                        self._save()
        end.cancel()
        made = os.path.join(folder, os.path.basename(folder) + ".mp4")
        if p.returncode or not os.path.isfile(made):
            raise StudioError(last[-400:] or "the edit stopped")
        with open(os.path.join(folder, "story.json"), encoding="utf-8") as f:
            story = json.load(f)
        with open(made, "rb") as f:
            rel = media.save(self.workspace_of(job["to"]), f.read(), story.get("title") or job["title"], ".mp4",
                             {"tool": "clip_edit", "title": story.get("title") or job["title"], "caption": story.get("caption") or "", "draft": True})
        return [{"file": os.path.basename(rel), "poster": "", "hook": story.get("hook") or "", "seconds": o["seconds"], "review": ""}]

    def _make_reel(self, job: dict) -> list[dict]:
        """What makes it work, and a plan for one of our own in that shape. Nothing is filmed: the owner reads the plan first."""
        from .. import media, previz
        from ..paths import find_ffmpeg
        cfg = media.config(self.home) or {}
        ffmpeg = find_ffmpeg(cfg)
        if not ffmpeg:
            raise StudioError("ffmpeg is not installed")
        folder = os.path.join(self.home, "studio", job["id"] + "-reel")

        def say(text):
            job["stage"] = text
            self._save()
        try:
            if job["opts"].get("link") and not os.path.isfile(job["photos"][0]):
                say("Getting the video from the link")
                reel.fetch(job["opts"]["link"], job["photos"][0], ffmpeg)
            if previz.probe(ffmpeg, job["photos"][0])[2] > reel.LONGEST:
                raise ValueError(f"send at most {reel.LONGEST // 60} minutes")
            say("Finding the cuts, words and beat")
            f = reel.take_apart(job["photos"][0], folder, ffmpeg)
            say("Watching every shot")
            f = reel.look(f, folder, self._ask)
        except (ValueError, OSError, RuntimeError) as e:
            raise StudioError(str(e)) from None
        job["study"], job["bpm"] = reel.sheet(f), f["bpm"]
        say("Planning ours in that shape")
        if style := reel.MADE.get(f.get("made") or ""):                     # drawn, not filmed: a story for the code-video skill, in that style
            found = ""
            if f.get("real") and job["prompt"]:          # the model that writes knows nothing newer than its training
                say("Looking the facts up on the web")
                with contextlib.suppress(StudioError, OSError, subprocess.SubprocessError):       # no web is no reason to lose the breakdown
                    found = job["facts"] = self._agent(folder, reel.RESEARCH.format(idea=job["prompt"]))
                say("Writing ours in that shape")
            try:
                job["story"] = {**reel.write(f, self._plan, job["prompt"], found), "style": style, "seconds": max(12, min(60, reel.length(f))),
                                "look": " ".join(f"{k}: {f[k]}." for k in ("look", "light", "captions") if f.get(k))}
            except ValueError as e:
                raise StudioError(f"the breakdown is here, but no story came of it ({e}); send it again") from None
            job["story"]["order"] = reel.order(job["story"])
            return []
        try:
            job["brief"] = self._planned(reel.question(f, job["prompt"], job["opts"].get("medium") or ""), self._product(job["opts"]), shape=False)
        except ValueError as e:
            raise StudioError(f"the breakdown is here, but the plan was not usable ({e}); send it again") from None
        return []

    def _quick_opts(self, kind: str, form: dict) -> dict:
        if kind == "cut":
            names = form.get("clips")
            if not isinstance(names, list) or not 1 <= len(names) <= MAX_CLIPS:
                raise StudioError(f"choose 1 to {MAX_CLIPS} videos")
            if any(not re.fullmatch(r"[0-9a-f]{32}\.mp4", str(n)) or not os.path.isfile(os.path.join(self.home, "studio", "clips", n)) for n in names):
                raise StudioError("one of the videos did not arrive; choose them again")
            from ..phone_edit import LOOKS
            seconds, voice, look = form.get("seconds", 25), form.get("voice", "male"), form.get("look") or ""
            if seconds not in (15, 25, 40, 60) or voice not in ("male", "female") or look not in ("", *LOOKS):
                raise StudioError("unknown length, voice or look")
            return {"seconds": seconds, "voice": voice, "look": look}
        if kind == "music":
            try:
                seconds = int(form.get("seconds") or 30)
            except (TypeError, ValueError, OverflowError):
                raise StudioError("invalid music duration") from None
            return {"lyrics": str(form.get("lyrics") or "")[:3000], "seconds": max(5, min(seconds, 240))}
        if kind == "image":
            return {"product": str(form.get("product") or "")[:40], "shape": form.get("shape") or "square"}
        if kind == "voice":
            speaker = form.get("speaker", "Zoey")
            if speaker not in ("Zoey", "Miles"):
                raise StudioError("choose Zoey or Miles")
            return {"speaker": speaker}
        if kind == "film":
            try:
                brief = crew.read(json.dumps(form.get("brief") or {}))
            except ValueError as e:
                raise StudioError(f"write the brief first ({e})") from None
            if len(brief["shots"]) > 8:
                raise StudioError("at most 8 shots in one film")
            mode = form.get("music") or "own"
            if mode not in ("own", "song", "none"):
                raise StudioError("choose the music")
            try:
                bpm = int(form.get("bpm") or 0)
            except (TypeError, ValueError, OverflowError):
                raise StudioError("the tempo is a number, like 92") from None
            if bpm and not 50 <= bpm <= 200:
                raise StudioError("a song has between 50 and 200 beats a minute")
            brief["score"] = {**(brief.get("score") if isinstance(brief.get("score"), dict) else {}), "mode": mode, "bpm": bpm}
            return {"brief": brief, "tall": form.get("shape") != "wide", "step": "stills"}
        if kind == "animation":
            style = str(form.get("style") or "")
            if style and style not in STYLES_CODE:
                raise StudioError("unknown style")
            try:
                seconds = max(8, min(int(form.get("seconds") or 30), 90))
            except (TypeError, ValueError, OverflowError):
                raise StudioError("invalid length") from None
            like = str(form.get("like") or "")
            if like and self._job(like).get("kind") != "reel":
                raise StudioError("that is no reel")
            return {"style": style, "seconds": seconds, "like": like, "tall": form.get("shape") != "wide", "voice": bool(form.get("narrator", True))}
        try:
            shot = director.picks(kind, form.get("shot"))
        except ValueError as e:
            raise StudioError(str(e)) from None
        if kind == "photo":
            requested = form.get("photo_model", "auto")
            if requested not in ("auto", "ideogram", "qwen"):
                raise StudioError("unknown product photo model")
            return {"photo_model": requested, "shot": shot}
        return {"shot": shot} if kind == "clip" else {}

    def _save_reference(self, jid: str, form: dict) -> list[str]:
        """The one uploaded reference photo, saved under <home>/studio. Never fetches a URL."""
        images = form.get("images")
        if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], str):
            raise StudioError("choose one reference photo")
        data = _photos({"images": images})[0]
        if not data:
            raise StudioError("empty reference photo")
        os.makedirs(os.path.join(self.home, "studio"), exist_ok=True)
        path = os.path.join(self.home, "studio", jid + "-1.img")
        with open(path, "xb") as f:
            f.write(data)
        return [path]

    def _make_quick(self, job: dict) -> list[dict]:
        import importlib

        from .. import media, train, workflows
        for m in (media, train, workflows, director):
            importlib.reload(m)
        if job["kind"] == "game":
            return self._make_game(job)
        if job["kind"] == "animation":
            return self._make_animation(job)
        if job["kind"] == "reel":
            return self._make_reel(job)
        if job["kind"] == "cut":
            return self._make_cut(job)
        cfg = media.config(self.home)
        if cfg is None:
            raise StudioError("ComfyUI is not installed")
        ws, o, prompt = self.workspace_of(job["to"]), job["opts"], job["prompt"]
        if job["kind"] == "voice":
            return self._voiceover(job, cfg, ws)
        if job["kind"] == "film":
            return self._make_film(job, cfg, ws)
        if job["kind"] in ("photo", "clip"):
            with open(job["photos"][0], "rb") as src:
                reference = media.as_png(src.read())
            clip = job["kind"] == "clip"
            prompt = director.direct(job["kind"], prompt, o.get("shot") or {})
            if not clip:
                engine = choose_photo_model(o.get("photo_model", "qwen"), prompt, photo_models(cfg))
                texture = not workflows.missing(media.available_models(cfg), workflows.Z_IMAGE)

            def graph(client):
                first = scene(client.upload(reference, uuid.uuid4().hex + ".png"))
                if clip or not texture:
                    return first
                still = client.upload(client.fetch(client.run(first)[0]), uuid.uuid4().hex + ".png")
                return workflows.realism(still, prompt + " Real texture, natural grain.",
                                         0.10 if engine == "ideogram" else 0.25)

            def scene(name):
                if clip:
                    return workflows.ltx(cfg, name, prompt, 5, 576, 1024)
                if engine == "ideogram":
                    return workflows.ideogram_scene(cfg, name, prompt, width=720, height=1280, magic=False)
                return workflows.scene(cfg, name, prompt, width=720, height=1280)

            meta = {"tool": "generate_video" if clip else "generate_image", "title": job["title"],
                    "ai_generated": True, "draft": True, "engine": "LTX" if clip else PHOTO_MODELS[engine]}
        elif job["kind"] == "image":
            w, h = {"square": (1024, 1024), "tall": (768, 1344), "wide": (1344, 768)}.get(o["shape"], (1024, 1024))
            lora = ""
            if o["product"]:
                lora, prompt = train.lora_file(o["product"]), train.name_of(o["product"]) + ", " + prompt
            graph = workflows.image(cfg, prompt, "fast", w, h, lora=lora)
            meta = {"tool": "generate_image", **({"product": o["product"]} if o["product"] else {})}
        else:
            graph = workflows.music(cfg, prompt, o["seconds"], lyrics=o["lyrics"])
            meta = {"tool": "generate_music", "tags": prompt, **({"lyrics": o["lyrics"]} if o["lyrics"] else {})}
        with self._turn(job, 2, f"Making a {job['kind']}: {job['title']}"):
            saved = media.generate(cfg, ws, graph, prompt, meta=meta)
        return [{"file": os.path.basename(r), "poster": "", "hook": "", "seconds": 0, "review": ""} for r in saved]

    def _voiceover(self, job: dict, cfg: dict, ws: str) -> list[dict]:
        from .. import ads, media
        from ..hardlines import check
        check(job["prompt"])
        tools = ads.setup(cfg)
        if not tools or not tools.get("ming_tts"):
            raise StudioError("local Phonon voices are unavailable")
        speaker = job["opts"]["speaker"]
        lines = [line.strip() for line in job["prompt"].splitlines() if line.strip()]
        rel = os.path.join("media", job["id"] + "-voice.wav")
        with self._turn(job, 2, "Recording a voiceover"), tempfile.TemporaryDirectory() as tmp:
            wav = os.path.join(tmp, "voice.wav")
            spans = ads.speak(dict(tools, voice_engine="phonon", voice_ref=None), lines, wav, speaker)
            with open(wav, "rb") as src:
                data = src.read()
            if not data.startswith(b"RIFF") or not spans:
                raise StudioError("voiceover did not produce audio")
            os.makedirs(os.path.join(ws, "media"), exist_ok=True)
            with open(os.path.join(ws, rel), "xb") as dest:
                dest.write(data)
            media.write_meta(ws, rel, {"tool": "voiceover", "title": job["title"], "speaker": speaker,
                                       "ai_generated": True, "draft": True, "lines": lines, "spans": spans})
        return [{"file": os.path.basename(rel), "poster": "", "hook": speaker, "seconds": spans[-1][1]}]

    def _make_game(self, job: dict) -> list[dict]:
        """The coding model writes it with the godot-games skill (headless, in <workspace>/games/<job id>/game);
        then this checks it, runs its bot and exports the web build, sending errors back to the model once."""
        if not shutil.which(GODOT):                      # said first: the model wrote for an hour before anybody looked (12-31)
            raise StudioError(f"games need Godot 4 (godotengine.org, free): put it at {GODOT}, or name it in VAULTONE_GODOT")
        d = os.path.join(self.workspace_of(job["to"]), "games", job["id"])
        game = os.path.join(d, "game")
        os.makedirs(d, exist_ok=True)
        note = self._agent(d, "Load the godot-games skill and follow it to make this game in the folder 'game' here: "
                           + job["prompt"] + "\nEnd with two lines: the game's name, and how to play it.")
        for attempt in (1, 2):
            errors = godot_build(game)
            if not errors:
                break
            if attempt == 2:
                raise StudioError("the game still has errors after one fix: " + errors[-600:])
            self._agent(d, "The game in the folder 'game' has these Godot errors. Fix them (read the files first), "
                        "then run the checks from the godot-games skill again:\n" + errors[-3000:])
        return [{"file": "index.html", "poster": "", "hook": note[-600:], "seconds": 0, "review": ""}]


    def _film_folder(self, job: dict) -> str:
        return os.path.join(self.workspace_of(job["to"]), "films", job["id"])

    def _make_film(self, job: dict, cfg: dict, ws: str) -> list[dict]:
        """One step of a film: "stills" (set, cast, a still per shot), "touch" (one still in the owner's words) or "shoot"."""
        import importlib

        from .. import ads, film, media, previz
        for m in (crew, previz, film):
            importlib.reload(m)
        ffmpeg, o, folder = ads.find_ffmpeg(cfg), job["opts"], self._film_folder(job)
        if not ffmpeg or not os.path.isfile(ffmpeg):
            raise StudioError("ffmpeg is not installed")
        if not os.path.isfile(os.path.join(folder, "brief.json")):
            film.Film.begin(folder, o["brief"], o["tall"])
            placement.put(self.home, o["brief"], folder)
            o["replan"] = False

        def say(text):
            job["stage"] = text
            self._save()
        step, title = o.get("step") or "stills", job["title"]
        f = film.Film(folder, cfg, ffmpeg, say)
        if o.get("replan"):
            f.replan(o["brief"])
            o["replan"] = False
            job["plan"] = ""
            self._save()
        keep = lambda name, what: os.path.basename(media.save(ws, f.read(name), f"{what} {title}", os.path.splitext(name)[1],      # noqa: E731
                                                              {"tool": "film", "title": f"{title}: {what}", "ai_generated": True}))
        row = lambda file, **k: {"file": file, "poster": "", "hook": "", "review": "", "seconds": 0, **k}                          # noqa: E731
        f.mock()
        f.settle()
        f.plan()
        if not job.get("plan"):
            job["plan"] = keep("plan.mp4", "3D plan")
            if f.has("set.mp4"):
                job["set"] = keep("set.mp4", "the set from outside")
            for v in job["videos"]:                      # the stills there are: which of them still show the plan
                if type(v.get("shot")) is int:
                    v.update(redraw=not f.has(f"still{v['shot'] + 1}.png"), mock=keep(f"mock{v['shot'] + 1}.mp4", f"mock-up {v['shot'] + 1}"))
            self._save()
        if step == "plan":
            return job["videos"]
        with self._turn(job, 6, f"Filming: {title}"):
            try:
                if step == "touch":
                    f.touch(o["shot"], o["note"])
                    out = [dict(v) for v in job["videos"]]
                    next(v for v in out if v["shot"] == o["shot"]).update(file=keep(f"still{o['shot'] + 1}.png", f"shot {o['shot'] + 1}"), review="")
                    return out
                notes = {}
                if step == "stills" or not all(f.has(f"still{i + 1}.png") for i in f.cuts()):
                    if (name := o["brief"].get("product")) and placement.load(self.home, name) and not os.path.isfile(os.path.join(placement.folder(self.home, name), "sheet.png")):
                        say("The product's sheet")
                        placement.sheet(self.home, name, f.run, f.c.upload)
                        placement.put(self.home, o["brief"], folder)
                    f.cast()
                    f.place()
                    notes = f.stills()
                if step == "stills":
                    return [row(keep(f"still{i + 1}.png", f"shot {i + 1}"), hook=s["action"][:200], review=notes.get(i, ""), shot=i, mock=keep(f"mock{i + 1}.mp4", f"mock-up {i + 1}"))
                            for i, s in enumerate(f.b["shots"]) if i in f.cuts()]
                f.shoot()
            finally:
                f.close()
        job["opts"]["filmed"] = True
        return [row(keep("film.mp4", "film"), review="; ".join(f"shot {i + 1}: {t}" for i, t in f.notes.items()), poster=next((v["file"] for v in job["videos"]), ""), seconds=sum(s["seconds"] for s in f.b["shots"])),
                *([row(keep("film-nomusic.mp4", "film without music"), hook="Without music: add a song inside the app you post in", seconds=sum(s["seconds"] for s in f.b["shots"]))]
                  if f.has("film-nomusic.mp4") else [])]

    def plan_edit(self, form: dict) -> dict:
        """The 3D plan as the owner moved it, checked by the crew. For a film in the queue `save` keeps it and builds the mock-ups again; a plan that is not
        a film yet stays in the app. `notes` is what the editor would say about it."""
        new, job = form.get("brief"), None
        if not isinstance(new, dict):
            raise StudioError("there is no plan to check")
        with self._lock:
            if form.get("job"):
                job = self._job(str(form["job"]))
                if job.get("kind") != "film" or job["opts"].get("filmed"):
                    raise StudioError("this film is finished")
            try:
                b = crew.moved(job["opts"]["brief"] if job else crew.read(json.dumps(new)), new)
            except ValueError as e:
                raise StudioError(f"this plan can't be filmed: {e}") from None
            if job and form.get("save") is True:
                if job["status"] == "running":
                    raise StudioError("this film is being made right now. Your changes are kept here; save them when it is done")
                job["opts"].update(brief=b, replan=True)
                if job["status"] != "queued":            # one that waits its turn builds the new plan when it comes to it
                    job["opts"]["step"] = "plan"
                    job.update(status="queued", error="", stage="")
                self._save()
        self._wake.set()
        return {"brief": b, "notes": crew.check(b)}

    def again(self, form: dict) -> dict:
        """A failed job once more, with the same words and files. An edit goes on where it stopped: its finished steps are in its folder."""
        with self._lock:
            job = self._job(str(form.get("job") or ""))
            if job["status"] != "error":
                raise StudioError("only a job that failed can be tried again")
            job.update(status="queued", error="", stage="")
            self._save()
        self._wake.set()
        return job

    def film_step(self, form: dict) -> dict:
        """What comes next for a film whose stills are there: change one still, or film them all."""
        with self._lock:
            job = self._job(str(form.get("job") or ""))
            if job.get("kind") != "film" or job["status"] not in ("done", "error"):
                raise StudioError("this film is still being made")
            step = form.get("step")
            if step == "touch":
                note, shot = " ".join(str(form.get("note") or "").split())[:600], form.get("shot")
                if not note:
                    raise StudioError("say what to change")
                if job["opts"].get("filmed") or type(shot) is not int or shot not in [v.get("shot") for v in job["videos"]]:
                    raise StudioError("no such still")
                if any(v.get("redraw") for v in job["videos"] if v.get("shot") == shot):
                    raise StudioError("the plan of this shot changed: draw its still again first")
                job["opts"].update(step="touch", shot=shot, note=note)
            elif step in ("plan", "stills", "shoot"):
                job["opts"]["step"] = step
            else:
                raise StudioError("unknown step")
            job.update(status="queued", error="", stage="")
            self._save()
        self._wake.set()
        return job

    def _make_animation(self, job: dict) -> list[dict]:
        """The coding model draws the whole video in code with the code-video skill, in <workspace>/animations/<job id>."""
        from .. import media, paths
        o, ws = job["opts"], self.workspace_of(job["to"])
        d = os.path.join(ws, "animations", job["id"])
        os.makedirs(d, exist_ok=True)
        size = "1080x1920" if o["tall"] else "1920x1080"
        like = ""
        if o.get("like"):                                # "in the same style as that one": told only the kind of style, the look of the video that was sent was lost (12-30)
            shots = sorted(glob.glob(os.path.join(glob.escape(os.path.join(self.home, "studio", o["like"] + "-reel")), "shots", "shot_*_last.jpg")))
            os.makedirs(os.path.join(d, "reference"), exist_ok=True)
            for k, p in enumerate(shots[::max(1, -(-len(shots) // 8))], 1):
                shutil.copyfile(p, os.path.join(d, "reference", f"{k}.jpg"))
            clip = os.path.join(self.home, "studio", o["like"] + "-reel.mp4")
            if shots and os.path.isfile(clip):           # stills don't show how one picture turns into the next
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    subprocess.run([paths.find_ffmpeg(media.config(self.home)), "-v", "error", "-y", "-t", "40", "-i", clip, "-vf", "fps=4,scale=240:-2,tile=8x5",
                                    os.path.join(d, "reference", "motion_%d.jpg")], capture_output=True, timeout=120)
            like = ("The client wants the LOOK of the video whose pictures are in reference/ (view_image every one before you choose anything): the same colours, contrast, texture, kind and size of letters, "
                    "way of cutting and moving from picture to picture (motion_*.jpg are its frames in order, four a second: copy how things move and change, never leave a picture standing still). Where the style below and these pictures disagree, the pictures win. All pictures and words in ours are new. ") if shots else ""
        note = self._agent(d, "Load the code-video skill, then its references/styles.md, and follow both. Make a complete animated video, "
                           f"about {o['seconds']} seconds, {size}, 30 fps, saved as out.mp4 in this folder. Everything is drawn in code: no photos, "
                           "no stock, no video model. " + like + ("Style: the toy town: read references/formats.md and make it with scripts/toytown.py; scripts/toyroad.example.json shows a whole film with vehicles. Fix every STORY: and VOICE: line it prints. " if o["style"].startswith("toy town")
                              else "Style: a low-poly host show: read scripts/hostshow.example.json and make it with scripts/toytown.py. " if o["style"].startswith("low-poly host")
                              else "Style: motion poster: python scripts/scene.py take film-poster, and rewrite its film-poster.data.js. Here photos ARE wanted: make them with generate_image as the style table says. " if o["style"] == "motion poster"
                              else f"Style: {o['style']}. " if o["style"] else "Choose the style that suits the idea best. ")
                           + ("Record the narration first with generate_voice (find_tools, studio) and hang every scene on its times; the film ends about 2 seconds after the last word, however long that is. " if o["voice"]
                              else "No narrator; sound effects and music only. ")
                           + "Real sounds with generate_sound, each on its frame. "
                           + "Look at the contact sheet as a stranger would and improve it at least twice before the final render.\n\nThe idea: " + job["prompt"])
        made = os.path.join(d, "out.mp4")
        if not os.path.isfile(made) or os.path.getsize(made) < 20_000:
            raise StudioError("the coding agent finished without a video: " + note[-400:])
        with open(made, "rb") as f:
            rel = media.save(ws, f.read(), job["title"], ".mp4", {"tool": "animation", "title": job["title"], "style": o["style"], "ai_generated": True})
        shutil.rmtree(os.path.join(d, "frames"), ignore_errors=True)
        return [{"file": os.path.basename(rel), "poster": "", "hook": note[-600:], "seconds": o["seconds"], "review": ""}]

    def _product(self, form: dict) -> dict | None:
        name = str(form.get("product") or "")
        p = placement.load(self.home, name) if name else None
        if name and not p:
            raise StudioError("unknown product")
        return p

    def _planned(self, question: str, product: dict | None, shape: bool = True) -> dict:
        """The crew's plan; with a product, one that has it in the set (asked a second time when it was left out)."""
        if not product:
            return crew.plan(self._plan, question, shape=shape)
        question += placement.asked(product)
        try:
            return placement.bind(crew.plan(self._plan, question, shape=shape), product)
        except ValueError:
            return placement.bind(crew.plan(self._plan, question, shape=shape), product)

    def brief(self, form: dict) -> dict:
        """The film crew's plan for a plain idea, to read and change before anything is made."""
        idea = str(form.get("idea") or "").strip()[:3000]
        if not idea:
            raise StudioError("tell the idea")
        medium = str(form.get("medium") or "")
        if medium and medium not in crew.MEDIA:
            raise StudioError("unknown medium")
        try:
            shots = max(1, min(int(form.get("shots") or 4), 8))
        except (TypeError, ValueError, OverflowError):
            raise StudioError("invalid number of shots") from None
        try:
            b = crew.staged(self._planned(crew.ask(idea, medium, shots), self._product(form)))
        except ValueError as e:
            raise StudioError(f"the crew's plan was not usable ({e}); try again") from None
        return {"brief": b, "sheet": crew.sheet(b)}

    def _coder(self) -> str | None:
        """The coding model, or the usual one where there is no such name: on a new install every game and animation failed at it (12-31)."""
        from ..models import Registry
        return GAME_MODEL if GAME_MODEL in Registry.load(os.path.join(self.home, "models.yaml")).models else None

    def _agent(self, workspace: str, task: str) -> str:
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-m", "harness", "--home", self.home, "--workspace", workspace, "run",
                            *(["--model", model] if (model := self._coder()) else []), "--yes", "--step-cap", "150", "--json", task],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6 * 3600,
                           env={**os.environ, "VAULTONE_GPU_SOON": "1"})          # asked for in the app: before the agents on a schedule
        try:
            return json.loads(r.stdout.strip().splitlines()[-1]).get("text", "")
        except (ValueError, IndexError):
            raise StudioError("the coding agent did not finish: " + (r.stderr or r.stdout or "")[-400:]) from None

    def game_file(self, jid: str, rel: str) -> tuple[str, str]:
        import mimetypes
        job = self._job(jid)
        if job.get("kind") != "game":
            raise StudioError("not a game")
        root = os.path.realpath(os.path.join(self.workspace_of(job["to"]), "games", jid, "game", "build"))
        p = os.path.realpath(os.path.join(root, rel))
        if not p.startswith(root + os.sep) or not os.path.isfile(p):
            raise StudioError("no such file")
        ctype = {".wasm": "application/wasm", ".pck": "application/octet-stream", ".js": "text/javascript",
                 ".html": "text/html; charset=utf-8"}.get(os.path.splitext(p)[1].lower())
        return p, ctype or mimetypes.guess_type(p)[0] or "application/octet-stream"

    def _job(self, jid: str) -> dict:
        j = next((j for j in self.jobs if j["id"] == jid), None)
        if j is None:
            raise StudioError("no such job")
        return j

    # ── drafting ─────────────────────────────────────────────────────────────
    def draft(self, form: dict) -> dict:
        photos = _photos(form)
        if not photos:
            raise StudioError("add a product photo first")
        ws = self.workspace_of(form.get("to") or "")
        book = "\n\n".join(_read(os.path.join(ws, p))[:9000] for p in PLAYBOOK)
        style = STYLES.get(form.get("style") or "auto", STYLES["auto"])
        if (form.get("style") or "auto") == "auto":
            style += "\nTypes:\n" + "\n".join(f"- {k}: {v}" for k, v in STYLES.items() if k != "auto")
        text = self._ask(DRAFT.format(playbook=book or "(none)", title=form.get("title") or "?",
                                      price=form.get("price") or "?", about=form.get("about") or "-",
                                      idea=str(form.get("idea") or "-")[:600], style=style,
                                      look=prompting.look(form.get("look"))["about"],
                                      hook_types=HOOK_TYPES, craft=craft()), photos[:1])
        out = _parse_draft(text)
        if form.get("_page"):                       # what was read off a pasted product page, for the form
            out = {**out, "title": form["title"], "about": form["about"], "price": form.get("price") or ""}
        from ..claims import check
        out["claims"] = check(out["lines"] + out["hooks"] + [out["caption"]],
                              [str(form.get("title") or out.get("title") or ""), str(form.get("about") or out.get("about") or "")]
                              + out["scenes"])
        return out

    def _plan(self, prompt: str) -> str:
        """A long, thought-through answer. Thinking and answer share max_tokens: at high effort in 8,192 tokens 2 plans of 3 were cut off
        in the middle of the set, so the crew thinks at medium effort and has room."""
        if self._ask != self._ask_model:
            return self._ask(prompt, [])                    # a stand-in, in tests
        from ..gpu import model_turn
        from ..models import Registry
        reg = Registry.load(os.path.join(self.home, "models.yaml"))
        client = reg.client(self._coder())
        client.cfg = dataclasses.replace(client.cfg, max_tokens=max(PLAN_TOKENS, client.cfg.max_tokens))
        with model_turn(self.home, timeout=1800, who="Studio", doing="The film crew is planning", owner=True):
            client.activate()
            r = client.complete([{"role": "user", "content": prompt}])
        if r.error:
            raise StudioError(r.error)
        return r.text

    def _ask_model(self, prompt: str, images: list[bytes]) -> str:
        from .. import qa
        from ..gpu import model_turn
        from ..media import see, unload_llms
        with model_turn(self.home, timeout=1800, who="Studio", doing="Writing an ad", owner=True):
            text = see(qa.VLM, prompt, images, side=1024, temperature=0.7, json_mode=True, keep="0")
            unload_llms()
        return text

    # ── making ───────────────────────────────────────────────────────────────
    def submit(self, form: dict) -> dict:
        photos = _photos(form)
        lines = _list(form.get("lines"))
        if not photos:
            raise StudioError("add a product photo first")
        if not lines:
            raise StudioError("write the spoken lines (or press Write it for me)")
        to = form.get("to") or ""
        self.workspace_of(to)                      # unknown agent -> error now, not in the queue
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        os.makedirs(os.path.join(self.home, "studio"), exist_ok=True)
        files = []
        for k, data in enumerate(photos[:3]):
            p = os.path.join(self.home, "studio", f"{jid}-{k + 1}.img")
            Path(p).write_bytes(data)
            files.append(p)
        job = {"id": jid, "status": "queued", "created": time.time(), "to": to, "photos": files,
               "title": str(form.get("title") or "")[:80], "price": str(form.get("price") or "")[:20],
               "cta": str(form.get("cta") or "")[:40], "lines": lines[:8], "hooks": _list(form.get("hooks"))[:4],
               "scenes": _list(form.get("scenes"))[:6], "voice": str(form.get("voice") or "")[:400],
               "music": str(form.get("music") or "")[:300], "caption": str(form.get("caption") or "")[:400],
               "hashtags": _list(form.get("hashtags"))[:8], "source": str(form.get("source") or "")[:500],
               "look": form.get("look") if form.get("look") in prompting.LOOKS else "ugc",
               "videos": [], "error": ""}
        with self._lock:
            self.jobs.append(job)
            self._save()
        self._wake.set()
        return job

    def _turn(self, job: dict, hours: int, doing: str):
        """The GPU for one job. One asked for during a pause is what the owner paused for, so it runs."""
        from .. import gpu
        return gpu.model_turn(self.home, timeout=hours * 3600, who="Studio", doing=doing, soon=True,
                              owner=job["created"] > (gpu.paused(self.home) or float("inf")))

    def _worker(self) -> None:
        def save_status():
            # A locked jobs file killed the only worker. Retry the save alone, outside the queue lock.
            while True:
                try:
                    self._save()
                    return
                except OSError:
                    time.sleep(2)

        while True:
            self._wake.wait(30)
            self._wake.clear()
            while True:
                with self._lock:
                    job = next((j for j in self.jobs if j["status"] == "queued"), None)
                    if job is None:
                        break
                    job.update(status="running", started=time.time())
                save_status()
                try:
                    if job.get("kind") in QUICK_PROMPTS or job.get("kind") == "reel":      # a reel went to the ad maker, which looked for a video nobody had fetched (12-24, 12-30)
                        videos = self._make_quick(job)
                    elif job.get("kind") in ("3d", "train"):
                        videos = (self._make_3d if job["kind"] == "3d" else self._make_train)(job)
                    else:
                        videos = self._make(job)
                        self._post_kit({**job, "videos": videos})   # the kit exists before the app says done
                    with self._lock:
                        job.update(status="done", videos=videos, finished=time.time())
                except Exception as e:             # noqa: BLE001 - a failed ad must not stop the queue
                    with self._lock:
                        job.update(status="error", error=plainly(e)[:500], finished=time.time())
                save_status()

    def _make_ad(self, job: dict) -> list[dict]:
        import importlib

        from .. import ads, lipsync, media, prompting, qa, workflows
        # a fix to the video code reaches the next job without a restart (a restart kills the running one)
        for m in (prompting, workflows, media, qa, lipsync, ads):
            importlib.reload(m)
        cfg = media.config(self.home)
        if cfg is None:
            raise StudioError("ComfyUI is not installed")
        photos = [Path(p).read_bytes() for p in job["photos"]]
        with self._turn(job, 4, f"Making an ad: {job['title']}"):
            r = ads.make_ad(cfg, ads.setup(cfg), self.workspace_of(job["to"]), photos[0], job["lines"],
                            scenes=job["scenes"] or None, hooks=job["hooks"] or None, more_photos=photos[1:],
                            title=job["title"], price=job["price"], cta=job["cta"] or "Follow for more",
                            voice=job["voice"], music=job["music"], source=job["source"],
                            look=job.get("look") or "ugc")
        return [{"file": os.path.basename(v["video"]), "poster": os.path.basename(v["poster"]), "hook": v["hook"],
                 "seconds": v["seconds"], "review": review_notes(r, k)} for k, v in enumerate(r["variants"], 1)]

    def submit_3d(self, form: dict) -> dict:
        """A 3D model (.glb, textured) of the product in the first photo, queued like an ad."""
        photos = _photos(form)
        if not photos:
            raise StudioError("add a product photo (or a product page link) first")
        to = form.get("to") or ""
        self.workspace_of(to)
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        os.makedirs(os.path.join(self.home, "studio"), exist_ok=True)
        p = os.path.join(self.home, "studio", f"{jid}-1.img")
        Path(p).write_bytes(photos[0])
        job = {"id": jid, "kind": "3d", "status": "queued", "created": time.time(), "to": to, "photos": [p],
               "title": str(form.get("title") or "3D model")[:80], "lines": [], "hashtags": [],
               "source": str(form.get("source") or "")[:500], "videos": [], "error": ""}
        with self._lock:
            self.jobs.append(job)
            self._save()
        self._wake.set()
        return job

    def submit_train(self, form: dict) -> dict:
        """Teach the image model this product from its photos (uploads and/or a store or supplier page's gallery)."""
        from .. import productpage, train
        photos = []
        for b in (form.get("images") or [])[:30]:
            try:
                photos.append(base64.b64decode(b, validate=True))
            except (ValueError, TypeError):
                raise StudioError("a photo could not be read") from None
        for u in _list(form.get("image_urls"))[:10]:
            try:
                photos.append(_fetch(u))
            except StudioError:
                try:
                    page = productpage.fetch(u, max_photos=20)
                except Exception as e:  # noqa: BLE001
                    raise StudioError(f"{u[:80]} is neither an image nor a product page we can read ({e})") from None
                photos += page["photos"]
                form["title"] = form.get("title") or page["title"]
        if len(photos) < 4:
            raise StudioError(f"training needs at least 4 photos of the product (8-30 is better); got {len(photos)}")
        title = str(form.get("title") or "")
        name = train.name_of(form.get("name") or " ".join(title.split()[:3]))
        to = form.get("to") or ""
        self.workspace_of(to)
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        d = os.path.join(self.home, "studio", jid)
        os.makedirs(d, exist_ok=True)
        files = []
        for k, data in enumerate(photos[:30]):
            files.append(os.path.join(d, f"{k:02d}.img"))
            Path(files[-1]).write_bytes(data)
        job = {"id": jid, "kind": "train", "status": "queued", "created": time.time(), "to": to, "photos": files,
               "title": title[:80] or name, "name": name, "subject": str(form.get("about") or title)[:300],
               "lines": [], "hashtags": [], "videos": [], "error": ""}
        with self._lock:
            self.jobs.append(job)
            self._save()
        self._wake.set()
        return job

    def _make_train(self, job: dict) -> list[dict]:
        import importlib

        from .. import media, train, workflows
        for m in (media, train, workflows):
            importlib.reload(m)
        cfg = media.config(self.home)
        if cfg is None:
            raise StudioError("ComfyUI is not installed")
        ws = self.workspace_of(job["to"])
        photos = [Path(p).read_bytes() for p in job["photos"]]
        with self._turn(job, 6, f"Learning a product: {job['title']}"):
            media.unload_llms()
            lora = train.train(cfg["comfy_dir"], os.path.join(ws, "training", job["name"]), photos, job["name"],
                               job["subject"])
            out = []
            for scene in ("on a wooden table by a window, soft daylight, phone photo",
                          "held in someone's hands outdoors, natural light, phone photo"):
                prompt = f"{job['name']}, {job['subject']}, {scene}"
                for rel in media.generate(cfg, ws, workflows.image(cfg, prompt, lora=lora), prompt,
                                          meta={"tool": "generate_image", "product": job["name"]}):
                    out.append({"file": os.path.basename(rel), "poster": "", "hook": scene, "seconds": 0, "review": ""})
        return out

    def _make_3d(self, job: dict) -> list[dict]:
        import importlib

        from .. import media, studio3d
        for m in (media, studio3d):
            importlib.reload(m)
        cfg = media.config(self.home)
        if cfg is None:
            raise StudioError("ComfyUI is not installed")
        ws = self.workspace_of(job["to"])
        png = media.as_png(Path(job["photos"][0]).read_bytes())
        meta = {"tool": "generate_3d", "title": job["title"], "source": job.get("source", "")}
        for attempt in (1, 2):    # ComfyUI's VRAM manager sometimes fails a load (IndexError); a second run works
            try:
                with self._turn(job, 2, f"Making a 3D model: {job['title']}"):
                    saved = media.generate(cfg, ws, lambda c: studio3d.graph(c, c.upload(png, "object.png"), None),
                                           "3d " + job["title"], meta=meta)
                break
            except RuntimeError as e:
                if attempt == 2 or "list index out of range" not in str(e):
                    raise
        models = sorted((r for r in saved if r.endswith(".glb")), key=lambda r: -os.path.getsize(os.path.join(ws, r)))
        if not models:
            raise StudioError("the 3D workflow made no .glb file")
        out = []
        for k, rel in enumerate(models):             # the source photo is each model's poster in the grid
            poster = rel[:-4] + ".jpg"
            from PIL import Image
            Image.open(io.BytesIO(png)).convert("RGB").save(os.path.join(ws, poster), "JPEG", quality=88)
            out.append({"file": os.path.basename(rel), "poster": os.path.basename(poster),
                        "hook": "textured" if k == 0 else "shape only", "seconds": 0, "review": ""})
        return out

    def _post_kit(self, job: dict) -> None:
        """A post package per video in drafts/posts/ (playbook/loop.md), for the agent too."""
        ws = self.workspace_of(job["to"])
        os.makedirs(os.path.join(ws, "drafts", "posts"), exist_ok=True)
        tags = " ".join(t if t.startswith("#") else "#" + t for t in job["hashtags"])
        for v in job["videos"]:
            name = v["file"].rsplit(".", 1)[0]
            if v.get("review"):
                with open(os.path.join(ws, "drafts", "posts", name + "-review.md"), "w", encoding="utf-8") as f:
                    f.write("HOLD for visual review. AI-generated draft.\n")
                    f.write("\n".join(f"- {note}" for note in v["review"]) + "\n")
                continue
            with open(os.path.join(ws, "drafts", "posts", name + ".md"), "w", encoding="utf-8") as f:
                f.write(f"video: media/{v['file']}\nhook: {v['hook']}\nplatform: {WHERE}\n"
                        f"caption: {job['caption']}\nhashtags: {tags}\nlink: none yet\nmade in: Studio\n")

    # ── closing the loop ─────────────────────────────────────────────────────
    def posted(self, jid: str, file: str, platform: str, url: str) -> dict:
        if not url.startswith("https://"):
            raise StudioError("paste the post's https:// link")
        with self._lock:
            job = self._job(jid)
            v = next((v for v in job["videos"] if v["file"] == file), None)
            if v is None:
                raise StudioError("no such video in this job")
            v.setdefault("posts", []).append({"platform": platform[:30], "url": url[:500], "at": time.time()})
            self._save()
        path = os.path.join(self.workspace_of(job["to"]), RESULTS)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new = not os.path.isfile(path)
        with open(path, "a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, RESULT_COLS)
            if new:
                w.writeheader()
            w.writerow({"date": time.strftime("%Y-%m-%d %H:%M"), "platform": platform[:30], "product": job["title"],
                        "hook": v["hook"], "video": "media/" + file, "url": url[:500], "notes": "posted from Studio"})
        return {"ok": True}


def _list(v) -> list[str]:
    items = v.splitlines() if isinstance(v, str) else (v if isinstance(v, list) else [])
    return [str(x).strip() for x in items if str(x).strip()]


def _read(path: str) -> str:
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""


def _photos(form: dict) -> list[bytes]:
    out = []
    for b in (form.get("images") or [])[:3]:
        try:
            out.append(base64.b64decode(b, validate=True))
        except (ValueError, TypeError):
            raise StudioError("a photo could not be read") from None
    for u in _list(form.get("image_urls"))[:3 - len(out)]:
        if len(out) >= 3:
            break
        try:
            out.append(_fetch(u))
        except StudioError:
            out += _from_page(u, form)[:3 - len(out)]     # a product page: its own photos, name and description
    return out


GAME_MODEL = os.environ.get("VAULTONE_GAME_MODEL", "stack-code")
GODOT = os.environ.get("VAULTONE_GODOT") or os.path.join(
    AI_DIR, "godot",
    "Godot_v4.8-stable_win64_console.exe" if os.name == "nt" else "godot")
WEB_PRESET = ('[preset.0]\n\nname="Web"\nplatform="Web"\nrunnable=true\nexport_filter="all_resources"\n'
              'include_filter=""\nexclude_filter=""\nexport_path="build/index.html"\n\n[preset.0.options]\n\n'
              'variant/thread_support=false\n')


def godot_build(game: str, run=None) -> str:
    """Import, a bot run, and a web export of a Godot project. Returns the error lines ('' when it built)."""
    import subprocess
    run = run or subprocess.run
    if not os.path.isfile(os.path.join(game, "project.godot")):
        return "there is no game/project.godot"
    if not os.path.isfile(os.path.join(game, "export_presets.cfg")):
        Path(os.path.join(game, "export_presets.cfg")).write_text(WEB_PRESET, encoding="utf-8")
    os.makedirs(os.path.join(game, "build"), exist_ok=True)
    out = []
    for args, limit in ((["--import"], 300), (["--quit-after", "3000", "--", "--bot"], 180),
                        (["--export-release", "Web", "build/index.html"], 600)):
        try:
            r = run([GODOT, "--headless", "--path", game, *args], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=limit)
            text = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            text = f"ERROR: godot {' '.join(args)} did not finish in {limit} s (does the game quit when the bot is done?)"
        out += [ln for ln in text.splitlines() if ("ERROR" in ln or "SCRIPT ERROR" in ln or "Parse Error" in ln)
                and "include_filter" not in ln and "exclude_filter" not in ln]
    if not os.path.isfile(os.path.join(game, "build", "index.html")):
        out.append("ERROR: the web export made no build/index.html")
    return "\n".join(dict.fromkeys(out))
SUPPLIERS = ("alibaba.", "aliexpress.", "1688.com", "temu.", "dhgate.", "made-in-china.")


def _from_page(url: str, form: dict) -> list[bytes]:
    """A store or supplier page pasted as the photo: use its gallery, and fill in an empty product name and
    description (a supplier's price is wholesale, so it never becomes the ad's price)."""
    from .. import productpage
    try:
        page = productpage.fetch(url)
    except Exception as e:  # noqa: BLE001
        raise StudioError(f"{url[:80]} is neither an image nor a product page we can read ({e})") from None
    form["title"] = form.get("title") or page["title"]
    form["about"] = form.get("about") or page["description"]
    if not any(s in url for s in SUPPLIERS) and page["price"]:
        form["price"] = form.get("price") or page["price"]
    form["source"] = form.get("source") or url
    form["_page"] = {k: page[k] for k in ("title", "price", "description")}
    return page["photos"]


def _fetch(url: str) -> bytes:
    from .. import web
    if not url.startswith(("http://", "https://")):
        raise StudioError(f"not a link: {url[:80]}")
    with httpx.Client(timeout=30, headers={"User-Agent": web.UA}, follow_redirects=False) as h:
        r = web._get(h, url)                       # the same public-address checks as web_fetch
    if r.status_code >= 400 or not r.headers.get("content-type", "").startswith("image/"):
        raise StudioError(f"{url[:80]} is not an image (HTTP {r.status_code})")
    return r.content


def _placed(scenes: list, setting: str) -> list:
    """Every shot told where and when: the drafter left it out of close-ups and test R's shot 2 was drawn in a
    busy daytime car park instead of the dark dawn driveway of shots 1 and 4."""
    setting = setting.strip().rstrip(".")
    if not setting:
        return scenes
    out = []
    for s in scenes:
        head, sep, rest = s.partition(" | ")
        out.append(s if setting.lower() in s.lower() else f"{head.rstrip('. ')}, {setting}{sep}{rest}")
    return out


def _parse_draft(text: str) -> dict:
    import re
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    if not isinstance(d, dict) or not _list(d.get("lines")):
        raise StudioError("the model's draft could not be read; try again")
    extra = {k: str(d[k]) for k in ("title", "style") if d.get(k)}   # only when the model filled them
    return {**extra, "lines": _list(d.get("lines"))[:6], "hooks": _list(d.get("hooks"))[:5],
            "scenes": _placed(_list(d.get("scenes"))[:6], str(d.get("setting") or "")), "voice": str(d.get("voice") or ""),
            "music": str(d.get("music") or ""), "caption": str(d.get("caption") or ""),
            "hashtags": [t.replace(" ", "") for t in _list(d.get("hashtags"))[:6]]}
