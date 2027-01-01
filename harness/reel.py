"""A video somebody sends in, taken apart, so its shape can carry a story of our own.

  1. take_apart(video) measures: where the cuts are, what is said, the tempo, the captions (rea-video, Apache-2.0, a separate program).
  2. look(...) asks a model that can see for what a ruler can't tell: size, angle, camera move, light, what each shot is for, what hooks.
  3. question(...) hands both to the film crew: the same number of shots, lengths, sizes, moves and turns; new people, place, story and words.

What carries over is the craft. Faces, words, characters, brands and the song stay with the people they belong to.
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from . import crew
from .paths import AI_DIR

# how a video can be made, and what makes it here: a camera (or a video model), or one of the styles the code-video skill draws
MADE = {"filmed": "", "simple 3d toy world": "toy town story", "low-poly 3d host at a desk": "low-poly host show", "flat vector drawing": "flat vector explainer",
        "whiteboard or marker drawing": "whiteboard doodle", "stick figures": "stick figure comedy", "paper or collage": "paper cut-out", "designed posters: cut-out photos or papers with giant words on flat colour": "motion poster", "moving words only": "kinetic type",
        "balls, dominoes, simulated physics": "physics toy", "chart or map": "data race"}
SHOTS, LONGEST = 8, 180                 # what one film plan holds; seconds of video worth taking apart
EYES = ("These are {n} pictures of one short video, one per shot, in order; each shows the start, middle and end of its shot. {said}"
        "You are a cinematographer explaining why it works. Describe what is there, not who it is: never name a real person, a brand or a film.\n"
        "Made as \"filmed\" means a camera recorded a scene; pictures laid out by a designer, with a flat background and words as part of the picture, are not filmed.\n"
        "Answer with JSON only: {{\"hook\": \"what the first two seconds do to make people stay\", \"works\": \"the one idea that makes people send it to a friend\", "
        "\"made\": \"one of: {made}\", \"real\": \"yes if it reports real events, news or facts, no if it is a made-up story\", \"story\": {{\"question\": \"what the viewer wants to know after two seconds\", \"build\": \"how it gets worse or bigger, step by step\", "
        "\"turn\": \"the moment everything changes, and at which second\", \"payoff\": \"what the ending gives\"}}, \"captions\": \"how words appear on screen, or none\", "
        "\"look\": \"medium, colours, film stock, in one line\", \"light\": \"main light, side, hard or soft, what stays dark\", "
        "\"shots\": [{{\"n\": 1, \"size\": \"one of: {sizes}\", \"angle\": \"one of: {angles}\", \"move\": \"one of: {moves}\", "
        "\"seen\": \"what happens, one line\", \"job\": \"what this shot is for\"}}]}}")
SHAPE = """

REFERENCE. The client loves a video and wants its shape, not a copy. Measured from it:
{facts}

Keep: the number of shots, their order, sizes, angles, camera moves, roughly their seconds, the light, what each shot is FOR, and where the turn comes.
Make new: the people, their looks, the place, the story, every spoken word, every prop that carries the idea. Nobody who knows the reference should
recognise a person, a line, a character or a brand from it. If the client's idea says what ours is about, that wins; otherwise invent a small, true,
human moment that works for the same reason."""


def program() -> str | None:
    exe = os.path.join(AI_DIR, "rea-video", ".venv", "Scripts" if os.name == "nt" else "bin", "rea-video" + (".exe" if os.name == "nt" else ""))
    return exe if os.path.isfile(exe) else None


def take_apart(video: str, folder: str, ffmpeg: str) -> dict:
    exe = program()
    if not exe:
        raise ValueError("the reel reader isn't installed on this PC")
    done = os.path.join(folder, "breakdown.json")
    if os.path.isfile(done):                             # tried again: three minutes of measuring are there already
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError), open(done, encoding="utf-8") as f:
            return facts(json.load(f))
    env = {**os.environ, "PATH": os.path.dirname(ffmpeg) + os.pathsep + os.environ.get("PATH", ""), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    env.pop("GEMINI_API_KEY", None)                      # it would send the video to Google
    p = subprocess.run([exe, "--lang", "en", "decompose", video, "-o", folder, "--lang", "en", "--ocr-lang", "en"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=1800, env=env)
    try:
        with open(os.path.join(folder, "breakdown.json"), encoding="utf-8") as f:
            return facts(json.load(f))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("the video could not be read: " + (p.stderr or p.stdout).strip()[-300:]) from None


def facts(b: dict) -> dict:
    """The few measurements a film crew can use, out of the reader's long report."""
    music, said = (b.get("audio") or {}).get("music") or {}, []
    for line in (b.get("speech") or {}).get("lines") or (b.get("speech") or {}).get("segments") or []:
        if isinstance(line, dict) and str(line.get("text") or "").strip():
            said.append({"at": round(float(line.get("start") or 0), 1), "text": " ".join(str(line["text"]).split())[:200]})
    shots = [{"start": round(float(s["start"]), 2), "seconds": round(float(s["end"]) - float(s["start"]), 2), "sheet": (s.get("assets") or {}).get("sheet") or ""} for s in b["shots"]]
    if not shots:
        raise KeyError("shots")
    return {"shots": shots, "said": said, "bpm": round(float(music.get("tempo_bpm") or 0)) if music.get("present") else 0,
            "on_beat": bool((b.get("audio") or {}).get("beat_synced_edit"))}


def look(f: dict, folder: str, ask) -> dict:
    """`ask(prompt, images)` is a model with eyes. What it can't answer stays out; the measurements stand on their own."""
    n = len(f["shots"])
    if n > SHOTS:                                        # from the first to the last: in the first eight of fourteen the turn never comes
        f = {**f, "whole": [n, round(sum(s["seconds"] for s in f["shots"]))], "shots": [f["shots"][round(i * (n - 1) / (SHOTS - 1))] for i in range(SHOTS)]}
    pics = []
    for s in f["shots"]:
        path = os.path.realpath(os.path.join(folder, s["sheet"]))
        if not s["sheet"] or not path.startswith(os.path.realpath(folder) + os.sep) or not os.path.isfile(path):
            return f
        with open(path, "rb") as p:
            pics.append(p.read())
    said = "Spoken: " + " / ".join(x["text"] for x in f["said"][:30]) + ". " if f["said"] else ""
    try:
        seen = json.loads(re.search(r"\{.*\}", ask(EYES.format(n=len(pics), said=said, made=", ".join(MADE), sizes=", ".join(crew.SIZES), angles=", ".join(crew.ANGLES), moves=", ".join(crew.MOVES)), pics), re.S)[0])
    except (ValueError, TypeError):
        return f
    for k in ("hook", "works", "look", "light"):
        f[k] = " ".join(str(seen.get(k) or "").split())[:300]
    f["made"] = crew._pick(seen.get("made"), tuple(MADE), "filmed")
    f["real"] = str(seen.get("real") or "").strip().lower() in ("yes", "true")
    told = seen.get("story") if isinstance(seen.get("story"), dict) else {}
    f["story"] = {k: " ".join(str(told[k]).split())[:240] for k in ("question", "build", "turn", "payoff") if told.get(k)}
    f["captions"] = " ".join(str(seen.get("captions") or "").split())[:160]
    rows = [r for r in seen.get("shots") or [] if isinstance(r, dict)]
    for s, r in zip(f["shots"], rows, strict=False):
        s.update({k: " ".join(str(r.get(k) or "").split())[:200] for k in ("size", "angle", "move", "seen", "job")})
    return f


def sheet(f: dict) -> str:
    """The breakdown to read on a phone."""
    out = [f"{t}: {f[k]}" for k, t in (("made", "Made as"), ("hook", "Hook"), ("works", "Why people share it"), ("look", "Look"), ("light", "Light"), ("captions", "Captions")) if f.get(k)]
    out += [f"{t}: {f['story'][k]}" for k, t in (("question", "What you want to know"), ("build", "How it builds"), ("turn", "The turn"), ("payoff", "The payoff")) if (f.get("story") or {}).get(k)]
    count, total = f.get("whole") or (len(f["shots"]), sum(s["seconds"] for s in f["shots"]))
    out.append(f"{count} shots in {total:.0f} s" + (f", music at {f['bpm']} beats a minute" if f["bpm"] else "") + (", cut on the beat" if f["on_beat"] else ""))
    for i, s in enumerate(f["shots"][:SHOTS], 1):
        out.append(f"{i}. {s['seconds']:g} s: " + (", ".join(s[k] for k in ("size", "angle", "move") if s.get(k)) or "not described") + (f". {s['seen']}" if s.get("seen") else "") + (f" (for: {s['job']})" if s.get("job") else ""))
    if count > SHOTS:
        out.append(f"These are {SHOTS} of them, from the first to the last.")
    return "\n".join(out)


def question(f: dict, idea: str = "", medium: str = "") -> str:
    """What the film crew is asked. The words that were spoken stay out of it, so they can't be repeated."""
    shots = f["shots"][:SHOTS]
    mean = sum(s["seconds"] for s in shots) / len(shots)
    want = idea.strip() or "a story of our own in the shape of the reference below"
    talk = f"\nSomebody speaks in it, about {len(f['said'])} short lines." if f["said"] else "\nNobody speaks in it."
    return crew.ask(want, medium, len(shots), max(2, min(10, round(mean, 1)))) + SHAPE.format(facts=sheet({**f, "shots": shots}) + talk)


STORY = """You write short vertical videos people watch to the end and send to a friend. The client sent a video whose STYLE and SHAPE they want. Measured from it:
{facts}

The style is: {style}. Write a NEW story for it. {idea}
Nobody who knows the reference may recognise its story, a sentence, a character, a name or a brand.

How these stories work:
- Line 1 is the hook, 9 words at most, said over a picture where something already happens: a warning, a rule or a claim people want settled. Never a greeting, never a question about the viewer's day.
  The hook never gives the ending away: "He kept shooing his own dog" kills the story, "Never shoo a stray dog" starts it.
- One small, true, human situation everybody has been in. One person wants one thing, right now.
- Show what is at stake BEFORE it goes wrong, so the viewer knows more than the person in the story and waits for it.
- Every line makes it worse. 4 to 9 words a line, a new picture for every line, words you can see, no explaining.
- One silence, at the turn. The picture tells it alone.
- The payoff makes the beginning mean something else, or hits the one who caused it. The last line leads back into the first.
- {seconds} seconds, about 2.5 words a second in total. Every fact true. Nobody hurt for fun, no real people, no brands.

The story to write, chosen from several:
{premise}

"say" is what a calm narrator tells a friend, in whole spoken sentences, past tense, with he, she or it: "So he honked." Never stage directions ("Bus brakes, doors open"), never a
moral, never what somebody learned. What the picture shows is not said; "see" says it. This is how one of them sounds, for the rhythm only, never reuse its people or its story:
"Never honk at a slow van. / This guy was late for a wedding. / The van in front did twenty. / So he honked. / And honked. / Then he passed her, one inch away. / She hit the brakes. /
(silence: the cake falls out of the van) / Five layers. Three days of work. / He made it to the chapel. Just in time. / Everybody was waiting for one thing. / The cake. / It was his wedding. / So..."

Answer with JSON only:
{{"title": "short", "logline": "one sentence, ending included", "hooks": ["the hook", "a second hook for the same story", "a third"], "stake": "what the viewer sees at risk, and in which line",
 "lines": [{{"say": "the narrator's words, or empty for the silence", "see": "the picture: place, who, what moves, how close"}}], "why": "why somebody sends it to a friend, one sentence"}}"""


REPORT = """You write short videos that report real things so that people watch to the end. The client sent a video whose STYLE and SHAPE they want. Measured from it:
{facts}

The new video is about: {idea}

- Use what the client wrote above, and beyond it only what you are certain of. What is disputed or not confirmed may be in it when the line or a small label says so: "Critics say", "NOT CONFIRMED".
  No quotation unless the client gave it, and no number you are not sure of.
- Line 1 is the hook, 9 words at most: the one fact that leaves a question open, with the name everybody knows in it. The last line leads back into it.
- It is ONE story told to a friend who knows nothing, never a list of headlines. Pick the one contradiction in these facts and leave out everything that does not lead to it: six or seven facts are plenty.
  Between any two lines fits "but", "so" or "and then". No names of laws, committees or offices when plain words do it: "Congress ordered them to open everything", not "Act II was enacted".
- 4 to 11 words a line, whole spoken sentences. Short ones hit: "It didn't." The strongest contrast comes after two thirds, with one silent picture before it.
  This is how one sounds, for the rhythm only, never its content: "This bank lost four million dollars. / And nobody told the police. / Not for eleven months. / Because the thief had a key. / A judge ordered them to say
  whose. / They sent him four hundred pages. / (silence: every line on them is black) / All but one word. / Sorry."
- "see" is one strong picture for each line in the style of the reference: things, papers, places, numbers and big words, and what moves or changes in it.
- {seconds} seconds, about 2.3 words a second in total. New words: no sentence of the reference.

Answer with JSON only:
{{"title": "short", "logline": "one sentence", "hooks": ["the hook", "a second hook", "a third"], "stake": "the question that keeps people watching",
 "lines": [{{"say": "the narrator's words, or empty for the silence", "see": "the picture, the big words on it in capitals, what moves"}}], "why": "why somebody sends it on, one sentence"}}"""


RESEARCH = """Find out what is known today about this, for a short video that has to be true: {idea}
Search the web (web_search, then open the pages with web_fetch) and use at least three independent, established sources: newspapers, agencies, courts, official pages. Not one source copied by others.
Then answer with 10 to 14 facts and nothing else, one a line, the newest state of things first: the fact in a plain sentence with its exact number, name or date | who says it, if it is disputed
or only claimed | the address it comes from. Take only what you read on a page you opened or saw in two results."""


def length(f: dict) -> int:
    return (f.get("whole") or [0, round(sum(s["seconds"] for s in f["shots"]))])[1]


PREMISES = """You invent short vertical stories. This video works, and the client wants one of their own in its style ({style}):
{facts}

{idea}Invent six stories that have nothing to do with its people, objects or events. Work backwards: first the LAST thing the viewer learns, then what must happen for it.
A good ending is not a lesson and not bad luck. It is one fact that was true from the start and turns the whole story round: the one who did it did it to himself, the one he laughed at
is the one he needs, the thing in the way was the thing he was looking for. The viewer could have guessed it and did not:
the hook, a warning or a rule, must not contain the ending or hint at it.
Everyday people, one want, one wrong step made three times. Nobody is cruel: no hitting, no kicking, no animal or weaker person treated badly. It must be possible to show in {style} with simple figures and things.

Then judge them as a tired person on a sofa with a thumb on the screen: stop in the first second? wait for the end? send it to somebody? 0 to 10 each, hard: most ideas are a 4.
JSON only: {{"ideas": [{{"ending": "the last fact", "hook": "9 words at most", "who_wants_what": "...", "wrong_step": "what he does three times", "seen_early": "what the viewer sees that he does not",
"story": "3 sentences", "stop": 0, "wait": 0, "send": 0}}]}}"""


def premise(f: dict, ask, idea: str = "") -> str:
    """The best of six ideas, ending first. Asked for a story straight away, the model wrote a boy who drops his ice cream and learns to walk slowly (12-23)."""
    about = f"All six are about: {idea.strip()}. " if idea.strip() else ""
    try:
        said = json.loads(re.search(r"\{.*\}", ask(PREMISES.format(style=f["made"], facts=sheet({**f, "shots": f["shots"][:SHOTS]}), idea=about)), re.S)[0])
        ideas = [x for x in said["ideas"] if isinstance(x, dict) and x.get("ending") and x.get("story")]
        points = lambda x: sum(float(x.get(k) or 0) for k in ("stop", "wait", "send"))          # noqa: E731
        best = max(ideas, key=points)
    except (ValueError, TypeError, KeyError):
        return "Invent it yourself, ending first."
    return "\n".join(f"{k.replace('_', ' ')}: {' '.join(str(best[k]).split())[:400]}" for k in ("hook", "story", "who_wants_what", "wrong_step", "seen_early", "ending") if best.get(k))


def told(f: dict, idea: str = "", chosen: str = "") -> str:
    """The question for a story of our own in the style of the video that was sent."""
    seconds = max(12, min(45, length(f)))
    return STORY.format(facts=sheet({**f, "shots": f["shots"][:SHOTS]}), style=f["made"], seconds=seconds, idea=f"What ours is about: {idea.strip()}." if idea.strip() else "", premise=chosen or "Invent it yourself, ending first.")


def script(answer: str) -> dict:
    """The story, read and tidied; ValueError when it is none."""
    try:
        d = json.loads(re.search(r"\{.*\}", answer, re.S)[0])
        lines = [{"say": " ".join(str(x.get("say") or "").split())[:160], "see": " ".join(str(x.get("see") or "").split())[:300]} for x in d["lines"] if isinstance(x, dict)]
    except (ValueError, TypeError, KeyError) as e:
        raise ValueError("no story came back") from e
    lines = [x for x in lines if x["say"] or x["see"]][:24]
    if sum(bool(x["say"]) for x in lines) < 3:
        raise ValueError("the story has no lines")
    clean = lambda k: " ".join(str(d.get(k) or "").split())[:300]              # noqa: E731
    return {"title": clean("title")[:60] or "Untitled", "logline": clean("logline"), "stake": clean("stake"), "why": clean("why"), "lines": lines,
            "hooks": [" ".join(str(h).split())[:120] for h in d.get("hooks") or [] if str(h).strip()][:3]}


def weak(d: dict) -> list[str]:
    """What an editor sends back before anything is drawn, as far as it can be counted."""
    said, out = [x["say"] for x in d["lines"] if x["say"]], []
    if not d["lines"][0]["say"] or len(said[0].split()) > 9:
        out.append("The first line is the hook: say it at once, in 9 words or less.")
    out += [f"Line {i} has {len(x.split())} words: 9 at most, or make two lines with two pictures." for i, x in enumerate(said, 1) if len(x.split()) > 12]
    if all(x["say"] for x in d["lines"]):
        out.append("There is no silence. Leave \"say\" empty at the turn and let the picture tell it.")
    if len(said) < 7:
        out.append("Fewer than 7 lines: the situation does not get worse often enough before the turn.")
    if re.search(r"\b(learn(s|ed)?|lesson|from now on|next day|remember to|always be)\b", " ".join(said[-3:]), re.I):
        out.append("It ends with a lesson. End with the fact that turns the story round, and stop there.")
    bare = [x for x in said[1:] if len(x.split()) > 4 and not re.search(r"\b(the|a|an|he|she|it|they|his|her|their|was|were|had|did|and|so|but|then)\b", x, re.I)]
    if len(bare) > 1:
        out.append(f"These are stage directions, not speech: {' / '.join(bare[:3])}. Say them as you would tell a friend.")
    if re.match(r"(hi|hey|hello|welcome|today|in this video|have you ever|did you know)\b", said[0], re.I):
        out.append("The first words are a greeting or a worn-out opening. Start with the warning, the rule or the claim.")
    return out


def write(f: dict, ask, idea: str = "", facts: str = "") -> dict:
    """The story for the animation; the writer gets one second go for what the editor found, and it counts only when it is better."""
    if f.get("real") and idea.strip():                   # news asked for as "one small human situation, no real people" came out as neither (12-30)
        q = REPORT.format(facts=sheet({**f, "shots": f["shots"][:SHOTS]}), idea=idea.strip() + (f"\nWhat was found on the web today (the only facts you may use):\n{facts.strip()[:6000]}" if facts.strip() else ""), seconds=max(12, min(45, length(f))))
    else:
        q = told(f, idea, premise(f, ask, idea))
    try:
        d = script(ask(q))
    except ValueError:
        return script(ask(q))
    if faults := weak(d):
        try:
            new = script(ask(q + "\n\nYou wrote this:\n" + json.dumps(d, ensure_ascii=False) + "\n\nThe editor sent it back. Keep the story and put only this right:\n- " + "\n- ".join(faults)))
            d = new if len(weak(new)) < len(faults) else d
        except ValueError:
            pass
    return d


def order(d: dict) -> str:
    """The story as the task of the agent that draws it."""
    look = f"\nThe look to match: {d['look']}" if d.get("look") else ""
    return (f"{d['title']}. {d['logline']}\nThe story is finished: keep these lines word for word and in this order, one picture each. Where \"say\" is empty there is silence: no voice, no music, only the "
            f"picture and its sound. What the viewer must see in time: {d['stake']}\n" + "\n".join(f"{i}. SAY: {x['say'] or '(silence)'} | SEE: {x['see']}" for i, x in enumerate(d["lines"], 1)) + look)


SITES = ("tiktok.com", "instagram.com", "facebook.com", "fb.watch", "youtube.com", "youtu.be", "x.com", "twitter.com", "pinterest.com", "pin.it", "vimeo.com", "reddit.com", "threads.net", "threads.com")


def link(text: str) -> str:
    """The video link in what was pasted (apps put words around it), or "". Only sites people share videos on: this never opens an address inside the home network."""
    for u in re.findall(r"https?://[^\s<>\"']+", text or ""):
        try:
            p = urlsplit(u)
            host, port = (p.hostname or "").lower(), p.port
        except ValueError:
            continue
        if port in (None, 80, 443) and not p.username and any(host == s or host.endswith("." + s) for s in SITES):
            return u.rstrip(".,)")
    return ""


def fetch(url: str, to: str, ffmpeg: str) -> None:
    """The one video behind a link the owner pasted, kept on this PC to study. No account, no cookies, no playlists."""
    if importlib.util.find_spec("yt_dlp") is None:
        raise ValueError("links need yt-dlp: pip install yt-dlp; or save the video and send the file")
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--playlist-items", "1", "--no-cache-dir", "--use-extractors", "default,-generic",
           "--match-filters", f"!is_live & duration<=?{LONGEST}", "--max-filesize", "80M", "--socket-timeout", "20", "--retries", "2", "--ffmpeg-location", ffmpeg,
           "-f", "bv*[height<=1280][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b", "--merge-output-format", "mp4", "--remux-video", "mp4", "--no-progress"]
    # Studio skips the download on retry as soon as the destination exists.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(to), ignore_cleanup_errors=True) as folder:
        part = os.path.join(folder, os.path.basename(to))
        try:
            p = subprocess.run([*cmd, "-o", part.replace("%", "%%"), "--", url], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ValueError("the site took too long; try again, or save the video and send the file") from None
        if os.path.isfile(part) and os.path.getsize(part) > 10_000:
            os.replace(part, to)
            return
    said = (p.stderr + p.stdout).lower()
    if "does not pass filter" in said:
        why = f"that video is live or longer than {LONGEST // 60} minutes"
    elif "max-filesize" in said:
        why = "that video is over 80 MB"
    elif re.search(r"log ?in|cookies|private|rate-limit|not available|sign in", said):
        why = "the site only shows that video to people who are logged in"
    else:
        why = "the site did not hand over that video"
    raise ValueError(f"{why}. Save it on your phone and send the file instead")
