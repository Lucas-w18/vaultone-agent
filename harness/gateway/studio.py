"""Studio: make an ad from the phone.

Product photos in, a drafted script (vision model + the ads playbook) to edit,
then make_ad in a background queue. Each finished ad gets a post kit: caption,
hashtags, where and when to post. "I posted it" adds a row to the results log
that the income agent learns from."""
from __future__ import annotations

import base64
import csv
import json
import os
import threading
import time
import uuid

import httpx

from .. import prompting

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
    body = split_frontmatter(open(path, encoding="utf-8").read())[1]
    return body[body.index("How a scroll-stopping ad is built"):]


class StudioError(Exception):
    pass


class Studio:
    def __init__(self, home: str, workspace_of, *, make=None, ask=None):
        self.home, self.workspace_of = home, workspace_of
        self.path = os.path.join(home, "studio-jobs.json")
        self._make, self._ask = make or self._make_ad, ask or self._ask_model
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self.jobs = self._load()
        for j in self.jobs:                        # a restart interrupts what was running; the queue waits on
            if j["status"] == "running":
                j.update(status="error", error="the gateway restarted; press Make again")
        self._save()                               # on disk too: anything reading the file saw "running" forever
        threading.Thread(target=self._worker, daemon=True, name="studio").start()

    # ── persistence ──────────────────────────────────────────────────────────
    def _load(self) -> list[dict]:
        try:
            return json.load(open(self.path, encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        json.dump(self.jobs[-50:], open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def list(self) -> dict:
        with self._lock:
            return {"jobs": list(reversed(self.jobs[-30:])), "where": WHERE}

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
        return _parse_draft(text)

    def _ask_model(self, prompt: str, images: list[bytes]) -> str:
        from .. import qa
        from ..gpu import model_turn
        from ..media import see, unload_llms
        with model_turn(self.home, timeout=1800):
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
            open(p, "wb").write(data)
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

    def _worker(self) -> None:
        while True:
            self._wake.wait(30)
            self._wake.clear()
            while True:
                with self._lock:
                    job = next((j for j in self.jobs if j["status"] == "queued"), None)
                    if job is None:
                        break
                    job.update(status="running", started=time.time())
                    self._save()
                try:
                    videos = self._make(job)
                    self._post_kit({**job, "videos": videos})   # the kit exists before the app says done
                    with self._lock:
                        job.update(status="done", videos=videos, finished=time.time())
                except Exception as e:             # noqa: BLE001 - a failed ad must not stop the queue
                    with self._lock:
                        job.update(status="error", error=f"{type(e).__name__}: {e}"[:500], finished=time.time())
                with self._lock:
                    self._save()

    def _make_ad(self, job: dict) -> list[dict]:
        import importlib
        from .. import ads, lipsync, media, prompting, qa, workflows
        from ..gpu import model_turn
        # a fix to the video code reaches the next job without a restart (a restart kills the running one)
        for m in (prompting, workflows, media, qa, lipsync, ads):
            importlib.reload(m)
        cfg = media.config(self.home)
        if cfg is None:
            raise StudioError("ComfyUI is not installed")
        photos = [open(p, "rb").read() for p in job["photos"]]
        with model_turn(self.home, timeout=4 * 3600):     # after any agent turn that holds the GPU
            r = ads.make_ad(cfg, ads.setup(cfg), self.workspace_of(job["to"]), photos[0], job["lines"],
                            scenes=job["scenes"] or None, hooks=job["hooks"] or None, more_photos=photos[1:],
                            title=job["title"], price=job["price"], cta=job["cta"] or "Follow for more",
                            voice=job["voice"], music=job["music"], source=job["source"],
                            look=job.get("look") or "ugc")
        return [{"file": os.path.basename(v["video"]), "poster": os.path.basename(v["poster"]), "hook": v["hook"],
                 "seconds": v["seconds"]} for v in r["variants"]]

    def _post_kit(self, job: dict) -> None:
        """A post package per video in drafts/posts/ (playbook/loop.md), for the agent too."""
        ws = self.workspace_of(job["to"])
        os.makedirs(os.path.join(ws, "drafts", "posts"), exist_ok=True)
        tags = " ".join(t if t.startswith("#") else "#" + t for t in job["hashtags"])
        for k, v in enumerate(job["videos"]):
            name = v["file"].rsplit(".", 1)[0]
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
        out.append(_fetch(u))
    return out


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
