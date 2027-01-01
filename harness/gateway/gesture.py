"""Quick brief: steer one agent with earbuds, no screen and no speaking.

The phone plays one line at a time and sends back a yes (two pinches) or a no (three). Everything else lives here:
what is waiting for the owner, the captain (an ordinary agent, <home>/agents/captain.md) that finds out and suggests,
and the talk itself, so that it can be tested without a phone.

One pinch turns it on and one turns it off. On, it says what needs the owner; with nothing to decide, a short brief,
and it turns itself off.

One thing:       "Should I do this?"  yes: done.  no: "Want other options?"
Several things:  all of them first, then one by one, each a yes or no.

Nothing runs while it is asleep, and the captain only thinks after a yes. What a pinch may never do is in SCREEN.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

from .. import board, digest, gpu, inbox
from ..init import TEMPLATES_DIR

AGENT = "captain"
KEYS = "Two, yes. Three, no."
MAX_SAY, MAX_CHOICE, MAX_CHOICES = 260, 90, 4
KEEP = 1800                        # seconds an unanswered suggestion is still worth asking again
STILL = 20.0                       # seconds of thinking before a word that it still is
VOICES = 120                       # spoken lines kept on disk
# An approval about these is never given by a pinch: it reads the reason and leaves it for the screen.
SCREEN = re.compile(r"\b(buy|pay\w*|purchas\w*|order\w*|spend\w*|money|price|publish\w*|post\w*|upload\w*|delet\w*|remov\w*|rm|del|rmdir|unlink|"
                    r"format|drop|push|force|send\w*|mail|token|password|secret\w*|key|install\w*|sudo|admin\w*)\b", re.I)


def short(text: str, limit: int = MAX_SAY) -> str:
    """Fit for the ear: no marks, links or paths, cut at a sentence."""
    text = re.sub(r"https?://\S+", "a link", str(text or ""))
    text = re.sub(r"[*#`_>|{}\[\]]+", " ", text)
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0].rstrip(",;:") + "."


def card(text: str) -> dict:
    """{"say", "options"} out of the captain's answer, whatever it wrote around it."""
    for start in reversed([m.start() for m in re.finditer(r"\{", text or "")]):
        try:
            d, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(d, dict) and str(d.get("say") or "").strip():
            raw = d.get("options") if isinstance(d.get("options"), list) else []
            options = list(dict.fromkeys(o for o in (short(x, MAX_CHOICE).rstrip(".?") for x in raw if isinstance(x, str)) if o))
            say = short(d["say"])
            if options:                              # the choices are the question: one asked before them is heard twice
                say = " ".join(p for p in re.split(r"(?<=[.!?])\s+", say) if not p.endswith("?")) or say
            return {"say": say, "options": options[:MAX_CHOICES]}
    return {"say": short(text) or "I have no answer to that.", "options": []}


def _end(text: str) -> str:
    return text if text[-1:] in ".?!" else text + "."


class Voice:
    """The local voice, kept loaded while the quick brief is awake: a line takes about a second."""
    def __init__(self, home: str):
        self.dir, self.home = os.path.join(home, "gesture"), home
        self.lock, self.worker, self.tools = threading.Lock(), None, None

    def path(self, key: str) -> str:
        return os.path.join(self.dir, key + ".wav")

    def key(self, text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()[:24]

    def speak(self, text: str) -> str | None:
        """The key of the spoken line, or None: then the phone reads it with its own voice."""
        key = self.key(text)
        with self.lock:
            if os.path.isfile(self.path(key)):
                os.utime(self.path(key))
                return key
            os.makedirs(self.dir, exist_ok=True)
            tmp = self.path("new")
            try:
                self._make(text, tmp)
                os.replace(tmp, self.path(key))
            except Exception:  # no voice on this PC, or it broke: the words still arrive
                self._stop()
                with contextlib.suppress(OSError):
                    os.remove(tmp)
                return None
            old = sorted((e.path for e in os.scandir(self.dir) if e.name.endswith(".wav")), key=os.path.getmtime)
            for p in old[:-VOICES]:
                with contextlib.suppress(OSError):  # Windows may still be serving it to the phone.
                    os.remove(p)
            return key

    def _make(self, text: str, out: str) -> None:
        from .. import ads, media
        if self.tools is None:
            self.tools = ads.setup(media.config(self.home)) or {}
        if not self.tools:
            raise RuntimeError("no voice installed")
        if not (self.tools.get("ming_tts") and self.tools.get("voice_engine") == "phonon"):
            ads.speak(self.tools, [text], out)
            return
        if self.worker is None or self.worker.poll() is not None:
            py, _model, code, _whisper = self.tools["ming_tts"]
            self.worker = subprocess.Popen(
                [py, "-I", os.path.join(os.path.dirname(os.path.dirname(__file__)), "tts_live.py"), code], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        worker = self.worker
        guard = threading.Timer(40, worker.kill)       # a stuck voice must not hold the talk
        guard.start()
        try:
            worker.stdin.write(json.dumps({"text": text, "out": os.path.abspath(out), "voice": "Zoey"}) + "\n")
            worker.stdin.flush()
            if worker.stdout.readline().strip() != "ok":
                raise RuntimeError("the voice did not answer")
        finally:
            guard.cancel()

    def _stop(self) -> None:
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.kill()

    def rest(self, now: bool = False) -> None:
        """`now`: the app closes, and a line being spoken is cut off. Waiting for it kept the app closed for half a minute (12-31)."""
        with contextlib.nullcontext() if now else self.lock:
            self._stop()


class Gesture:
    """The talk. `now` is the line in the owner's ear; a press counts only for that line."""
    def __init__(self, gw):
        self.gw, self.voice = gw, Voice(gw.project.home)
        self.lock = threading.RLock()
        self.n, self.now, self.live = 0, {"id": 0, "say": "", "state": "asleep"}, None
        self.item: dict = {}
        self.at, self.step, self.thinking, self.told, self.since = 0, "asleep", False, set(), 0.0
        self.result: dict | None = None

    # ── what the phone calls ─────────────────────────────────────────────────
    def call(self, form: dict) -> dict:
        """form: {do: wake | yes | no | look | sleep, id: the line it answers}."""
        do = form.get("do")
        with self.lock:
            if do == "wake":
                self._wake()
            elif do == "sleep":
                self._keep()
                self._sleep("")
            elif do in ("yes", "no"):
                if form.get("id") == self.now["id"] and self.now["state"] == "ask":     # a late or double press answers nothing
                    getattr(self, "_" + self.step)(do == "yes")
            elif do == "look":
                self._look()
            else:
                raise ValueError("unknown action")
            now = dict(self.now)
        now["voice"] = self.voice.speak(now["say"]) if now["say"] and form.get("have") != now["id"] else None
        if now["state"] == "asleep":
            threading.Thread(target=self.voice.rest, daemon=True).start()
        return now

    def _tell(self, say: str, state: str, step: str = "", keys: str = "") -> None:
        self.n += 1
        self.step = step
        self.now = {"id": self.n, "say": say, "state": state, "keys": keys}

    def _ask(self, say: str, step: str, keys: str = KEYS) -> None:
        self._tell(f"{_end(say)} {keys}", "ask", step, keys)

    def _sleep(self, say: str) -> None:
        self.item = {}
        self._tell(say, "asleep", "asleep")

    def _keep(self) -> None:
        if self.item.get("kind") == "captain" and self.now["state"] == "ask":      # turned off over a question: asked again
            self.result = self.item

    def _wake(self) -> None:
        self._keep()
        if self.result and time.monotonic() - self.result["at"] > KEEP:
            self.result = None
        self.told, self.item = set(), {}
        if not self.thinking and not self.result:   # a thought it went to sleep over is still wanted; otherwise start fresh
            self.live = None
        self._next("On.", look=True)

    # ── what is waiting ──────────────────────────────────────────────────────
    def _approval(self) -> dict | None:
        with self.gw._lock:
            p = next((p for p in self.gw._pending.values() if p.id not in self.told), None)
            return {"kind": "approval", "id": p.id, **p.action} if p else None

    def _question(self) -> dict | None:
        m = next((m for m in inbox.unread(self.gw.project.home, inbox.YOU) if m.get("options") and m["id"] not in self.told), None)
        return {"kind": "question", "id": m["id"], "say": f"{m['from']} asks: {short(m['text'], 220)}", "options": m["options"]} if m else None

    def _next(self, first: str = "", look: bool = False) -> None:
        """The next thing that needs the owner. With nothing waiting, `look`: the captain looks around; else it turns off."""
        item = self._approval()
        if item:
            return self._offer_approval(item, first, look)
        item = self._question()
        if item:
            self.told.add(item["id"])
            return self._offer(item, first)
        if self.result:
            item, self.result = self.result, None
            return self._offer(item, first)
        if self.thinking:
            return self._tell(f"{first} {'One moment.' if look else 'I am still on the last thing.'}".strip(), "think", "think")
        if not look:
            return self._sleep(f"{first} That was all.".strip())
        return self._think("They just switched you on. If something really needs their decision or direction now, say it with the choices. If not, "
                           "give a quick brief with no options: what got done, what is running, what is stuck, 40 words at most.",
                           f"{first} One moment.".strip())

    def _offer_approval(self, a: dict, first: str = "", look: bool = False) -> None:
        self.told.add(a["id"])
        self.item = a
        what = " ".join(str(v) for v in (a.get("arguments") or {}).values() if isinstance(v, str | int))
        say = f"{first} An agent wants to use {a['tool'].replace('_', ' ')}. {short(a.get('reason'), 140)}".strip()
        if SCREEN.search(f"{a['tool'].replace('_', ' ')} {what} {a.get('reason')}") or len(what) > 160:
            self.item = {}
            return self._next(f"{_end(say)} That one needs your screen, it waits in the app.", look)
        return self._ask(f"{_end(say)} It says: {short(what, 160) or 'no details'}. Allow it?", "allow")

    # ── the steps: each gets the owner's yes or no ───────────────────────────
    def _offer(self, item: dict, first: str = "") -> None:
        self.item, self.at = item, 0
        say, options = f"{first} {_end(item['say'])}".strip(), item["options"]
        if not options:
            return self._sleep(say)                  # nothing to decide: that was the brief
        if len(options) == 1:
            return self._ask(f"{say} Should I {options[0][:1].lower() + options[0][1:]}?", "pick")
        every = " ".join(_end(("Or: " if i == len(options) - 1 else "") + o) for i, o in enumerate(options))
        return self._ask(f"{say} You can choose. {every} One by one now. {options[0]}?", "pick")

    def _pick(self, yes: bool) -> None:
        options = self.item["options"]
        if yes:
            return self._chosen(options[self.at])
        self.at += 1
        if self.at < len(options):
            return self._ask(f"{options[self.at]}?", "pick")
        if self.item["kind"] == "question":          # the asking agent fixed its answers
            return self._next("None of those. The question stays in the app.")
        return self._ask("Want other options?", "more")

    def _more(self, yes: bool) -> None:
        if yes:
            return self._think("They want none of these: " + "; ".join(self.item["options"]) + ". Offer up to four clearly different ones.",
                               "OK, let me think of others.")
        return self._sleep("OK.")

    def _allow(self, yes: bool) -> None:
        if yes:                                      # the sure gesture is the other one, so a habit can't allow it
            return self._ask("Sure? This time three pinches allow it, two stop it", "sure", "Two, stop. Three, allow.")
        return self._resolve(False)

    def _sure(self, yes: bool) -> None:
        self._resolve(not yes)

    def _resolve(self, ok: bool) -> None:
        from .core import GatewayError
        try:
            self.gw.resolve(self.item["id"], ok)
            said = "Allowed." if ok else "Stopped."
        except GatewayError:
            said = "That was already answered, or it took too long."
        self._next(said)

    def _chosen(self, choice: str) -> None:
        if self.item["kind"] == "question":
            from .core import GatewayError
            try:
                n = self.item["options"].index(choice)
                self.gw.answer_message(self.item["id"], {"option": n, "wake": True})
                return self._next("Passed on.")
            except GatewayError:
                return self._next("That question was already answered.")
        return self._think(f"They chose: {choice}. Do it now. Then say what happened and what you suggest next.", f"OK: {_end(choice)} I'm on it.")

    # ── the captain ──────────────────────────────────────────────────────────
    def state(self) -> str:
        """What is going on, short: the captain starts from this instead of searching for it."""
        gw, home, rows = self.gw, self.gw.project.home, []
        rows.append(time.strftime("Now: %A %Y-%m-%d %H:%M"))
        using = gpu.using(home)
        if using:
            rows.append(f"Graphics card: {using['who']}, {using.get('doing') or 'busy'}")
        d = digest.collect(home, time.time() - 86400)
        rows += [f"Needs the owner's screen or answer ({w['kind']} from {w['from']}): {short(w['text'], 200)}" for w in d["waiting"][:8]]
        rows += [f"Failed in the last day, {j['job']}: {short(j['why'], 160)}" for j in d["failed"][:5]]
        rows += [f"Done in the last day, {j['job']}: {short(j['said'], 200) or 'nothing to report'}" for j in d["done"][:8]]
        rows += [f"Board, {t['status']}: {short(t['text'], 160)}" for t in board.view(home) if t["status"] in ("open", "doing")][:8]
        rows += [f"Studio, {j.get('status')}: {j.get('kind')} {short(j.get('title') or j.get('prompt'), 100)}" for j in gw.studio.list()["jobs"][:6]]
        return "\n".join("- " + r for r in rows)

    def _think(self, ask: str, say: str) -> None:
        self.thinking, self.since, self.item = True, time.monotonic(), {}
        self._tell(say, "think", "think")
        threading.Thread(target=self._run, args=(ask,), daemon=True, name="gesture").start()

    def _run(self, ask: str) -> None:
        from .core import GatewayError
        found = {"say": "That took too long.", "options": []}
        try:
            if self.live is None:
                self._agent_file()
                self.live = self.gw.create("@" + AGENT, "agent")
            live, text = self.live, f"{ask}\n\nWhat is going on:\n{self.state()}"
            until = time.monotonic() + 600
            while True:
                first = live.next_id()
                try:
                    self.gw.send(live, text, wait=True)
                    break
                except GatewayError as e:            # another chat is being answered: ours comes after it
                    if e.status != 409 or time.monotonic() > until:
                        raise
                    time.sleep(1)
            done = [e["data"] for e in live.events if e["id"] >= first and e["kind"] == "done"]
            found = card(done[-1]["text"]) if done and done[-1].get("text") else {
                "say": "Something went wrong while I was thinking. " + short(done[-1].get("reason") if done else "", 120), "options": []}
        except Exception as e:  # whatever happens, the owner hears about it: they have no screen
            found = {"say": f"I could not do that. {short(e, 120)}", "options": []}
        finally:
            with self.lock:
                self.result, self.thinking = {"kind": "captain", "at": time.monotonic(), **found}, False

    def _agent_file(self) -> None:
        path = os.path.join(self.gw.project.home, "agents", AGENT + ".md")
        if not os.path.isfile(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(os.path.join(TEMPLATES_DIR, "agents", AGENT + ".md"), path)
            self.gw.agents, self.gw.agent_warnings = self.gw.project.agents()

    def _look(self) -> None:
        """The phone asks every few seconds while it waits: is there something to hear?"""
        if self.now["state"] != "think":
            return None
        a = self._approval()
        if a:                                        # the captain itself may be the one asking
            return self._offer_approval(a)
        if self.result:
            item, self.result = self.result, None
            return self._offer(item)
        if self.thinking and time.monotonic() - self.since > STILL:
            self.since = time.monotonic() + 2 * STILL       # then less often
            using = gpu.using(self.gw.project.home)
            busy = using and AGENT not in str(using["who"])
            return self._tell(f"The graphics card is busy: {short(using.get('doing') or using['who'], 80)}. I think as soon as it's free." if busy
                              else "Still thinking.", "think", "think")
        return None
