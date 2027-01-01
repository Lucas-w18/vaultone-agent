"""The phone edit: a finished film becomes a short video with captions, punch-ins, big words behind the person, things that pop up on a word, and one card out of the story.

The local model has the ideas (which word, which thing, which joke). Where and when they stand is measured here, from the spoken words and the cut-out person.
A folder <film>/run/edit holds every step; a step whose result is there is skipped:
  start.json  said.txt  edit.json  clip-shot1/001.jpg c001.webp  prop-<name>.webp  sound.wav  edit.data.js  first.mp4  review.txt  edit.mp4
<home>/edits.jsonl remembers what each video used, so that the next one looks different and what was watched can be told from what was not.
<home>/taste.md is the owner's own verdicts; they count more than the taste that ships with this.
"""
from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import re
import shutil
import subprocess
import sys

import httpx

from . import gpu, media, qa
from .paths import find_ffmpeg

W, H, FPS, FASTER = 1080, 1920, 24, 1.08
SKILL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_skills", "phone-edit")
RENDER = os.path.join(os.path.dirname(SKILL), "code-video", "scripts")
KINDS = ("chat", "list", "form", "badge", "wanted", "notes", "lock", "search", "receipt", "level")
PAPER = {"wanted": "one blank sheet of old yellowed parchment paper, portrait, with worn edges and a single nail at the top",
         "list": "one blank page torn out of a small spiral notepad, portrait, cream paper with faint lines, slightly creased",
         "form": "one blank white sheet of paper on a brown clipboard with a metal clip at the top, portrait"}
HEAR = """import sys,json
from faster_whisper import WhisperModel
s,_=WhisperModel("small.en",device="cpu",compute_type="int8",download_root=sys.argv[1],local_files_only=True).transcribe(sys.argv[2],beam_size=5,language="en",word_timestamps=True)
print(json.dumps([[w.word.strip(),round(w.start,2),round(w.end,2)] for x in s if x.words and sum(w.probability for w in x.words)/len(x.words)>.3 for w in x.words]))"""      # out of the noise of a train it heard "You", 5 to 16 percent sure, and a whole script was built on it (12-29)
PITCH = """You are the head writer of a channel whose short videos people send to a friend. A film is finished; a second storyteller comes on top of it: a few objects, big words and perhaps one paper that pop up.
The pictures are one strip per shot, in order: its start, middle and end. The narrator says:
{lines}

{taste}

First say in one sentence what is really funny or touching here: what does somebody in it take far too seriously, hide, or get wrong?
Then pitch six second storytellers that have nothing in common. Each one finishes the sentence "It is as if ..." with something the film does not show and the narrator does not say, exact and a little absurd, and names its two best moments: the word of the narrator, and the one real object that answers it.
Then judge them like somebody who has seen ten thousand of these videos. Read all the lines through once with each: it must be the film's own trouble made bigger, with the same winner and the same loser, and grow with every line up to the last. A world the lines know nothing of (a court, a clinic, a church, when nobody speaks of one) needs explaining. Throw out what only says again what we see, what a first thought would be, what needs explaining, and what a person without sound does not get in half a second. One is left.

Last, the look of the video. These there are:
{looks}
{wish}{recent}Take three that would make three different videos out of this joke, say what each does to it, and choose the one that makes a stranger stop. The first that comes to mind is what everybody would take; "plain" wins only when the face alone is the whole joke.
JSON only: {{"heart": "", "pitches": [{{"as_if": "", "moments": ["word: object, why it is funny", ""]}}], "best": 1, "why": "", "looks": [{{"look": "", "makes_it": ""}}], "look": ""}}"""
ASK = """You edit short vertical videos that people cannot scroll past: fast, funny, clear, professional. The film is finished; you add what pops up on top of it.
The pictures are one strip per shot, in order: its start, middle and end. The narrator says:
{lines}

{taste}

{pitch}
"hook": what stands on the picture in the first seconds, 4 to 9 words, as a person types it over their own video. It talks to the viewer about somebody in their life and opens a question only the video answers: a warning, a dare, a confession ("don't send this to your girlfriend", "I regret buying my husband this"). Or two lines, what somebody says and then the answer, at most 12 words: "\"Babe, stop buying childish stuff, you're 35!\"\nMe: 🥹". It is true of this story, gives nothing away, and says nothing the narrator says in shot 1. No hashtags, no price.
For every shot choose:
- "key": the ONE word of its line that matters most (it lights up in the caption).
- "zoom": the word of its line at which the camera punches in, or null.
- "big": 1 or 2 short words, at most 7 letters, standing huge behind the person or animal, or null. It must add something the narrator does not say: a label, a verdict, a count that runs through the film. Never in shot 1: the hook stands there. At most two in the film, and only where they are read as a joke or a fact by somebody who hears nothing: two nouns put together ("SEAT WAR") are neither.
- "thing": one real object that pops up as a sticker, or null. It is something somebody in THIS story would own, be given, or have made because of what happens in this line; it would make no sense in another video. Never a symbol (a sign, heart, star, tick, clock, trophy, warning).
  On one or two of them a word makes the joke, and only on what carries words in real life (a name plate, a mug, a label, a door hanger; never a ribbon or a bag): "says" (at most 14 letters, what somebody in the story would have had printed, engraved or written on it), or "". "when" is "with" (it shows what the word "at" names, and comes together with it) or "after" (it is the answer to the word, a joke: it comes a beat later).
  One to half of the shots have one (two at least when there is no big word, card or spot), each a different thing, never in the last shot and never in a shot with a big word. The others stay empty: a weak thing costs more than none. Never something already in the picture. "what" describes the single object so it can be photographed alone: material, colour, side seen. No people, animals, hands, flags or brands. Choose objects that are about as wide as they are tall by nature: a thin or tall one is lost on a phone.
- "stamp": only when the story jumps in time (another day, the middle of the night): the day or the time of this shot as a phone writes it, "MONDAY", "DAY 3" or "2:14 AM"; it stands small at the top, so that somebody without sound follows the jump. Then every shot has one, and it fits what the narrator says. Else null in every shot.
For the whole film choose at most one of each, or null:
- "card": one paper or card out of THIS story that fills the screen for two seconds after a shot, only when somebody in the story could really have written it or carried it, and it tells a joke the narrator does not tell. It knows only what was told up to that shot: a line that belongs to a later one gives the next joke away. "after" (shot number, never the last), "kind", "title" (1 or 2 words), "lines":
  "chat": a short conversation on the phone with the person or animal seen in that very shot, whose name in the contacts is the title (an emoji may follow it). 2 or 3 lines of at most 6 words, as people really text, each begins with "<" (they write) or ">" (the narrator writes). The last message is the joke. The best card for a story filmed with a phone.
  "list": somebody's handwritten list, 3 lines of at most 4 words, each begins with "+" (ticked), "-" (crossed out) or "?" (still open). "form": a form as it exists in real life (an application, a time sheet, a report), filled in by hand by the person who takes it too seriously, about themselves: the title names the form, 3 lines "QUESTION: answer", answer at most 3 words. Every answer fits its question, and the last one is the joke. "badge": a pass with the person's photo, 2 lines: the job, a small line below. "wanted": a wanted poster with the photo, 2 lines; only for a story about a crime or a chase.
  "notes": a note somebody typed on their phone about this, a title and 3 lines of at most 5 words, the last one the joke. "lock": the locked phone of somebody in the story, at the moment of this shot; the title is the time and the day ("2:14 AM Tuesday"), 3 notifications "Sender: message" of at most 6 words, as they arrive one after the other; the last is the joke.
  "search": what somebody in the story types into a search box, the title (at most 4 words), and 3 suggestions that each begin with the title and add at most 4 words; the last is the joke. "receipt": a receipt from a place in the story, the title is the place (at most 3 words), 3 or 4 lines "ITEM: price", the last "TOTAL: ..." is the joke. "level": a bar that runs out, like a phone battery, for a feeling or a thing that runs out in this story: the title (at most 3 words, "DAD'S PATIENCE"), 2 or 3 lines: the start in percent, the end in percent, a short word for the end ("critically low").
- "score": a running score between two sides, only when the story itself is a contest somebody can win: "left" and "right", each {{"name": at most 5 letters, "shot": the shot where that side's face is seen largest}}, "points": [shot number, word, left, right] every time it changes.
- "spot": the film stands still for a second, the person or animal is cut out of it and named, as a crime series introduces a suspect: "shot" (never the first or the last, and one without a big word or a thing), "at" (a word of its line), "name" (at most 14 letters: a name, a rank, a nickname), "fact" (2 to 5 words nobody says, the joke: "won't share his chair"). A card or a spot, not both; most good edits have one of them, it is what people remember.
- "turn": the number of the shot with which everything changes, never the first. Only there the picture goes over in the way of the look; all other cuts are plain.
- "look": the one look of the whole video, its name.
{wish}{recent}
Every word you name must be in that shot's own line.
Answer only with JSON: {{"idea": "the running joke in one sentence", "hook": "", "world": "the one world all things, big words and the card come from", "shots": [{{"n": 1, "key": "", "zoom": "", "big": "", "stamp": null, "thing": {{"at": "", "when": "after", "name": "one word", "what": "", "says": ""}}}}], "look": "", "turn": 3, "spot": null, "card": null, "score": null}}"""
NAMED = "What is this object? JSON only: {\"name\": \"its everyday name in one to five words, or unclear when nobody could tell\"}"
SAME = """Somebody looked at a picture and called what is on it: "{name}".
The picture was meant to show: {what}
Would a viewer who sees it for two seconds take it for the thing that was meant? The kind of object is enough: another word for it, or a neighbour of the same kind (a mug for a cup, a bath towel for a guest towel), is yes. A thing with another use, or one whose use can't be seen, is no.
JSON only: {{"why": "...", "same": true or false}}"""
DRAWN = """These {n} pictures are tries for one object that will pop up in a video for one second: {what}. Each is cut out and laid on a pink ground.
For every picture write what you really see, not what was asked for: which object it is; every word on it, letter by letter; whether pink shows through where the object should be solid; whether a part is missing, doubled, melted or shaped as no real one is.
A picture is good when somebody knows at a glance what it is, it is whole, its words are spelled exactly as asked and there are no other letters or numbers on it.
JSON only: {{"seen": ["...", "..."], "good": [numbers of the good pictures, the best first, or nothing]}}"""
STAMP = r"(?:MON|TUES|WEDNES|THURS|FRI|SATUR|SUN)DAY|(?:DAY|NIGHT|WEEK) \d{1,3}|\d{1,2}:\d\d(?: ?[AP]M)?"
WORN = {"ban", "heart", "star", "clock", "hourglass", "tick", "check", "checkmark", "cross", "arrow", "warning", "lightbulb", "trophy", "medal", "exclamation", "question", "stop", "prohibition"}
TRIES = 3
CAPTION = 106                    # the size of a caption, as edit.html sets it
LOOKS = ("plain", "marker", "karaoke", "punch", "loud", "tape", "diary", "film", "camcorder", "headline")      # told apart in references/looks.md, drawn in edit.html
OBJECT = ("{}. It stands alone, whole and centred, filling most of the picture, photographed for a high-end product catalogue: from the front and slightly above, crisp from edge to edge, "
          "rich real materials, soft studio light, bright clean colours, a plain mid-grey background.")      # grey: on white, half of a white sign was cut away (12-27)
BLIND = """A short funny video tells this story:
{lines}

These objects pop up in it, one each, out of order:
{things}

At which line does each pop up, and why there? If an object fits no line better than the others, or would fit any video, its line is 0.
JSON only: {{"lines": {{"A": 1}}, "why": {{"A": "at most 8 words"}}}}"""
REVIEW = """You are the strict chief editor of a channel whose short videos millions watch to the end. These {n} pictures are moments out of a finished video, in order. In each one something was added to the film:
{what}

{taste}

For every picture answer as somebody who sees it for one second on a phone, without sound:
- Do you see at once what the added thing is, and does it make this very moment funnier or clearer? Or is it only decoration, a second time the same joke, or the wrong object?
- Does it cover a face, the caption, the product or another added thing?
Be hard, but keep what works: a lively video has something new every two seconds.
"do" is "keep", "drop", or "change" with "to": for a big word the new word (at most 7 letters, not one the narrator says); for a thing one other real object, described so that it can be photographed alone (material, colour, side seen; no people, animals, text, brands) and "name", one word. A card or somebody named can only be kept or dropped.
JSON only: {{"moments": [{{"n": 1, "seen": "what you see added", "why": "one short sentence", "do": "keep", "to": "", "name": ""}}]}}"""


def norm(w) -> str:
    return re.sub(r"\W", "", str(w or "").lower())


def answer(text: str) -> dict:
    """The last JSON object of an answer. ValueError when there is none."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("the model gave no JSON")
    return json.loads(m[0])


# ---- when each word is said

def align(line: str, heard: list, a: float, b: float) -> list:
    """The narrator's own words with the times the recogniser heard. A word heard differently stands between its neighbours, by its length."""
    mine, near = line.split(), [w for w in heard if a - .25 < (w[1] + w[2]) / 2 < b + .25]
    at: list = [None] * len(mine)
    for x, y, k in difflib.SequenceMatcher(None, [norm(w) for w in mine], [norm(w[0]) for w in near], autojunk=False).get_matching_blocks():
        for i in range(k):
            at[x + i] = near[y + i][1:]
    for i in range(len(mine)):
        if at[i] is None:
            j = next((j for j in range(i, len(mine)) if at[j]), len(mine))
            t = at[i - 1][1] if i else a
            end, sizes = at[j][0] if j < len(mine) else max(b, t + .2 * (j - i)), [len(w) + 1 for w in mine[i:j]]
            wide = end - t
            for q, size in enumerate(sizes):
                d = wide * size / sum(sizes)
                at[i + q], t = [round(t, 2), round(t + d, 2)], t + d
    return [[w, *x] for w, x in zip(mine, at, strict=True)]


def begins(sound, rate: int, a: float, b: float) -> float:
    """Where the first word really starts: the recogniser had "It" begin with the take, and he sat silent for 1.7 s under its caption (12-29)."""
    import numpy as np
    step = rate // 50
    loud = [float(np.abs(sound[k:k + step]).max()) for k in range(int(a * rate), int(b * rate) - step, step)]
    return round(a + .02 * max(0, next((k for k, x in enumerate(loud) if x > .05 * np.abs(sound).max()), 0) - 1), 2)


def ring(bed, rate: int, seconds: float):
    """The music `bed` stops, and its last half second dies away in a room until `seconds`."""
    import numpy as np
    n, k, r = int(seconds * rate), int(.03 * rate), np.random.default_rng(7)
    out = np.zeros((n, 2), np.float32)
    bed = bed[:n].copy()
    bed[-k:] *= np.linspace(1, 0, k)[:, None]
    out[:len(bed)] = bed
    dry = bed[-rate // 2:]
    left = min(n - len(bed), 2 * rate - len(dry))                # the room is that long; a last picture held for longer is quiet after it (12-30)
    if left > k:
        room = r.standard_normal((rate, 2)) * np.exp(-6 * np.arange(rate) / rate)[:, None]
        size = 2 * rate
        tail = np.fft.irfft(np.fft.rfft(dry, size, axis=0) * np.fft.rfft(room, size, axis=0) / (1 + (np.fft.rfftfreq(size, 1 / rate) / 3500)[:, None] ** 2), size, axis=0)[len(dry):len(dry) + left]
        tail *= .6 * np.sqrt((dry ** 2).mean()) / max(1e-9, np.sqrt((tail[:rate // 10] ** 2).mean()))
        tail[:k] *= np.linspace(0, 1, k)[:, None]
        z = min(left, rate // 5)
        tail[-z:] *= np.linspace(1, 0, z)[:, None]
        out[len(bed):len(bed) + left] = tail
    return out


def said(e: dict, s: dict) -> list:
    return e["words"][s["line"][0]:s["line"][1]]


def when(e: dict, s: dict, word) -> float | None:
    """Seconds into the shot at which a word of its line begins."""
    ws = said(e, s)
    return next(((x[1] - ws[0][1]) / e["faster"] + .08 for x in ws if norm(x[0]) == norm(word)), None)


# ---- what may be shown

def hook_faults(p: dict) -> list[str]:
    """Tidies the hook of a plan and says what keeps it from standing on the picture."""
    # two lines came as `"It's just a teddy bear" / "Me:` and stood in the film like that (12-28)
    lines = [" ".join((x if x.count('"') % 2 == 0 else x.replace('"', "")).split()) for x in re.split(r"\s/\s|\n", str(p.get("hook") or "")) if x.strip()]
    hook = p["hook"] = "\n".join(lines)
    most, letters = (12, 70) if len(lines) == 2 else (9, 52)
    if len(lines) > 2 or not 3 <= len(hook.split()) <= most or len(hook) > letters:
        return ["the hook needs 4 to 9 words, at most 52 letters; or two lines, somebody's words and the answer, at most 12 words and 70 letters"]
    return []


def rules(e: dict, p: dict, used: list[dict], wished: str = "") -> list[str]:
    """Holds a plan to what can be shown (what does not fit is taken out of it) and says what the model has to put right."""
    bad, n = [], len(e["shots"])
    if len(p.get("shots") or []) != n:
        return [f"there are {n} shots; give each one, in order"]
    for s, o in zip(e["shots"], p["shots"], strict=True):
        for k in ("key", "zoom"):
            o[k] = o.get(k) if o.get(k) and when(e, s, o[k]) is not None else None
        if not o.get("big") or len(str(o["big"])) > 9:
            o["big"] = None
        t = o.get("thing")
        o["thing"] = t if isinstance(t, dict) and t.get("what") and when(e, s, t.get("at")) is not None else None
        if o["big"] and {norm(w) for w in str(o["big"]).split() if len(norm(w)) > 2} & {norm(w[0]) for w in said(e, s)}:
            bad.append(f"the narrator already says {o['big']}: a big word tells something new")
        o["stamp"] = str(o.get("stamp") or "").upper().strip()
    try:
        for x in (p.get("score") or {}).get("points") or []:
            if len(x) == 4:
                int(x[0]), int(x[2]), int(x[3])
    except (TypeError, ValueError, AttributeError):
        p["score"] = None
        bad.append("a score is null, or its points are [shot, word, left, right] with whole numbers")
    # a day and a clock, nothing else, and only where time really jumps; the score has the same place
    if p.get("score") or len({o["stamp"] for o in p["shots"]}) < 2 or not all(re.fullmatch(STAMP, o["stamp"]) for o in p["shots"]):
        for o in p["shots"]:
            o["stamp"] = None
    things = [norm(o["thing"].get("name")) for o in p["shots"] if o["thing"]]
    most = max(2, n // 2)
    least = 1 if p.get("card") or p.get("spot") or any(o["big"] for o in p["shots"][1:]) else 2      # one good thing beside a card is enough: the model was sent back three times for a second (12-30)
    if not least <= len(things) <= most:
        bad.append(f"{len(things)} shots have a thing that pops up with a word of their own line; keep the {least} to {most} that are funniest, null for the others")
    p["shots"][0]["big"] = None                          # the hook is read there, and one thing at a time
    if sum(bool(o["big"]) for o in p["shots"]) > 2:
        bad.append("more than two big words: keep the two best")
    bad += hook_faults(p)
    hook = p["hook"]
    if hook and {norm(w) for w in hook.split() if len(norm(w)) > 3} >= {norm(w[0]) for w in said(e, e["shots"][0]) if len(norm(w[0])) > 3}:
        bad.append("the hook says what the narrator says in shot 1: it has to add something")
    if p["shots"][-1]["thing"]:
        bad.append("the last shot stays calm: no thing there")
    if both := [str(i + 1) for i, o in enumerate(p["shots"]) if o["thing"] and o["big"]]:
        bad.append(f"shot {', '.join(both)} has a big word and a thing: keep the better one")
    if sum(bool(o["thing"].get("says")) for o in p["shots"] if o["thing"]) > 2:
        bad.append("words on more than two things: a joke told every time is none")
    if stock := sorted(set(things) & WORN):
        bad.append(f"{', '.join(stock)}: a symbol that fits every video; take an object somebody in this story would own")
    for o in p["shots"]:
        if o["thing"] and len(str(o["thing"].get("says") or "")) > 16:
            bad.append(f"the words on the {o['thing'].get('name')} are too long to read in a second: at most 14 letters")
    if len(set(things)) < len(things):
        bad.append("a thing is used twice")
    if worn := sorted(set(things) & {x for u in used[-3:] for x in u.get("things", [])}):
        bad.append(f"used in the last videos, take something else: {', '.join(worn)}")
    worn = [u.get("look") or u.get("captions", "plain") for u in used[-3:]]
    if p.get("look") not in LOOKS:
        bad.append(f"look is one of {', '.join(LOOKS)}")
    elif p["look"] in worn and not wished:
        bad.append(f"the last videos had the looks {', '.join(worn)}; take another one")
    p["turn"] = int(p["turn"]) if str(p.get("turn", "")).isdigit() and 1 < int(p["turn"]) <= n else None
    if o := p.get("spot"):
        i = int(o["shot"]) if isinstance(o, dict) and str(o.get("shot", "")).isdigit() else 0
        if not 1 < i < n or when(e, e["shots"][i - 1], o.get("at")) is None or not 0 < len(str(o.get("name") or "")) <= 16 or not 0 < len(str(o.get("fact") or "")) <= 34:
            bad.append("a spot needs a shot that is not the first or the last, a word of its line, a name of at most 14 letters and a fact of 2 to 5 words")
            p["spot"] = None                             # the best of four plans may still have it, and it can't be drawn
        elif p["shots"][i - 1]["thing"] or p["shots"][i - 1]["big"]:
            bad.append(f"shot {i} has the spot and something else: keep the better one")
        elif p.get("card"):
            bad.append("a card and a spot: keep the better one, the other is null")
    c = p.get("card")
    if c:
        if c.get("kind") not in KINDS or not c.get("title") or len(c.get("lines") or []) < 2 or not str(c.get("after", "")).isdigit() or not 0 < int(c["after"]) < n:
            bad.append(f"the card needs kind {', '.join(KINDS)}, a title, its lines, and the shot it comes after, not the last")
            p["card"] = None                             # kept in plan.json, it ended the edit at every new try (12-31)
        elif c["kind"] == "chat" and not (len(c["lines"]) <= 3 and all(re.match(r"[<>] ?\S", str(x)) and len(str(x)) <= 40 for x in c["lines"])):
            bad.append("a chat has 2 or 3 short messages, each begins with < or >")
        elif c["kind"] in ("lock", "receipt") and not all(":" in str(x) for x in c["lines"]):
            bad.append(f"every line of a {c['kind']} card is 'Sender: message' or 'ITEM: price'")
        elif c["kind"] == "search" and not all(str(x).casefold().startswith(str(c["title"]).casefold()) and len(str(x)) <= 34 for x in c["lines"]):
            bad.append("every suggestion of a search card begins with the title and is at most 34 letters long")
        elif c["kind"] == "level" and not all(re.fullmatch(r"\d{1,3}%?", str(x).strip()) for x in c["lines"][:2]):
            bad.append("a level card's first two lines are the start and the end in percent")
        elif c["kind"] in {u.get("card") for u in used[-2:]}:
            bad.append(f"a {c['kind']} card was in one of the last videos; take another kind or null")
    return bad


def lost(e: dict, p: dict, ask) -> list[tuple[int, str]]:
    """The things nobody could place: somebody sees only the story and the things, out of order, and has to find the line of each."""
    own = [(i, o["thing"].get("name"), object_of(o["thing"])) for i, o in enumerate(p["shots"]) if o["thing"]]
    mixed = sorted(own, key=lambda x: norm(x[1])[::-1])
    try:
        found = answer(ask(BLIND.format(lines=lines(e), things="\n".join(f"{chr(65 + k)}. {n}: {w}" for k, (_, n, w) in enumerate(mixed)))))["lines"]
        return [(i, n) for k, (i, n, _) in enumerate(mixed) if str(found.get(chr(65 + k))) != str(i + 1)]
    except (ValueError, KeyError, AttributeError):
        return []


def object_of(t: dict) -> str:
    """The object as the picture model gets it, with the words that stand on it."""
    says = str(t.get("says") or "").strip(' ."')
    return str(t["what"]).strip(" .") + (f', on it in large clear letters only the words "{says}"' if says else ", nothing written on it")


def lines(e: dict) -> str:
    return "\n".join(f"{i + 1}. {'(says it into the camera) ' if s.get('speaks') else ''}{' '.join(w[0] for w in said(e, s))}" for i, s in enumerate(e["shots"]))


def moment(e: dict, s: dict, o: dict) -> float:
    """When a thing pops up: with the word it shows, a beat after the word it answers, never together with the punch-in, and long enough to be seen."""
    t, zoom = o["thing"], when(e, s, o["zoom"]) if o.get("zoom") else 99
    at = when(e, s, t["at"])
    if t.get("when") == "after":
        word = next(x for x in said(e, s) if norm(x[0]) == norm(t["at"]))
        at = (word[2] - said(e, s)[0][1]) / e["faster"] + .2
    if abs(at - zoom) < .35:
        at = zoom + .4
    return round(max(.15, min(at, s["len"] - .85)), 3)


# ---- where it stands

def punch(mask, big, zoom, thing=()) -> tuple[float, float, float]:
    """In on the head: the top part of the subject, with the whole product (`thing`: its box) still in the picture. The head comes to stand high, so that the caption stays off the mouth."""
    import numpy as np
    ys, xs = np.where(mask > 128)
    if not len(ys):
        return 1, .5, .5
    top = ys < ys.min() + (ys.max() - ys.min()) * .35
    left, right = xs.min() / mask.shape[1], xs.max() / mask.shape[1]
    if thing:                                                    # an arm may leave the picture, the face and the product may not: two punchlines cut the bear in half (12-28)
        face = xs[ys < ys.min() + (ys.max() - ys.min()) * .2] / mask.shape[1]
        left, right = min(face.min(), thing[0]), max(face.max(), thing[2])
    head, low = ys.min() / mask.shape[0], thing[3] + .02 if thing else 0
    z = (min(1.25, max(1.0 if thing else 1.1, min(.98 / (right - left), .98 / max(.1, low - head))))) if zoom else 1
    x, half = float(xs[top].mean() / mask.shape[1]), .5 / z      # who and what the shot is about stays in it: the bear slid out at the edge on its own punchline (12-27)
    x = min(max(x, right - half), left + half) if right - left <= 2 * half else (left + right) / 2
    return z, float(x), float(max(head + (.26 if big else .31) / z, low - half))      # and its feet: three zooms cut the bear off at the waist


def seen(mask, view):
    """The subject as it stands on the screen after the punch-in, at a tenth of the size."""
    import numpy as np
    from PIL import Image
    (z, x, y), (h, w) = view, mask.shape
    k = max(W / w, H / h) * z
    left, top = min(w - W / k, max(0, x * w - W / k / 2)), min(h - H / k, max(0, y * h - H / k / 2))
    return np.asarray(Image.fromarray(mask).crop((int(left), int(top), int(left + W / k), int(top + H / k))).resize((W // 10, H // 10))) > 128


def room(body, score: bool, band=None) -> tuple[int, int, int] | None:
    """The biggest free place for a sticker: clear of the subject, the big word, the captions, the score and the app's own buttons."""
    import numpy as np
    no = body.copy()
    no[:28 if score else 16] = no[126:] = no[96:, 90:] = 1
    if band:
        no[slice(*band)] = 1
    xs = np.where(body)[1]
    middle, full = xs.mean() if len(xs) else 54, np.pad(no.astype(int).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    for w in (46, 42, 38, 34, 30):
        h, best = round(w * .9), None
        for y in range(16, 126 - h, 2):
            for x in range(4, 104 - w, 2):
                hit = (full[y + h, x + w] - full[y, x + w] - full[y + h, x] + full[y, x]) / (w * h)
                d = abs(x + w / 2 - middle) * .4 + abs(y + h / 2 - 70) * .5
                if hit < .04 and (best is None or d < best[0]):
                    best = (d, x, y)
        if best:
            return round((best[1] + w / 2) * 10), round((best[2] + h / 2) * 10), w * 10
    return None


def head(body):
    """Only the head of a body: as high as a head of its width is. Somebody close to the camera leaves no free place, and both things of an edit were dropped without a word (12-27)."""
    import numpy as np
    out, rows = np.zeros_like(body), np.where(body.any(1))[0]
    if len(rows):
        top = rows[0]
        wide = [np.ptp(np.where(r)[0]) + 1 for r in body[top + 6:top + 30] if r.any()]
        tall = int(1.5 * np.median(wide)) if wide else 30
        out[top:top + tall] = body[top:top + tall]
    return out


def outline(body) -> tuple:
    """Left, top, right, bottom of a mask, 0 to 1; () when it is empty."""
    import numpy as np
    ys, xs = np.where(body)
    h, w = body.shape
    return (round(xs.min() / w, 3), round(ys.min() / h, 3), round((xs.max() + 1) / w, 3), round((ys.max() + 1) / h, 3)) if len(xs) else ()


def eased(q: float) -> float:
    q = min(1, max(0, q))
    return 8 * q ** 4 if q < .5 else 1 - 8 * (1 - q) ** 4


def camera(s: dict, t: float) -> tuple[float, float, float]:
    """The punch-in at a moment, the same sum as in edit.html."""
    v = [1, .5, .5]
    for at, *to in s["view"]:
        k = eased((t - at) / .3)
        v = [a + (b - a) * k for a, b in zip(v, to, strict=True)]
    return v[0] * (1 + .012 * (t - s["at"])), v[1], v[2]


def wide(text: str) -> float:
    """How wide a big word is, in heights of its font, as edit.html sets it. A guess of .64 a letter let HONORED run out of the picture (12-27)."""
    from PIL import ImageFont
    font = ImageFont.truetype(os.path.join(RENDER, "archivo.woff2"), 200)
    font.set_variation_by_axes([900, 100])
    return font.getlength(text) / 200 - .04 * len(text)


def pale(picture, b: dict) -> bool:
    """Whether white letters are lost on what is behind a big word: ON DUTY stood on the bright window of a train (12-28)."""
    import numpy as np
    h, w = picture.shape[:2]
    k, half = w / W, wide(b["text"]) * b["size"] / 2
    at = picture[max(0, int((b["y"] - .74 * b["size"]) * k)):int(b["y"] * k) + 1, max(0, int((b["x"] * W - half) * k)):int((b["x"] * W + half) * k) + 1]
    return at.size > 0 and float((np.asarray(at) > 165).mean()) > .3


def free(b: dict, cover, views: list[tuple[float, float, float]], roof: int) -> dict | None:
    """A place where nothing hides a big word in any frame: `cover` is where the subject ever is (192 x 108), `views` the camera of every frame. It moves first, then shrinks."""
    import numpy as np
    lo, hi, top = 0, W, 0
    for z, x, y in views:
        left, high = (min(1 - 1 / z, max(0, q - .5 / z)) for q in (x, y))
        lo, hi, top = max(lo, left * W + 45 / z), min(hi, left * W + (W - 45) / z), max(top, high * H + roof / z)
    each = wide(b["text"])
    for size in range(int(min(310, max(b["size"], 210))), 109, -8):
        w, h, best = each * size, .74 * size, None
        if w > hi - lo:
            continue
        for y in np.arange(top + h, 1200, 12):
            for x in np.linspace(lo + w / 2, hi - w / 2, 7):
                if not cover[int((y - h - 8) / 10):int((y + 10) / 10) + 1, int((x - w / 2) / 10):int((x + w / 2) / 10) + 1].any():
                    d = abs(x - W / 2) + .6 * abs(y - b["y"])
                    if best is None or d < best[0]:
                        best = d, x, y
        if best:
            return {**b, "x": round(best[1] / W, 3), "y": round(best[2]), "size": size}
    return None


def over(body, text: str = "", thing=()) -> int:
    """How far down the hook stands, in pixels: at the top, or on the chest of somebody whose head is there. Never on a face, on the captions, or, where it can be helped, on the product."""
    face, tall = head(body), 27 if "\n" in text or len(text) > 44 else 20
    both = face.copy()
    if thing:
        both[int(thing[1] * 192):int(thing[3] * 192) + 1, int(thing[0] * 108):int(thing[2] * 108) + 1] = True
    return next((y for no in (both, face) for y in range(190, 950, 30) if (y < 260 or y > 700) and not no[y // 10 - 1:y // 10 + tall, 8:100].any()),
                # no room: over the hair or the chest, where it hides less. Always the chest, and it lay on his mouth while he spoke (12-29)
                min((150, 940), key=lambda y: face[y // 10 - 1:y // 10 + tall, 8:100].sum()))


# ---- the time line

def timeline(e: dict, frames) -> dict:
    """Shots, captions and sounds in seconds of the finished video. `frames(clip)` says how many pictures a clip has."""
    fast, words, t = e["faster"], e["words"], 0.0
    out: dict = {"accent": e["accent"], "key": e["key"], "look": e.get("look") or e.get("captions", "plain"), "faces": e.get("faces", []), "shots": [], "caps": [], "score": [], "sounds": []}
    voice = []
    for s in e["shots"]:
        start, end, at = t, t + s.get("seconds", 0), {}
        if "line" in s:
            ws, b = said(e, s), s["line"][1]
            first = ws[0][1]
            go = lambda x, start=start, first=first: start + .08 + (x - first) / fast  # noqa: E731
            at = {norm(w[0]): go(w[1]) for w in reversed(ws)}
            last = min(ws[-1][2] + .12, words[b][1] - .02) if b < len(words) else ws[-1][2] + .25
            voice.append((max(0, first - .04), last, start + .08 - .04 / fast))
            end, row = max(end, go(ws[-1][2]) + s.get("after", .12)), []
            for i, (w, p, q) in enumerate(ws):
                if row and wide(" ".join([*(x["word"] for x in row), w])) * CAPTION > W - 80:      # "Rating my boyfriend's" ran out of the picture (12-28)
                    row[-1]["to"] = go(p)
                    out["caps"].append(row)
                    row = []
                row.append({"word": w, "at": go(p), "key": norm(w) in s.get("key", [])})
                if len(row) >= 3 or sum(len(x["word"]) for x in row) >= 13 or re.search(r"[.!?,]$", w) or i + 1 == len(ws):
                    row[-1]["to"] = go(ws[i + 1][1]) if i + 1 < len(ws) and ws[i + 1][1] - q < .35 else min(end, go(q) + .35)
                    out["caps"].append(row)
                    row = []
        T = lambda x, at=at, start=start: at[x] if isinstance(x, str) else start + x      # noqa: E731  a time is a word of the line, or seconds into the shot
        o = {"clip": s["clip"], "frames": frames(s["clip"]), "from": s.get("from", 0), "at": start, "view": [[T(v[0]), *v[1:]] for v in s.get("view", [])]}
        for k in ("behind", "pops", "spot"):
            o[k] = [{**x, "at": T(x["at"]), "to": T(x["to"]) if "to" in x else end} for x in s.get(k, [])]
        o["spot"] = next(iter(o["spot"]), None)
        out["shots"].append({**o, **{k: s[k] for k in ("freeze", "poster", "stamp", "hook", "turn") if k in s}})
        out["sounds"] += [[name, T(x), loud] for name, x, loud in s.get("sounds", [])]
        if "score" in s:
            out["score"].append({"at": T(s["score"][0]), "a": s["score"][1], "b": s["score"][2]})
        t = end
    out["said"] = round(t - next((s.get("after", .12) for s in reversed(e["shots"]) if "line" in s), 0), 3)      # where the last word ends
    t += e.get("hold", 0)
    for i, x in enumerate(out["score"]):
        x["to"] = out["score"][i + 1]["at"] if i + 1 < len(out["score"]) else t
    out["seconds"] = round(t, 3)
    return {"data": out, "voice": voice}


def remembered(home: str) -> list[dict]:
    try:
        with open(os.path.join(home, "edits.jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError):
        return []


def read(name: str) -> str:
    with open(os.path.join(SKILL, "references", name), encoding="utf-8") as f:
        return f.read().strip()


def taste(home: str) -> str:
    """How to choose, and above it what the owner said about earlier videos."""
    text = read("taste.md")
    try:
        with open(os.path.join(home, "taste.md"), encoding="utf-8") as f:
            return f"{text}\n\nWhat the owner of the channel said (counts more than everything above):\n{f.read().strip()}"
    except OSError:
        return text


class Edit:
    def __init__(self, run: str, home: str, say=print):
        self.run, self.home, self.say = os.path.abspath(run), home, say
        self.dir, self.cfg = os.path.join(self.run, "edit"), media.config(home)
        self.ffmpeg = find_ffmpeg(self.cfg)
        self.name = os.path.basename(os.path.dirname(self.run))
        os.makedirs(self.dir, exist_ok=True)

    def at(self, *p: str) -> str:
        return os.path.join(self.dir, *p)

    def has(self, *p: str) -> bool:
        return os.path.isfile(self.at(*p))

    def load(self, name: str) -> dict:
        with open(self.at(name), encoding="utf-8") as f:
            return json.load(f)

    def save(self, name: str, d) -> None:
        from .state import _atomic_write
        _atomic_write(self.at(name), json.dumps(d, ensure_ascii=False, indent=1))

    def ff(self, *a: str) -> bytes:
        return subprocess.run([self.ffmpeg, "-v", "error", "-y", *a], check=True, capture_output=True, stdin=subprocess.DEVNULL).stdout

    def ff_in(self, sound, to: str) -> None:
        subprocess.run([self.ffmpeg, "-v", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "-", "-c:a", "pcm_f32le", to], input=sound.astype("<f4").tobytes(), check=True, capture_output=True)

    def turn(self, doing: str):
        return gpu.model_turn(self.home, timeout=6 * 3600, soon=True, who="Vault Studio", doing=doing)

    def start(self) -> None:
        """The words with their times and the shot each belongs to."""
        import numpy as np

        from . import hear, spoken
        with open(os.path.join(self.run, "brief.json"), encoding="utf-8") as f:
            b = json.load(f)
        told, said_, rate = {}, {i: " ".join(x["line"].split()) for i, x in enumerate(b.get("brief", b)["shots"]) if x.get("line")}, spoken.RATE
        with contextlib.suppress(OSError):                # a film where people only speak in the picture has no narrator
            with open(os.path.join(self.run, "voice.json"), encoding="utf-8") as f:
                v = json.load(f)
            told = {n: (line, *span) for line, n, span in zip(v["lines"], v["shots"], v["spans"], strict=True)}
        python, models = hear._paths(self.cfg)[:2]

        def listen(sound: str) -> list:
            p = subprocess.run([python, "-c", HEAR, models, sound], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
            return json.loads(p.stdout.strip().splitlines()[-1])
        # one track in the order of the shots: the narrator's lines and what somebody says in the picture. Those were left out of the edit, with their shots (12-28)
        heard, narrator = (listen(w := os.path.join(self.run, "voice.wav")), spoken.pcm(self.ffmpeg, w)) if told else ([], None)
        words, shots, track, t = [], [], [], 0.0
        for n in sorted({*told, *said_}):
            clip, k = f"shot{n + 1}", len(words)
            if n in told:
                ws, sound = align(told[n][0], heard, *told[n][1:]), narrator
            else:
                sound = spoken.pcm(self.ffmpeg, film := os.path.join(self.run, clip + ".mp4"))
                spoken.save(self.ffmpeg, self.at(f"{clip}.wav"), sound)
                ws = align(said_[n], listen(self.at(f"{clip}.wav")), 0, len(sound) / rate)
                ws[0][1] = begins(sound, rate, *ws[0][1:])
                last = f"PTS/{FASTER}"
                if n == max({*told, *said_}):             # the last look lasts: what was filmed after the word, slower, instead of a frozen face
                    z = (ws[-1][2] + .12 - max(0, ws[0][1] - .08 * FASTER)) / FASTER
                    last = f"if(gt(T/{FASTER},{z:.3f}),({z:.3f}+(T/{FASTER}-{z:.3f})*{min(2.2, max(1, 1.2 / max(.1, len(sound) / rate / FASTER - ws[-1][2] / FASTER - .12))):.2f})/TB,PTS/{FASTER})"
                # faster like the voice, picture and sound together, or the lips are late; it begins .08 s before the first word, where the time line puts it, and holds its last picture: a take that ended with the word had none for the pause (12-28)
                self.ff("-ss", f"{max(0, ws[0][1] - .08 * FASTER):.3f}", "-i", film, "-an", "-vf", f"setpts=PTS-STARTPTS,setpts='{last}',fps={FPS},tpad=stop_mode=clone:stop_duration=1", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", os.path.join(self.run, f"said{n + 1}.mp4"))
                clip = f"said{n + 1}"
            a, z = max(0, ws[0][1] - .15), ws[-1][2] + .2
            piece = sound[int(a * rate):int(z * rate)]
            loud = np.sqrt(np.mean(piece[np.abs(piece) > np.abs(piece).max() * .1] ** 2)) or 1
            track.append(piece * .12 / loud)
            words += [[w, round(p - a + t, 3), round(q - a + t, 3)] for w, p, q in ws]
            t += len(piece) / rate
            shots.append({"clip": clip, "line": [k, len(words)], "after": .3, **({"speaks": True} if n in said_ else {})})
        spoken.save(self.ffmpeg, self.at("voice.wav"), np.concatenate(track))
        shots[-2 if len(shots) > 1 else -1]["after"] = .55                          # one long pause, before the punchline; after every line it was slow
        shots[-1]["after"] = .35
        self.save("start.json", {"faster": FASTER, "hold": .95, "accent": "#d3232a", "key": "#ffd23f", "words": words, "shots": shots})

    def picture(self, s: dict, t: float, wide: int = 540):
        from PIL import Image
        return Image.open(io.BytesIO(self.ff("-ss", f"{max(0, t):.2f}", "-i", os.path.join(self.run, s["clip"] + ".mp4"), "-frames:v", "1", "-vf", f"scale={wide}:-2", "-f", "image2pipe", "-c:v", "png", "-"))).convert("RGB")

    def plan(self) -> dict:
        """The model's ideas, asked again until they can be shown and a stranger finds the line of every thing."""
        from PIL import Image
        e, used, strips = self.started(), [u for u in remembered(self.home) if u.get("film") != self.name], []
        for s in e["shots"]:
            f = [self.picture(s, s["len"] * k) for k in (.05, .5, .9)]
            im = Image.new("RGB", (sum(x.width for x in f), f[0].height))
            for i, x in enumerate(f):
                im.paste(x, (i * x.width, 0))
            strips.append(png(im))
        recent = ("The last videos already had these, so take others. Cards: " + (", ".join(sorted({u["card"] for u in used[-2:] if u.get("card")})) or "none")
                  + ". Things: " + (", ".join(sorted({x for u in used[-3:] for x in u.get("things", [])})) or "none")
                  + ". Looks: " + ", ".join(u.get("look") or u.get("captions", "plain") for u in used[-3:]) + ".\n") if used else ""
        wish = f"The owner asked for: {self.told('wish')}\nWhat this says about the look counts more than everything above.\n" if self.told("wish") else ""
        try:                                             # the joke first, chosen out of six; the first one that comes to mind is everybody's
            j = answer(media.see(qa.VLM, PITCH.format(taste=taste(self.home), lines=lines(e), looks=read("looks.md"), wish=wish, recent=recent), strips, side=1024, max_tokens=3500, temperature=1.0, effort="high"))
            own = j["pitches"][int(j["best"]) - 1]
            pitch = f"The joke is chosen, build everything on it: it is as if {str(own['as_if']).removeprefix('It is as if ')} Its best moments: {'; '.join(map(str, own['moments']))}. What the film is about: {j.get('heart')}\n" + (f"Its look is chosen too: {j['look']}\n" if j.get("look") in LOOKS else f"The looks there are: {', '.join(LOOKS)}\n")
            self.save("pitches.json", j)
            self.say(f"The joke: {own['as_if']}")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            pitch = f"The looks there are:\n{read('looks.md')}\n"
        ask, more, best = ASK.format(taste=taste(self.home), lines=lines(e), recent=recent, pitch=pitch, wish=wish), "", None
        blind = lambda text: media.see(qa.VLM, text, [], max_tokens=2500, temperature=.2)  # noqa: E731
        for k in range(4):
            text = media.see(qa.VLM, ask + more, strips, side=1024, max_tokens=3500, temperature=1.0)
            try:
                p = answer(text)
                p["hook"] = self.told("hook") or p.get("hook")
                p["look"] = self.told("look") or p.get("look")
                bad = rules(e, p, used, self.told("wish"))
                if self.told("hook"):                          # written before the edit: the model was asked four times to shorten what it may not change (12-29)
                    bad = [b for b in bad if not b.startswith("the hook")]
            except ValueError as x:
                p, bad = None, [str(x)]
            except (TypeError, AttributeError, KeyError):        # "card": "none"
                p, bad = None, ["that was not the form asked for: null where there is nothing, an object or a list where the form has one"]
            gone = lost(e, p, blind) if p and not bad else []
            score = (len(bad), len(gone))
            if p and len(p.get("shots") or []) == len(e["shots"]) and (best is None or score < best[0]):
                best = score, p, gone
            self.say(f"Plan {k + 1}: {(p or {}).get('idea')} {bad or ''} {('nobody could place ' + ', '.join(str(n) for _, n in gone)) if gone else ''}")
            if not bad and not gone:
                break
            bad += [f"nobody could tell why the {n} pops up at line {i + 1}: take an object that belongs to that line and to no other, or null" for i, n in gone]
            more = f"\n\nYou answered:\n{text}\nPut right and keep what is good: " + "; ".join(bad)
        if not best:
            raise RuntimeError("the model gave no plan that can be shown")
        for i, _ in best[2]:                              # no thing is better than one that could stand anywhere
            best[1]["shots"][i]["thing"] = None
        self.save("plan.json", best[1])
        return best[1]

    def told(self, what: str) -> str:
        """What came with the story: its own opening line ("hook") counts more than the model's, and what the owner asked for ("wish") or chose in the app ("look") more than its taste."""
        try:
            with open(os.path.join(os.path.dirname(self.run), "story.json"), encoding="utf-8") as f:
                return str(json.load(f).get(what) or "")
        except (OSError, ValueError):
            return ""

    def started(self) -> dict:
        e = self.load("start.json")
        for s in e["shots"]:
            ws = said(e, s)
            s["len"] = (ws[-1][2] - ws[0][1]) / e["faster"] + s["after"]
        return e

    def product(self, picture, clip: str = "") -> tuple:
        """The box of the film's product in a picture, () without one. The cut-out model sees only the person beside it. Where its colour can't tell, the box the 3D
        plan has in the shot of `clip`: with a red wall in the room four zooms cut the red bear in half (12-28)."""
        from PIL import Image

        from .placement import found
        try:
            with Image.open(os.path.join(self.run, "ware-1.png")) as ware, Image.open(os.path.join(self.run, "place.png")) as place:
                box = found(ware, place, picture)
            if box is None and (n := re.search(r"\d+", os.path.basename(clip))):
                with open(os.path.join(self.run, "view.json"), encoding="utf-8") as f, open(os.path.join(self.run, "brief.json"), encoding="utf-8") as g:
                    seen, b = json.load(f)[int(n[0]) - 1]["view"]["things"], json.load(g)
                thing = b.get("brief", b)["props"][0]["thing"]
                box = next((t["box"] for t in seen if t["thing"] == thing and t.get("box")), ())
            return tuple(box or ())
        except (OSError, ValueError, LookupError):
            return ()

    def place(self, p: dict, cut) -> None:
        """Where and when everything stands. `cut(picture)` gives the mask of its subject."""
        import numpy as np
        e, out, props, card = self.started(), [], {}, p.get("card")
        score = p.get("score") if all(isinstance((p.get("score") or {}).get(k), dict) for k in ("left", "right")) else None
        points = {int(x[0]): x for x in (score or {}).get("points", []) if len(x) == 4}
        first, masks = min(points, default=99), []
        for i, (s, o) in enumerate(zip(e["shots"], p["shots"], strict=True)):
            at = moment(e, s, o) if o["thing"] else s["len"] / 2
            m0, m1, m2 = masks_ = [cut(self.picture(s, t)) for t in (.1, min(s["len"] - .1, at + .3), max(.2, s["len"] - .1))]
            masks.append(masks_)
            here = self.product(self.picture(s, min(s["len"] - .1, at + .3)), s["clip"])
            v, zoom = punch(m1, o["big"], o["zoom"], here), when(e, s, o["zoom"]) if o["zoom"] else 99
            q = {**{k: x for k, x in s.items() if k != "len"}, "key": [norm(o["key"])] if o["key"] else []}
            q["off"] = [list(b) for b in (outline(head(seen(m0, (1, .5, .5)))), here) if b]
            if i == 0 and p.get("hook"):
                q["hook"] = {"text": p["hook"], "y": over(seen(m0, (1, .5, .5)) | seen(m1, (1, .5, .5)), p["hook"], here), "to": 3.4 if "\n" in p["hook"] else 2.8}        # two lines take longer to read
            if o.get("stamp"):
                q["stamp"] = o["stamp"]
            if i + 1 == p.get("turn"):
                q["turn"] = True
            if (one := p.get("spot")) and i + 1 == int(one["shot"]) and not o["thing"] and not o["big"]:
                at_ = min(when(e, s, one["at"]) or .3, max(.2, s["len"] - 1.3))
                q["spot"] = [{"at": round(at_, 3), "to": round(min(s["len"], at_ + 1.35), 3), "name": str(one["name"]).upper(), "fact": str(one["fact"]).upper(), "y": over(seen(m1, v if zoom <= at_ + .1 else (1, .5, .5)), one["name"])}]
            if o["zoom"]:
                q["view"] = [[norm(o["zoom"]), *(round(x, 3) for x in v)]]
            if o["big"]:
                text = str(o["big"]).upper()
                q["behind"] = [{"at": -.35 if i == 0 else 0, **({"to": norm(o["zoom"])} if zoom != 99 and zoom > .6 else {}), "text": text, "x": .5, "y": 420, "size": min(310, round(1500 / max(3, len(text))))}]
            if o["thing"]:
                view = v if zoom <= at + 1 else (1, .5, .5)
                top = i + 1 >= first or bool(o.get("stamp"))
                stays = o["big"] and not (q["behind"][0].get("to") and zoom <= at + .1)
                both, band = (seen(m1, view), seen(m2, v)), (13, 50) if stays else None
                spot = room(both[0] | both[1], top, band) or room(head(both[0]) | head(both[1]), top, band)      # beside the person, else on the chest
                if spot:
                    name = norm(o["thing"].get("name")) or f"thing{i + 1}"
                    props[name] = object_of(o["thing"])
                    q["pops"] = [{"prop": name, "at": at, "x": spot[0], "y": spot[1], "w": spot[2], "fit": True, "turn": (-8, 8)[spot[0] > 540]}]
            if i + 1 in points and when(e, s, points[i + 1][1]) is not None:
                x = points[i + 1]
                q["score"], q["sounds"] = [norm(x[1]), int(x[2]), int(x[3])], [["tick", norm(x[1]), .4]]
            out.append(q)
            if card and int(card["after"]) == i + 1:
                ys, xs = np.where(m0 > 128)
                face = [.2, .1, .6]
                if len(ys):
                    top, side = ys < ys.min() + (ys.max() - ys.min()) * .35, min(1, max(.3, (xs.max() - xs.min()) / m0.shape[1] * .8))
                    face = [round(min(1 - side, max(0, float(xs[top].mean()) / m0.shape[1] - side / 2)), 3), round(max(0, ys.min() / m0.shape[0] - .03), 3), round(side, 2)]
                up = card["kind"] in ("badge", "wanted")
                rows = [str(x).upper() if up else str(x) for x in card["lines"]]
                out.append({"clip": s["clip"], "freeze": .1, "seconds": 2.0 if up else 2.5, "sounds": [["tick", round(.2 + .6 * k, 2), .5] for k in range(len(rows))] if card["kind"] == "chat" else [["tick", round(.25 + .55 * k, 2), .5] for k in range(len(rows))] if card["kind"] == "lock" else [["thud", .12, .6]],
                            "poster": {"kind": card["kind"], "title": str(card["title"]) if card["kind"] in ("list", "chat", "notes", "lock", "search") else str(card["title"]).upper(), "lines": rows, "text": rows[0], "reward": rows[1], "face": face}})
        faces = []
        for side, ground in (("left", "#f0b53c"), ("right", "#7fa8c9")) if score else ():
            i = min(len(masks), max(1, int(score[side].get("shot") or 1))) - 1
            m, s = masks[i][2], e["shots"][i]
            ys, xs = np.where(m > 128)
            if len(ys):
                top = ys < ys.min() + (ys.max() - ys.min()) * .35
                w = min(.6, max(.25, (xs[top].max() - xs[top].min()) / m.shape[1] * 1.15))
                faces.append({"name": str(score[side].get("name")).upper()[:6], "clip": s["clip"], "frame": int(max(.2, s["len"] - .1) * FPS) + 1, "x": round(max(0, float(xs[top].mean()) / m.shape[1] - w / 2), 3),
                              "y": round(max(0, ys.min() / m.shape[0] - .02), 3), "side": round(w, 2), "ground": ground})
        if score and len(faces) < 2:
            for q in out:
                q.pop("score", None)
        if card and card["kind"] in PAPER:
            props["paper"] = "|" + PAPER[card["kind"]] + ", seen straight from the front"
        self.save("edit.json", {**{k: x for k, x in e.items() if k != "shots"}, "look": p.get("look") if p.get("look") in LOOKS else "plain", "shots": out, "props": props, "faces": faces if len(faces) == 2 else []})

    def comfy(self, doing: str, work) -> None:
        with self.turn(doing):
            media.unload_llms()
            c = media.Comfy(self.cfg)
            c.start()
            try:
                work(c)
            finally:
                c.free()
                media._stop_later()

    def cutter(self, c):
        """Masks of the subject, by the local cut-out model."""
        import numpy as np
        from PIL import Image

        from . import workflows as wf
        return lambda im: np.asarray(Image.open(io.BytesIO(c.fetch(c.run(wf.cutout_mask(c.upload(png(im), "edit-cut.png")))[0]))).convert("L").resize(im.size))

    def lay(self) -> None:
        """The time line, the sound, and everything the page needs: frames, cut-outs, stickers. At the end no big word is hidden in any frame."""
        import numpy as np
        from PIL import Image

        e = self.load("edit.json")
        for clip in {s["clip"] for s in e["shots"]}:
            if not self.has(clip, "001.jpg"):             # a second more than the clip has: a cut may ask for a frame past the end
                os.makedirs(self.at(clip), exist_ok=True)
                self.ff("-i", os.path.join(self.run, clip + ".mp4"), "-vf", f"scale={W}:-2,tpad=stop_mode=clone:stop={FPS}", "-r", str(FPS), "-q:v", "2", self.at(clip, "new%03d.jpg"))
                for x in sorted((x for x in os.listdir(self.at(clip)) if x.startswith("new")), reverse=True):      # 001.jpg last: it says that all are there
                    os.replace(self.at(clip, x), self.at(clip, x[3:]))
        t = timeline(e, lambda clip: sum(bool(re.fullmatch(r"\d{3}\.jpg", x)) for x in os.listdir(self.at(clip))))
        d = t["data"]
        self.sound(e, d, t["voice"])
        need = {(a["clip"], a["frame"]) for a in d["faces"]}
        for s in d["shots"]:
            for b in [*s["behind"], *([s["spot"]] if s.get("spot") else [])]:
                need |= {(s["clip"], k) for _, k in self.frames(s, b)}
        need = sorted(x for x in need if not self.has(x[0], f"c{x[1]:03}.webp"))
        things = self.undrawn(e["props"])

        def draw(c) -> None:
            cut = self.cutter(c)
            for clip, k in need:
                im = Image.open(self.at(clip, f"{k:03}.jpg")).convert("RGB")
                im.putalpha(Image.fromarray(cut(im)))
                whole(im, self.at(clip, f"c{k:03}.webp"), 92)
            for name, what in things.items():
                w, h = (832, 1088) if what.startswith("|") else (1024, 1024)
                for k in range(TRIES):
                    im = Image.open(io.BytesIO(c.fetch(c.run(picture(self.cfg, OBJECT.format(what.lstrip("|")), w, h, 7 + k))[0]))).convert("RGB")
                    m = Image.fromarray(cut(im))
                    im.putalpha(m)
                    if box := m.point(lambda q: 255 if q > 40 else 0).getbbox():
                        whole(im.crop(box), self.at(f"try-{name}-{k + 1}.webp"), 94)
        if need or things:
            self.comfy(f"{self.name}: what pops up in the edit", draw)
        for name in self.choose(things) if things else ():      # no thing is better than a broken one
            self.say(f"No picture of the {name} was good: left out")
            for s in [*e["shots"], *d["shots"]]:
                s["pops"] = [x for x in s.get("pops", []) if x["prop"] != name]
            if name == "paper":
                raise RuntimeError("no picture of the card's paper was good")
        self.save("edit.json", e)
        for i, s in enumerate(d["shots"]):
            keep = []
            for b in s["behind"]:
                cover, views, score = np.zeros((192, 108), bool), [], bool(s.get("stamp"))
                for moment_, k in self.frames(s, b):
                    cover |= np.asarray(Image.open(self.at(s["clip"], f"c{k:03}.webp")).getchannel("A").resize((108, 192))) > 90
                    views.append(camera(s, moment_))
                    score = score or any(q["at"] <= moment_ for q in d["score"])
                if spot := free(b, cover, views, 305 if score else 150):
                    k = self.frames(s, b)[len(views) // 2][1]
                    keep.append({**spot, "colour": e["accent"]} if pale(np.asarray(Image.open(self.at(s["clip"], f"{k:03}.jpg")).convert("L")), spot) else spot)
                else:
                    self.say(f"Shot {i + 1}: no free place for {b['text']}, left out")
            s["behind"] = keep
        with open(self.at("edit.data.js"), "w", encoding="utf-8") as f:
            f.write("const EDIT = " + json.dumps(d) + ";")

    def known(self, picture: bytes, what: str) -> bool:
        """Whether somebody who is not told what it is sees what it is. Told "an egg timer", the model passed a red egg without a dial (12-27)."""
        try:
            name = str(answer(media.see(qa.VLM, NAMED, [picture], side=768, max_tokens=800, temperature=.1)).get("name") or "")
            ok = bool(name) and answer(media.see(qa.VLM, SAME.format(name=name, what=what), [], max_tokens=800, temperature=.1)).get("same") is True
        except ValueError:
            name, ok = "", False
        if not ok:
            self.say(f"Meant as {what[:60]}, seen as {name[:60] or 'nothing'}: not taken")
        return ok

    def choose(self, things: dict) -> list[str]:
        """The model looks at the tries of each thing, cut out on a ground that shows every hole, and takes the best. Back come the things none was good of."""
        from PIL import Image
        bad = []
        with self.turn(f"{self.name}: choosing the best pictures"):
            for name, what in things.items():
                tries = [f for f in (self.at(f"try-{name}-{k + 1}.webp") for k in range(TRIES)) if os.path.isfile(f)]
                shown = []
                for f in tries:
                    im = Image.open(f).convert("RGBA")
                    ground = Image.new("RGB", (im.width + 80, im.height + 80), (255, 0, 200))
                    ground.paste(im, (40, 40), im)
                    shown.append(png(ground))
                try:
                    good = [int(x) for x in answer(media.see(qa.VLM, DRAWN.format(n=len(shown), what=what.lstrip("|")), shown, side=768, max_tokens=2000, temperature=.1)).get("good") or []]
                    good = [x for x in good if 0 < x <= len(tries)]
                    if not what.startswith("|"):
                        good = next(([x] for x in good if self.known(shown[x - 1], what)), [])
                except (ValueError, TypeError):
                    good = []
                except httpx.TimeoutException:                 # one look that hung threw away an edit of two hours (12-30)
                    self.say(f"The model did not answer about the {name}")
                    good = []
                if good:
                    shutil.copyfile(tries[good[0] - 1], self.at(f"prop-{name}.webp"))
                    self.save("drawn.json", {**self.drawn(), name: what})
                else:
                    bad.append(name)
            media.unload_llms()
        return bad

    def drawn(self) -> dict:
        return self.load("drawn.json") if self.has("drawn.json") else {}

    def undrawn(self, props: dict) -> dict:
        """What has to be drawn: a new description under an old name too, or yesterday's red blanket pops up for today's brown one (12-27)."""
        old = self.drawn()
        return {k: v for k, v in props.items() if old.get(k) != v or not self.has(f"prop-{k}.webp")}

    @staticmethod
    def frames(s: dict, b: dict) -> list[tuple[float, int]]:
        """The moments a big word stands, and the picture of the clip each shows."""
        a, z = max(b["at"], s["at"]), b["to"]
        return [(a + i / FPS, max(1, min(s["frames"], int((s["from"] + a + i / FPS - s["at"]) * FPS + 1e-4) + 1))) for i in range(int((z - a) * FPS) + 1)]

    def sound(self, e: dict, d: dict, voice: list) -> None:
        """The narrator a little faster, the music under it, started so that its strongest beats fall on the cuts and the things."""
        import numpy as np
        t, music, fast = d["seconds"], os.path.join(self.run, "music.mp3"), e["faster"]
        pcm = np.frombuffer(self.ff("-i", music, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"), np.int16).astype(float)
        loud = np.log1p(np.sqrt((pcm[:len(pcm) // 160 * 160].reshape(-1, 160) ** 2).mean(1)))
        rise = np.maximum(0, np.diff(loud, prepend=loud[0]))
        hits = [s["at"] + (.12 if "poster" in s else 0) for s in d["shots"][1:]] + [p["at"] for s in d["shots"] for p in s["pops"]]
        near = lambda i: rise[max(0, i - 1):i + 2].max() if 0 <= i < len(rise) else 0  # noqa: E731
        lead = max(range(min(100, max(1, len(rise) - int(t * 50) - 3))), key=lambda k: sum(near(k + round(h * 50)) for h in hits)) / 50
        # the music stops on its strongest beat after the last word and rings out. All reels broke off .6 s after the word, the song wherever it was: "awkward ending or cut" (owner, 12-29)
        after = max(min(d.get("said", t - .6), t - .4), t - 1.3)              # a last picture held for longer keeps its music: a quiet film ended in 1.5 s of nothing (12-30)
        stop = min(t - .15, max((after + .15 + k / 50 for k in range(26)), key=lambda x: near(round((lead + x) * 50))) + .22)
        self.ff("-ss", f"{lead:.2f}", "-stream_loop", "-1", "-i", music, "-af", f"aresample=48000,aformat=sample_fmts=flt:channel_layouts=stereo,atrim=0:{stop:.3f},loudnorm=I=-24,aresample=48000", "-c:a", "pcm_f32le", "-y", self.at("bed.wav"))
        bed = np.frombuffer(self.ff("-i", self.at("bed.wav"), "-f", "f32le", "-ac", "2", "-ar", "48000", "-"), np.float32).reshape(-1, 2)
        self.ff_in(ring(bed, 48000, t), self.at("bed.wav"))
        g = [f"[0]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,aresample=48000,atempo={fast},afade=t=in:d=0.02,adelay={max(0, c) * 1000:.0f}:all=1[v{i}]" for i, (a, b, c) in enumerate(voice)]
        g += ["".join(f"[v{i}]" for i in range(len(voice))) + f"amix=inputs={len(voice)}:normalize=0,highpass=f=80,acompressor=threshold=0.1:ratio=3:attack=5:release=80,loudnorm=I=-15:TP=-2,aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{t:.3f},asplit[v][k]",
              "[1]aformat=channel_layouts=stereo[m]",
              "[m][k]sidechaincompress=threshold=0.03:ratio=4:attack=20:release=250[d]", "[v][d]amix=inputs=2:normalize=0[a]"]
        self.ff("-i", self.at("voice.wav"), "-i", self.at("bed.wav"), "-filter_complex", ";".join(g), "-map", "[a]", "-t", f"{t:.3f}", self.at("sound.wav"))

    def render(self, to: str) -> None:
        shutil.copyfile(os.path.join(SKILL, "scripts", "edit.html"), self.at("edit.html"))
        for font in ("archivo.woff2", "newsreader.woff2"):
            shutil.copyfile(os.path.join(RENDER, font), self.at(font))
        new = self.at("new.mp4")
        if os.path.isfile(new):
            os.remove(new)
        p = subprocess.run([sys.executable, os.path.join(RENDER, "render.py"), self.at("edit.html"), new, "--audio", self.at("sound.wav"), "--fps", str(FPS)], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        with open(self.at("edit.data.js"), encoding="utf-8") as f:
            seconds = json.loads(f.read()[len("const EDIT = "):-1])["seconds"]
        from .film import length
        if not os.path.isfile(new) or abs(length(self.ffmpeg, new) - seconds) > .3:      # a render that broke off left a file that would not open (12-27)
            raise RuntimeError("the render broke off: " + (p.stderr or p.stdout)[-400:])
        os.replace(new, self.at(to))

    def review(self) -> int:
        """The model watches its own video and puts right what is off. Returns how much changed."""
        from PIL import Image
        with open(self.at("edit.data.js"), encoding="utf-8") as f:
            d = json.loads(f.read()[len("const EDIT = "):-1])
        e, seen_ = self.load("edit.json"), []
        for i, s in enumerate(d["shots"]):
            end = d["shots"][i + 1]["at"] if i + 1 < len(d["shots"]) else d["seconds"]
            line = " ".join(w["word"] for c in d["caps"] for w in c if s["at"] - .01 <= w["at"] < end)
            if s.get("poster"):
                seen_.append((i, "poster", "", s["at"] + 1.6, f"the {s['poster']['kind']} card", line))
            seen_ += [(i, "behind", b["text"], max(b["at"], 0) + .5, f"the big word {b['text']}", line) for b in s["behind"]]
            if o := s.get("spot"):
                seen_.append((i, "spot", o["name"], o["at"] + .8, f"the film stands still and names somebody: {o['name']}, {o['fact']}", line))
            seen_ += [(i, "pops", p["prop"], min(p["at"] + .5, p["to"] - .15), f"the {p['prop']} that pops up", line) for p in s["pops"]]
        look = lambda t: png(Image.open(io.BytesIO(self.ff("-ss", f"{t:.2f}", "-i", self.at("first.mp4"), "-frames:v", "1", "-vf", "scale=432:-2", "-f", "image2pipe", "-c:v", "png", "-"))))  # noqa: E731
        what = "\n".join(f'{n}. {x[4]}, while the narrator says "{x[5]}"' for n, x in enumerate(seen_, 1))
        with self.turn(f"{self.name}: the editor watches its own video"):
            text = media.see(qa.VLM, REVIEW.format(taste=taste(self.home), n=len(seen_), what=what), [look(x[3]) for x in seen_], side=768, max_tokens=3500, temperature=.2)
            media.unload_llms()
        with open(self.at("review.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        n = revise(e, seen_, answer(text).get("moments") or [])
        self.save("edit.json", e)
        return n

    def remember(self) -> None:
        """One line for this video: what it used, for the next one and for whoever compares it with how long people watched."""
        with open(self.at("edit.data.js"), encoding="utf-8") as f:
            d = json.loads(f.read()[len("const EDIT = "):-1])
        row = {"film": self.name, "hook": next((b["text"] for b in d["shots"][0]["behind"]), ""), "card": next((s["poster"]["kind"] for s in d["shots"] if s.get("poster")), None),
               "look": d.get("look", "plain"), "spot": any(s.get("spot") for s in d["shots"]), "score": bool(d["score"]), "things": sorted({p["prop"] for s in d["shots"] for p in s["pops"]}), "seconds": d["seconds"], "shots": len(d["shots"])}
        rows = [x for x in remembered(self.home) if x.get("film") != self.name] + [row]
        with open(os.path.join(self.home, "edits.jsonl"), "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)

    def make(self) -> str:
        if not self.has("start.json"):
            self.start()
        if not self.has("plan.json"):
            self.say("The editor looks at the film")
            with self.turn(f"{self.name}: planning the edit"):
                self.plan()
                media.unload_llms()
        if not self.has("edit.json"):
            self.comfy(f"{self.name}: measuring where there is room", lambda c: self.place(self.load("plan.json"), self.cutter(c)))
        if not self.has("first.mp4"):
            self.lay()
            self.render("first.mp4")
        if not self.has("edit.mp4"):
            if not self.has("review.txt"):
                self.say(f"The editor changed {self.review()} things after watching it")
            self.lay()
            self.render("edit.mp4")
            self.remember()
        return self.at("edit.mp4")


def revise(e: dict, seen_: list, moments: list) -> int:
    """The reviewer's answers put into the edit. A new big word may not be one the narrator says."""
    n = 0
    for m in moments:
        try:
            i, kind, name, *_ = seen_[int(m["n"]) - 1]
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        s, do, to = e["shots"][i], m.get("do"), str(m.get("to") or "")
        if do == "drop":
            if kind == "poster":
                s["gone"] = True
            else:
                s[kind] = [x for x in s[kind] if x.get("text", x.get("prop", x.get("name"))) != name]
        elif do == "change" and kind == "behind" and 0 < len(to) <= 9 and not ("line" in s and {norm(w) for w in to.split()} <= {norm(w[0]) for w in said(e, s)}):
            for b in s["behind"]:
                b.update(text=to.upper(), size=min(310, round(1500 / max(3, len(to)))))
        elif do == "change" and kind == "pops" and to:
            new = norm(m.get("name")) or f"new{i}"
            new = new if new not in e["props"] else f"{new}{i}"
            e["props"][new] = to
            for p in s["pops"]:
                p["prop"] = new
        else:
            continue
        n += 1
    e["shots"] = [s for s in e["shots"] if not s.get("gone")]
    return n


def picture(cfg: dict, say: str, w: int, h: int, seed: int) -> dict:
    """The best picture model that is switched on and can spell."""
    from . import workflows as wf
    return wf.flux3([], say, w, h, seed) if wf.flux3_ok(cfg) else wf.image(cfg, say, width=w, height=h)


def moments(folder: str) -> list[float]:
    """When something new stands on the screen, for whoever looks at the finished video. [] for a film without an edit."""
    try:
        with open(os.path.join(folder, "edit.data.js"), encoding="utf-8") as f:
            d = json.loads(f.read()[len("const EDIT = "):-1])
    except (OSError, ValueError):
        return []
    return sorted(round(x, 2) for x in [*(s["at"] + 1.6 for s in d["shots"] if s.get("poster")), *(min(p["at"] + .5, p["to"] - .1) for s in d["shots"] for p in s["pops"])])


def whole(im, path: str, quality: int) -> None:
    """A picture that is there is complete: an edit stopped while it saved one, and every later try died of the half file (12-30)."""
    im.save(path + ".new", "WEBP", quality=quality)
    os.replace(path + ".new", path)


def png(im) -> bytes:
    b = io.BytesIO()
    im.convert("RGB").save(b, "png")
    return b.getvalue()


def main() -> int:
    from .instructions import vaultone_home
    print("Done:", Edit(sys.argv[1], vaultone_home(), lambda x: print(x, flush=True)).make())
    return 0


if __name__ == "__main__":
    sys.exit(main())
