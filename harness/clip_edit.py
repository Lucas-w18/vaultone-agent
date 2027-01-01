"""Somebody's own videos and a short wish become a finished vertical video: watched, scripted, voiced, cut, and then given to the phone edit.

  vaultone clip FOLDER "what it should be" clip1.mp4 clip2.mov ... [--seconds 25] [--voice male]

The local model watches every clip as a strip of pictures with their times on them, and writes the lines with the moment each one stands over. Lengths come from the recorded
voice, never from the model. Every step leaves a file in FOLDER/run; a step whose file is there is skipped, so a changed script.json is cut anew without watching again.
`edit_model` in the media settings names the model that watches and writes; without it, the one that checks the films.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys

from . import gpu, media, phone_edit, qa
from .paths import find_ffmpeg

W, H, FPS = 1080, 1920, 24
PER_SHEET, SHEETS = 20, 3                                  # pictures on one sheet, sheets for a long clip
LOOK = .8                                                  # the last picture stays: an ending that broke off after the word sounded cut (12-29)
# an iPhone films in HDR: without this its colours come out grey and washed
HDR = "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,"
# Laid out as Meta's prompting guide for Muse asks: who it is, the job, the limits and the format in the system message, the material in the user's.
WATCH = """You are the assistant editor who logs raw footage for a short-form video editor. The editor cannot see the clip and works only from your log.
Log every moment worth using, with its times. Write only what you see; where you are not sure, say so.
- "kind": "screen" when it shows a screen, a page or text that must be readable whole, "person" when somebody talks to the camera, else "scene".
- "x": where the main thing stands, from left (0) to right (1).
- "force": 1 (dull) to 5 (nobody scrolls past it).
Answer with JSON only: {"about": "one sentence", "moments": [{"from": 0.0, "to": 0.0, "see": "", "kind": "scene", "x": 0.5, "force": 3}]}"""
CLIP = """The sheets show one clip, {seconds:.1f} seconds long, as pictures in order. The time in seconds stands under every picture. {said}
The owner of the clips asked for: {ask}"""
PLAN = """You are the creative director of a channel whose short vertical videos people watch to the end and send on. Somebody hands you raw clips and one short sentence. Most people cannot say what makes a video good; you work it out for them.
Turn the sentence into a brief the writer can follow:
- Keep everything the sentence asks for: subject, tone, order, ending, call to action. Decide the rest yourself, from what the clips really show.
- Think of three ideas that have nothing in common. An idea is a point of view on these clips, not a summary of them: who wants something, what stands in the way, what turns out to be different.
- Choose the one a stranger would retell in one sentence, and that these clips can really show.
Say only what the clips or the sentence support: no invented numbers, results, customers or promises.
Answer with JSON only: {"ideas": ["", "", ""], "brief": {"idea": "the chosen one, in one sentence", "for": "who sends it to whom, and why", "feeling": "what they feel at the start, in the middle and at the end", "voice": "how the narrator talks, with one example line", "opening": "clip number, time and why nobody scrolls past it", "turn": "what changes, and in which clip", "ending": "the last picture and what the last line does", "pace": "", "music": "instruments, mood and a number of bpm"}}"""
WRITE = """You write and cut short vertical videos that people watch to the end and send on. You get a brief, a log of the raw clips and what the owner likes. Write the video, about {seconds} seconds, {least} to {most} shots.
- The strongest picture comes first, and the first line makes somebody stay: a claim, a confession or a question that only the end answers. No greeting, no "in this video".
- One thought runs through it: something is wanted, it gets harder, it turns, it pays off. The last line closes it and sounds like an ending; if a call to action was asked for, it is that line, in plain words.
- Spoken language, short sentences, at most 14 words a line. The line and its picture tell different halves: never describe what everybody sees.
- Say only what the clips or the wish support. No invented numbers, results, customers or promises.
- Every shot has either "say" (the narrator) or "own": true, when the person in the clip says something there worth hearing; then "from" and "to" hold exactly their sentence.
- Never the same moment twice. Change the clip or the size of the picture from shot to shot.
- "hook" stands on the picture in the first seconds: 4 to 9 words, at most 52 letters, as a person types it, and not what the first line says.
Answer with JSON only: {{"title": "", "idea": "one sentence", "hook": "", "caption": "the text under the post", "music": "instruments, mood and a number of bpm", "shots": [{{"clip": 1, "from": 0.0, "to": 0.0, "say": "", "own": false}}]}}"""
CARD = {"temperature": 1.0, "effort": "high"}              # Muse's model card, and high effort for what has to be thought out


def times(seconds: float) -> list[float]:
    """When to look: every half second in a short clip, evenly over a long one."""
    n = max(2, min(PER_SHEET * SHEETS, math.ceil(seconds * 2)))
    return [round(seconds * (i + .5) / n, 2) for i in range(n)]


def timed(moments) -> list[dict]:
    """The moments whose times and place are numbers: "0:05" ended an edit at its last step."""
    def numbers(m) -> bool:
        try:
            return all(math.isfinite(float(m.get(k) or 0)) for k in ("from", "to", "x"))
        except (TypeError, ValueError, AttributeError):
            return False
    return [m for m in moments if numbers(m)] if isinstance(moments, list) else []


def faults(s: dict, long: list[float], least: int, most: int) -> list[str]:
    """What keeps a script from being cut, in words the model can act on."""
    shots, bad, used = s.get("shots") or [], [], []
    if not least <= len(shots) <= most:
        bad.append(f"it has {len(shots)} shots: write {least} to {most}")
    for i, x in enumerate(shots, 1):
        try:
            c, a, b = int(x["clip"]), float(x["from"]), float(x.get("to") or 0)
        except (KeyError, TypeError, ValueError):
            bad.append(f"shot {i} needs a clip number and times in seconds")
            continue
        if not 1 <= c <= len(long):
            bad.append(f"shot {i}: there is no clip {c}")
            continue
        if not 0 <= a < long[c - 1] - .3 or b > long[c - 1] + .5:
            bad.append(f"shot {i}: clip {c} is only {long[c - 1]:.1f} seconds long")
        if x.get("own"):
            if b - a < .6:
                bad.append(f"shot {i}: own sound needs from and to around the whole sentence")
        elif not 1 <= len(str(x.get("say") or "").split()) <= 16:
            bad.append(f"shot {i}: the line needs 1 to 14 words")
        if any(c == q and abs(a - p) < .7 for q, p in used):
            bad.append(f"shot {i} shows the same moment as an earlier one")
        used.append((c, a))
    return bad + phone_edit.hook_faults(s)


def view(kind: str, x: float, w: int, h: int) -> str:
    """The ffmpeg filter that makes a clip fill a phone: cut around the main thing; a screen stands whole over its own blurred picture, because half a page says nothing."""
    if w / h <= 9 / 16 + .02:
        return f"scale={W}:{H}:flags=lanczos:force_original_aspect_ratio=increase,crop={W}:{H}"
    if kind == "screen":
        return (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=40,eq=brightness=-0.12[c];"
                f"[b]scale={W}:-2:flags=lanczos[d];[c][d]overlay=0:(H-h)/2")
    return f"scale=-2:{H}:flags=lanczos,crop={W}:{H}:'min(max(iw*{min(1, max(0, x)):.3f}-{W // 2},0),iw-{W})':0"


class Cut:
    def __init__(self, folder: str, home: str, ask: str, clips: list[str], seconds: int = 25, voice: str = "male", say=print, look: str = ""):
        self.folder, self.run, self.home = os.path.abspath(folder), os.path.join(os.path.abspath(folder), "run"), home
        self.ask, self.clips, self.seconds, self.voice, self.say = ask.strip(), [os.path.abspath(c) for c in clips], seconds, voice, say
        self.look = look                                 # one of phone_edit.LOOKS, or "" and the editor chooses
        self.cfg = media.config(home)
        if self.cfg is None:
            raise RuntimeError("ComfyUI is not installed")
        self.ffmpeg, self.model = find_ffmpeg(self.cfg), self.cfg.get("edit_model") or qa.VLM
        os.makedirs(self.run, exist_ok=True)

    def at(self, name: str) -> str:
        return os.path.join(self.run, name)

    def ff(self, *a: str) -> bytes:
        return subprocess.run([self.ffmpeg, "-v", "error", "-y", *a], check=True, capture_output=True, stdin=subprocess.DEVNULL).stdout

    def load(self, name: str) -> dict:
        with open(self.at(name), encoding="utf-8") as f:
            return json.load(f)

    def save(self, name: str, d) -> None:
        from .state import _atomic_write
        _atomic_write(self.at(name), json.dumps(d, ensure_ascii=False, indent=1))

    def measure(self, clip: str) -> dict:
        """Length, size as it is shown (a phone's video lies on its side in the file), and whether it has sound."""
        if not self.ffmpeg:
            raise RuntimeError("ffmpeg is not installed")
        said = subprocess.run([self.ffmpeg, "-hide_banner", "-i", clip], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL).stderr
        t = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said)
        if not t or "Video:" not in said:
            raise ValueError(f"{os.path.basename(clip)} is not a video")
        from PIL import Image
        with Image.open(io.BytesIO(self.ff("-i", clip, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"))) as im:
            w, h = im.size
        return {"file": clip, "seconds": int(t[1]) * 3600 + int(t[2]) * 60 + float(t[3]), "w": w, "h": h, "sound": "Audio:" in said,
                "hdr": "arib-std-b67" in said or "smpte2084" in said}

    def heard(self, c: dict) -> list:
        from . import hear
        if not c["sound"] or not hear.available(self.cfg):
            return []
        python, models = hear._paths(self.cfg)[:2]
        p = subprocess.run([python, "-c", phone_edit.HEAR, models, c["file"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else []

    def sheets(self, c: dict) -> list[bytes]:
        from PIL import Image, ImageDraw, ImageFont
        font, cells = ImageFont.load_default(22), []
        for t in times(c["seconds"]):
            raw = self.ff("-ss", f"{t:.2f}", "-i", c["file"], "-frames:v", "1", "-vf", "scale=240:240:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-c:v", "png", "-")
            if raw:
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                cell = Image.new("RGB", (240, 270))
                cell.paste(im, ((240 - im.width) // 2, (240 - im.height) // 2))
                ImageDraw.Draw(cell).text((92, 242), f"{t:.1f}", fill="white", font=font)
                cells.append(cell)
        out = []
        for k in range(0, len(cells), PER_SHEET):
            part = cells[k:k + PER_SHEET]
            sheet = Image.new("RGB", (240 * 5, 270 * math.ceil(len(part) / 5)))
            for i, cell in enumerate(part):
                sheet.paste(cell, (240 * (i % 5), 270 * (i // 5)))
            out.append(phone_edit.png(sheet))
        return out

    def watch(self) -> list[dict]:
        seen = []
        for i, clip in enumerate(self.clips, 1):
            self.say(f"Watching clip {i} of {len(self.clips)}")
            c = self.measure(clip)
            c["words"] = self.heard(c)
            said = f'In it is said: "{" ".join(w[0] for w in c["words"])}"' if c["words"] else "Nobody speaks in it."
            for left in (1, 0):
                try:
                    got = phone_edit.answer(media.see(self.model, CLIP.format(seconds=c["seconds"], said=said[:3000], ask=self.ask), self.sheets(c), side=1200, max_tokens=2500, temperature=1.0, system=WATCH))
                    c = {**got, "moments": timed(got.get("moments")), **c}       # what was measured counts more than what the model says of it
                    break
                except (ValueError, AttributeError):
                    if not left:
                        raise
            seen.append(c)
        self.save("clips.json", seen)
        return seen

    def told(self, seen: list[dict]) -> str:
        out = []
        for i, c in enumerate(seen, 1):
            out.append(f"Clip {i}, {c['seconds']:.1f} s: {c.get('about')}")
            out += [f"  {m.get('from')} to {m.get('to')} s, force {m.get('force')}, {m.get('kind')}: {m.get('see')}" for m in c.get("moments") or []]
            if c["words"]:
                out.append("  said: " + " ".join(f"[{w[1]:.1f}] {w[0]}" if k % 6 == 0 else w[0] for k, w in enumerate(c["words"]))[:2500])
        return "\n".join(out)

    def write(self, seen: list[dict]) -> dict:
        from .hardlines import check
        least, most = max(3, self.seconds // 6), max(5, self.seconds // 3)
        clips, brief = self.told(seen), {}
        for _ in range(2):
            try:
                plan = phone_edit.answer(media.see(self.model, f"The sentence: {self.ask}\nLength: about {self.seconds} seconds.\n\nThe clips:\n{clips}", [], max_tokens=3000, system=PLAN, **CARD))
                brief = plan["brief"]
                self.save("plan.json", plan)
                self.say(f"The idea: {brief['idea']}")
                break
            except (ValueError, KeyError, TypeError):      # without a brief the writer still has the sentence itself
                brief = {}
        job = WRITE.format(seconds=self.seconds, least=least, most=most)
        ask = f"The owner's sentence: {self.ask}\n\nThe brief:\n{json.dumps(brief, ensure_ascii=False, indent=1)}\n\nThe clips:\n{clips}\n\nWhat the owner likes:\n{phone_edit.taste(self.home)}"
        more, best = "", None
        for k in range(4):
            text = media.see(self.model, ask + more, [], max_tokens=3000, system=job, **CARD)
            try:
                s = phone_edit.answer(text)
                bad = faults(s, [c["seconds"] for c in seen], least, most)
            except (ValueError, AttributeError) as e:
                s, bad = None, [str(e)]
            if s and (best is None or len(bad) < best[0]):
                best = len(bad), s
            self.say(f"Script {k + 1}: {(s or {}).get('idea')} {bad or ''}")
            if not bad:
                break
            more = f"\n\nYou answered:\n{text}\nPut right and keep what is good: " + "; ".join(bad)
        if not best or best[0]:
            raise RuntimeError("the model wrote no script that can be cut; say in the wish what should happen first and last")
        s = best[1]
        check(" ".join([str(s.get("title")), str(s.get("caption")), *(str(x.get("say") or "") for x in s["shots"])]))
        self.save("script.json", s)
        return s

    def lines(self, s: dict) -> list[tuple[float, float]]:
        """The narrator's lines as one track; where each begins and ends."""
        from . import ads, caramel
        told = [" ".join(x["say"].split()) for x in s["shots"] if not x.get("own")]
        if not told:
            return []
        self.say("Recording the voice")
        if self.voice in ("male", "female") and caramel.there():
            spans = caramel.speak(self.cfg, self.ffmpeg, told, self.at("voice.wav"), self.voice)
        else:
            spans = ads.speak(ads.setup(self.cfg), told, self.at("voice.wav"), {"male": "Miles", "female": "Zoey"}.get(self.voice, self.voice))
        self.save("voice.json", {"lines": told, "shots": [i for i, x in enumerate(s["shots"]) if not x.get("own")], "spans": spans})
        return spans

    def cut(self, s: dict, seen: list[dict], spans: list) -> None:
        """Every shot as its own upright clip, as long as its line needs. A clip that ends too early starts earlier, and stands still only when it is too short altogether."""
        left = iter(spans)
        for i, x in enumerate(s["shots"]):
            c, a = seen[int(x["clip"]) - 1], float(x["from"])
            if x.get("own"):
                near = [w for w in c["words"] if a - .3 < (w[1] + w[2]) / 2 < float(x["to"]) + .3]
                x["say"] = " ".join(w[0] for w in near)
                if not near:
                    raise RuntimeError(f"shot {i + 1} should use the clip's own words, and nobody speaks there")
                a, long = max(0, near[0][1] - .25), near[-1][2] - near[0][1] + .7
            else:
                p, q = next(left)
                long = q - p + .8
            long += LOOK if i == len(s["shots"]) - 1 else 0
            a = max(0, min(a, c["seconds"] - long))
            m = next((m for m in c.get("moments") or [] if float(m.get("from") or 0) - .2 <= float(x["from"]) <= float(m.get("to") or 0) + .2), {})
            plain = HDR if c.get("hdr") else ""
            sound = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"] if x.get("own") else ["-an"]
            self.ff("-ss", f"{a:.3f}", "-i", c["file"], "-filter_complex",
                    f"[0:v]{plain}{view(str(m.get('kind')), float(m['x'] if m.get('x') or m.get('x') == 0 else .5), c['w'], c['h'])},fps={FPS},setsar=1,tpad=stop_mode=clone:stop_duration={long:.2f}[v]", "-map", "[v]", *sound,
                    "-t", f"{long:.3f}", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", self.at(f"shot{i + 1}.mp4"))

    def music(self, s: dict) -> None:
        from . import beat
        from . import workflows as wf
        tags = str(s.get("music") or "confident modern beat, 110 bpm")
        c = media.Comfy(self.cfg)
        c.start()
        try:
            self.say("Making the music")
            made = c.fetch(c.run(wf.music(self.cfg, tags + ", instrumental, no vocals", self.seconds * 2, beat.said(tags)))[0])
            with open(self.at("music.mp3"), "wb") as f:      # opened once there is music: an empty file counted as made at the next try
                f.write(made)
        finally:
            c.stop()

    def make(self) -> str:
        if os.path.isfile(self.at("shot1.mp4")) and not os.path.isfile(self.at("brief.json")):      # the brief comes after the last shot: stopped at shot 2, it counted as cut
            os.remove(self.at("shot1.mp4"))
        qa.VLM = self.model                               # the edit's ideas come from the same writer as the script
        has = lambda n: os.path.isfile(self.at(n))        # noqa: E731
        if not has("shot1.mp4") or not has("music.mp3"):
            with gpu.model_turn(self.home, timeout=6 * 3600, soon=True, who="Vault Studio", doing=f"editing {os.path.basename(self.folder)}"):
                seen = self.load("clips.json") if has("clips.json") else self.watch()
                s = self.load("script.json") if has("script.json") else self.write(seen)
                media.unload_llms()
                if not has("shot1.mp4"):
                    self.cut(s, seen, self.lines(s))
                    self.save("brief.json", {"title": s.get("title"), "shots": [{"line": x["say"] if x.get("own") else "", "say": "" if x.get("own") else x["say"]} for x in s["shots"]]})
                    with open(os.path.join(self.folder, "story.json"), "w", encoding="utf-8") as f:
                        json.dump({"title": s.get("title"), "hook": s["hook"], "caption": s.get("caption"), "wish": self.ask, "look": self.look}, f, ensure_ascii=False, indent=1)
                if not has("music.mp3"):
                    self.music(s)
        story = os.path.join(self.folder, "story.json")
        try:
            self.load(story)
        except (FileNotFoundError, ValueError):          # Studio cannot collect the edit if a previous run left half a story
            s = self.load("script.json")
            self.save(story, {"title": s.get("title"), "hook": s["hook"], "caption": s.get("caption"), "wish": self.ask, "look": self.look})
        out = os.path.join(self.folder, os.path.basename(self.folder) + ".mp4")
        shutil.copyfile(phone_edit.Edit(self.run, self.home, self.say).make(), out)
        return out


def main(argv: list[str] | None = None) -> int:
    from .instructions import vaultone_home
    a = argparse.ArgumentParser(prog="vaultone clip", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("folder")
    a.add_argument("ask")
    a.add_argument("clips", nargs="+")
    a.add_argument("--seconds", type=int, default=25)
    a.add_argument("--voice", default="male")
    a.add_argument("--look", default="", choices=["", *phone_edit.LOOKS], help="left out, the editor chooses")
    o = a.parse_args(argv)
    if gone := [f for f in o.clips if not os.path.isfile(f)]:
        a.error("no such file: " + ", ".join(gone))
    print("Done:", Cut(o.folder, vaultone_home(), o.ask, o.clips, o.seconds, o.voice, lambda x: print(x, flush=True), o.look).make())
    return 0


if __name__ == "__main__":
    sys.exit(main())
