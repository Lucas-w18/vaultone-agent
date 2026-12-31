"""The film crew between a plain idea and the models: someone says "a tired waitress and a trucker at night", the crew
supplies the lens, the light, the film stock, the beats and the sound.

  1. `ask(idea)` is the question to a language model; `read(text)` turns its answer into a checked brief.
  2. The brief is written once and said differently to every model, because their makers ask for different things:
       LTX-2.5          one flowing present-tense paragraph; its makers say tags and shot lists underperform
       Qwen-Image-Edit  a direct instruction that names what each picture is for and what must stay
       Ideogram 4.6     fixed order: what the image is for, subject, setting, where things sit, light, camera last
       Z-Image, Chroma  one concrete, objective description; no "8K", no "masterpiece", no metaphors
     A tagged sheet made for Seedance has the right content and the wrong form for all four.
  3. Every shot carries the same words for the same person, place and light, so nothing drifts between cuts.

Sources, read 2026-12-22: ltx.io/blog/ltx-2-5-prompt-guide and LTX-2's own enhancer prompt, Qwen-Image's prompt_utils.py,
Z-Image-Turbo's pe.py, the Ideogram 4.6 prompting guide.
"""
from __future__ import annotations

import json
import math
import re

from . import lexicon

SIZES = ("extreme wide shot", "wide shot", "medium shot", "medium close-up", "close-up", "extreme close-up")
ANGLES = ("eye level", "low angle", "high angle", "overhead", "over the shoulder", "from behind", "side view")
BODIES = ("cat", "dog", "mouse")                        # the animals the 3D plan can build
POSES = ("stand", "sit", "floor", "lean", "walk", "run", "reach", "startle", "lie", "fall")
# rig names in the code-video skill's scripts/blockout.html, and what LTX is told about them
MOVES = {
    "static": "the camera stays still",
    "push in": "the camera pushes in slowly and steadily",
    "pull back": "the camera pulls back and shows more of the place",
    "side tracking": "the camera tracks sideways beside {s} at the same pace",
    "backward tracking": "the camera moves backwards in front of {s}, keeping the same distance",
    "arc 180": "the camera travels half a circle around {s}, the background sliding past behind",
    "arc 360": "the camera circles all the way around {s}, the background sliding past behind",
    "vertical arc": "the camera rises over {s} in an arc until it looks straight down",
    "crane down": "the camera sinks from high above down to eye level",
    "crane up": "the camera lifts from eye level to high above",
    "drone": "the camera flies forward high above the place, looking down ahead",
    "fpv": "the camera races forward low through the place, banking a little",
    "pov": "the camera is someone's eyes, walking, with the small sway of steps",
    "selfie": "the camera is an arm's length from {s} and sways a little",
    "pendulum": "the camera swings from one side to the other and back in one smooth arc",
    "handheld": "the camera is handheld, with small natural shifts of weight",
}
MEDIA = {
    "film": {"format": "Film still", "real": True, "stock": "35mm film, natural colour, soft contrast, fine grain"},
    "phone": {"format": "Plain unedited snapshot that fills the whole frame", "moving": "Raw vertical iPhone video that somebody films by hand at home, everything sharp from front to back, natural uneven light,", "real": True, "stock": "deep focus, slight sensor noise, plain colours"},
    "commercial": {"format": "Advertising photograph", "real": True, "stock": "clean colour, crisp detail, soft roll-off in the highlights"},
    "documentary": {"format": "Documentary photograph", "real": True, "stock": "available light, muted colour, visible grain"},
    "2d animation": {"format": "Frame from a hand-drawn 2D animated film", "real": False, "heads": 5, "stock": "flat shapes, painted backgrounds, dry brush texture, a limited palette"},
    "anime": {"format": "Frame from a hand-painted anime film", "real": False, "heads": 6.5, "stock": "clean ink lines, watercolour backgrounds, soft light"},
    "stop motion": {"format": "Frame from a stop-motion film", "real": False, "heads": 2.7, "stock": "handmade puppets, felt and clay, a miniature set, shallow focus"},
    "3d animation": {"format": "Frame from a 3D animated film", "real": False, "heads": 4, "stock": "stylised shapes, soft global light, rich materials"},
}

ASK = """You are the whole crew of a film studio with no limit on budget: director, cinematographer, production designer, costume,
sound. A client who does not know the technical words gives you an idea. Keep everything they asked for, decide everything they did
not mention, and make choices a professional would defend: specific, few, and serving one feeling.

The idea: {idea}
Medium: {medium}
Shots: {shots}, about {seconds} seconds each

Answer with JSON only:
{{"title": "short",
 "logline": "2 sentences: who, where, what changes from start to end, how it feels",
 "medium": "one of: {media}",
 "cast": [{{"id": "one lower-case word", "tall": "height in metres: 1.72 for a man, 1.2 for a child of 7, the height of its back for an animal", "body": "only for an animal: cat, dog or mouse", "heads": "only in an animated medium: how many heads high the figure is, 2.5 for a round puppet, 7 for a grown person", "look": "a man or a woman of what age, build, hair, face with one imperfection, exact clothes and their colours; only what stays the same in the whole film, never an expression, mood or pose", "manner": "posture and how they move", "voice": "pitch, pace, accent"}}],
 "place": {{"look": "what is there, materials, wear, colours, what lies about", "when": "time of day and weather", "light": "a light from the list below, then its source in this place, from which side, hard or soft, and where it stays dark", "sounds": ["1 to 3 steady quiet sounds of the place, each in 2 to 5 plain words, e.g. rain on a window"]}},
 "set": [{{"thing": "counter", "x": 0, "z": 0, "w": 4, "h": 1.05, "d": 0.7, "y": 0, "turn": 0, "round": false, "colour": "#e8dcc0"}}],
 "props": [{{"thing": "a thing of the set the story is about, by its name there; 0 to 2 of them", "look": "what it is, shape, material, colours, one mark of use"}}],
 "camera": {{"lens": "a focal length and why the picture looks as it does, e.g. 35mm, the room stays readable behind them", "stock": "film stock or texture", "palette": "3 or 4 named colours", "contrast": "how deep the shadows go"}},
 "shots": [{{"size": "one of: {sizes}", "angle": "one of: {angles}", "move": "one of: {moves}", "seconds": "a number from 3 to 8: a close-up short, the last shot longer", "who": ["ids in the picture, left to right"], "where": "only when the camera sees another corner than the whole place shows, like the inside of a lift or one door: everything that is there, seen from this camera; the same words in every shot of that corner; else empty", "when": "only when this shot is at another time than the place's, like the night after a morning: the time of day and where its light comes from; the same words in every shot of that time; else empty", "elsewhere": "true only when \"where\" is another place altogether, not a corner of the same one", "join": "cut, or continue when the camera simply keeps rolling from the shot before", "start": "the first frame: where each one is, what their hands hold, what stands on the table", "marks": [{{"who": "id", "x": 0, "z": -0.9, "y": 0, "face": 0, "pose": "one of: {poses}", "to": {{"x": 0, "z": 0, "face": 0, "pose": "only what is different at the end of the shot, or leave to out"}}}}], "focus": "the id the shot is about, hands when it is about what they do, a thing of the set when nobody is in the shot, or empty for everyone", "action": "1 to 3 beats in the present tense, each something a body does, joined with then", "face": "what the face shows from the first second to the last, small and exact: tired eyes, then the corners of the mouth lift; empty when no face is seen", "line": "words spoken in this shot, or empty", "speaker": "id or empty", "say": "what a narrator says over this shot, one short spoken sentence, or empty; a film has a narrator or people who speak, never both", "sounds": [{{"what": "a cup put down on a table", "at": 2.5}}], "end": "the last frame: what is different from the first"}}],
 "music": "instruments, mood and tempo of quiet music under the whole film, no vocals; or empty when silence is stronger", "score": {{"from": "the number of the shot the music comes in with; 1, or later when something in the story starts it"}},
 "narrator": "Miles, a warm man, or Zoey, a young woman; empty without a narrator",
 "constant": ["what must never change between shots"]}}

The trade's own words, to choose from (use the exact names):
{terms}

The set is a 3D model of the place, in metres, built once for all shots: 4 to 14 blocks for the walls, furniture, the lamps and windows
the light comes from and large things a viewer would remember, each in its real size and colour. x goes right, z comes towards the viewer, y is the height of its underside (a window
in a wall has y 1). Leave the side of z above 3 open. A small thing one shot needs is a block too, named with its colour and material ("plain white mug of coffee"), in its real size, standing on the table or seat beside
what the story is about and never in front of it, with "only": [the numbers of the shots it is there in]. What stands in another place in another shot gets one block for each place, each
with its own "only". "marks" say where people are at the start of the shot, on the same map: standing on free
floor, not inside a block; a seated person has y = seat height minus 0.45; who sits on the bare floor has the pose floor and y 0. face 0 looks towards +z, 90 to +x, 180 away, -90 to -x; people who talk
face each other, people who touch stand 0.9 apart. A walk is 1.2 metres a second, a run 3, from the mark to its "to". When more happens than one move, "path" beside "to" has the moments between, k from 0 to 1: [{{"k": 0.6, "x": 1, "z": 0.5, "pose": "run"}}, {{"k": 0.8, "pose": "fall"}}]; "look" turns only the head, in degrees. The next shot starts where people ended. An over-the-shoulder shot needs both people in "who".

The shots are ONE continuous moment, cut the way an editor cuts:
- Light a real room the way it is: the light of the place reaches every face, both eyes can be seen, walls keep their own colour. Deep shadows, orange
  against teal and one hard lamp on a face look like an effect, not like a film; only when the story is about darkness.
- Good and bad change places at least once every two shots, visibly, and each change is bigger than the last. Somebody who sees the film without sound can retell it in one sentence.
- The first shot starts in the middle of what is strange or at stake, medium or closer: a face or hands. The whole place comes after it.
- The last shot shows on a face, in hands or in a thing what is different now, and stays on it.
- A shot starts exactly where the one before ended: the same hands, the same props, the same places. Write "start" from that "end".
- Nothing appears from nowhere. Whatever a hand will use is already in the picture at "start".
- Cut for a reason: to see what somebody looks at, to see the face that reacts, or in the middle of a movement that goes on in the next
  shot. No reason, no cut: use "continue".
- The camera moves in most shots, slowly, and because of something: beside somebody who walks, around two who stop talking. One push in, at the
  moment that matters most.
- Where somebody looks changes inside a shot, by a body that turns, never by the cut.
- A narrator starts in the first half second with the strangest true thing about the story, says what the picture can't show, and is silent where the
  picture says it better, always after the last turn.
- "sounds": 0 to 3 short real sounds per shot, soft, each in plain words with the second it happens. No music, no voices.

Rules: a feeling is shown as something visible (her shoulders drop), never named (she is sad).
Each shot has one job and another size than the one before. No writing in the picture unless the client asked. No famous people,
film titles, artists or brands."""


def ask(idea: str, medium: str = "", shots: int = 3, seconds: float = 5) -> str:
    return ASK.format(idea=idea.strip(), medium=medium or "you choose", shots=max(1, min(int(shots), 8)), seconds=seconds,
                      media=", ".join(MEDIA), sizes=", ".join(SIZES), angles=", ".join(ANGLES), moves=", ".join(MOVES), poses=", ".join(POSES),
                      terms=lexicon.menu("light", "lens", "composition", "colour", "texture", "story"))


def _pick(value, allowed, default: str) -> str:
    v = str(value or "").strip().lower()
    if v in allowed:
        return v
    said = sorted((a for a in allowed if a in v), key=len, reverse=True) or sorted((a for a in allowed if v and v in a), key=len)
    return said[0] if said else default


def _text(d: dict, *keys: str) -> str:
    return " ".join(str(d.get(k) or "").strip() for k in keys).strip()


def _num(v, low: float, high: float, default: float) -> float:
    try:
        return min(high, max(low, float(v)))
    except (TypeError, ValueError):
        return default


def _colour(v) -> str:
    return v if re.fullmatch(r"#[0-9a-fA-F]{6}", str(v or "")) else "#9a948c"


def _parts(items) -> list[list[float]]:
    """The rounded lumps a thing is made of, as [x, y, z, rx, ry, rz] in shares of its box: from a plain box the picture model draws a box (a gift bag for a teddy bear, 12-23)."""
    return [[_num(v, -1, 1, 0) for v in p] for p in (items if isinstance(items, list) else [])[:16] if isinstance(p, list) and len(p) == 6 and all(_num(v, 0, 1, 0) > .01 for v in p[3:])]


def _set(items) -> list[dict]:
    """The place as blocks. A model's slip (a wall 0 m high, a word for a number) costs that block, not the film."""
    out = []
    for p in items if isinstance(items, list) else []:
        if isinstance(p, dict) and all(_num(p.get(k), 0, 60, 0) > 0.01 for k in ("w", "h", "d")):
            out.append({"thing": str(p.get("thing") or "")[:60], **{k: _num(p[k], 0.02, 60, 1) for k in ("w", "h", "d")},
                        **{k: _num(p.get(k), -40, 40, 0) for k in ("x", "z")}, "y": _num(p.get("y"), 0, 12, 0), "turn": _num(p.get("turn"), -360, 360, 0),
                        "round": p.get("round") is True or bool(re.search(r"\b(lamp|lampshade|stool|cup|mug|bucket|barrel|vase|bottle)s?$", str(p.get("thing") or ""), re.I)), "colour": _colour(p.get("colour"))})
            if parts := _parts(p.get("parts")):
                out[-1]["parts"] = parts
            if only := [int(n) for n in (p.get("only") if isinstance(p.get("only"), list) else [])[:12] if isinstance(n, (int, float)) and 1 <= n <= 12]:
                out[-1]["only"] = only                   # the shots it is there in: what the story brings later
    return out[:24]


def _view(v) -> dict | None:
    """Where a camera placed by hand stands and what it looks at; None when it is no such thing."""
    if not isinstance(v, dict) or not all(isinstance(v.get(k), list) and len(v[k]) == 3 for k in ("at", "aim")):
        return None
    out = {k: [_num(x, *lim, 0) for x, lim in zip(v[k], ((-60, 60), (.1 if k == "at" else -5, 40), (-60, 60)), strict=True)] for k in ("at", "aim")}
    return out if math.dist(out["at"], out["aim"]) > .1 else None


def _path(a: dict, b: dict) -> str:
    """What a video model is told about a camera that goes from one place to another by hand: the nearest move that has a name."""
    way, near, far = math.dist(a["at"], b["at"]), math.dist(a["at"], a["aim"]), math.dist(b["at"], b["aim"])
    sides = [math.atan2(v["at"][0] - v["aim"][0], v["at"][2] - v["aim"][2]) for v in (a, b)]
    rise, turn = b["at"][1] - a["at"][1], abs(math.remainder(sides[1] - sides[0], math.tau))
    return ("static" if way < .15 else "crane up" if rise > way * .6 else "crane down" if rise < -way * .6 else "arc 180" if turn > .45 and .6 < far / near < 1.6 else
            "push in" if far < near * .88 else "pull back" if far > near * 1.12 else "side tracking")


def _by_hand(s: dict) -> dict:
    """What a person set in the 3D plan: a lens for this shot, a camera with its place, and that the choice is theirs."""
    out, start = {}, _view(s.get("camera"))
    if start:
        end = _view(s["camera"].get("to"))
        out["camera"] = {**start, **({"to": end} if end else {})}
        if end:
            out["move"] = _path(start, end)
    if isinstance(s.get("lens"), int | float) and s["lens"] > 0:
        out["lens"] = _num(s["lens"], 12, 135, 40)
    if s.get("own") is True:
        out["own"] = True
    return out


GOES = (r"\b(walk|step|cross|enter|approach|run|ran|hurr|storm|march|pac(?:es|ing)|follow|lead|back(?:s|ing)? (?:up|away|off|out|into)|leav|exit|go(?:es|ing)?\b|com(?:e|es|ing)\b|mov|danc|chas|carr|climb|jump|leap|"
        r"fl(?:y|ies)|driv|rid|roll|glid|drift|slip|slid|sneak|tiptoe|creep|crawl|rush|dash|sprint|jog|stagger|stumbl|limp|wander|stroll|return|head(?:s|ing) (?!down)|push|pull|drag|swim|skat|spin|twirl|wheel)")


def _marks(s: dict, who: list[str], before: dict) -> list[dict]:
    """Where everybody is: as said, else where they were in the shot before, else side by side."""
    said = {re.sub(r"[^a-z0-9]+", "", str(m.get("who")).lower()): m for m in s.get("marks") or [] if isinstance(m, dict)}
    focus = re.sub(r"[^a-z0-9]+", "", str(s.get("focus") or "").lower())
    if focus not in who:
        focus = who[0] if s["angle"] == "over the shoulder" and len(who) > 1 else ""
    out = []
    for i, w in enumerate(who):
        m = said.get(w) or before.get(w) or {"x": (i - (len(who) - 1) / 2) * 0.9, "z": 0, "face": 35 - 70 * i / (len(who) - 1) if len(who) > 1 else 0}
        out.append({"who": w, "x": _num(m.get("x"), -40, 40, 0), "z": _num(m.get("z"), -40, 40, 0), "y": _num(m.get("y"), -30, 6, 0),
                    "face": _num(m.get("face"), -360, 360, 0), "pose": _pick(m.get("pose"), POSES, "stand"), "lead": not focus or w == focus})
        if out[-1]["pose"] == "sit" and out[-1]["y"] < -.2:                  # "seat height minus 0.45" without a seat: the legs were in the floor, and filmed like that (12-27)
            out[-1] |= {"pose": "floor", "y": 0}
        to = m.get("to") if isinstance(m.get("to"), dict) else {}
        end = {**{k: _num(to[k], *lim, out[-1].get(k, 0)) for k, lim in (("x", (-40, 40)), ("z", (-40, 40)), ("y", (0, 6)), ("face", (-360, 360)), ("look", (-80, 80))) if k in to},
               **({"pose": _pick(to["pose"], POSES, out[-1]["pose"])} if to.get("pose") else {})}
        if (out[-1]["pose"] == end.get("pose", out[-1]["pose"]) == "sit" and _apart(out[-1], {**out[-1], **end}) > .25 and not m.get("path")
                and not re.search(r"\b(rid|driv|roll|slid|scoot|wheel|swing|sled|shuffl)\w*", str(s.get("action")).lower())):
            # to stop a "jump" to the next shot the planner let her glide 1.15 m along the sofa, seated: 5 of 5 takes had her twice, one going and one sitting (12-29)
            out[-1] |= {k: out[-1][k] if w in before else end.get(k, out[-1][k]) for k in ("x", "z")}
            end = {k: v for k, v in end.items() if k not in ("x", "z")}
        elif (out[-1]["pose"] == "stand" and end.get("pose") == "sit" and s.get("action") and not m.get("path")
                and not re.search(r"\b(sit|sits|sitting|sinks?|slides?|drops?|falls?|flops?|lowers? (?:him|her|them)sel\w+|takes? (?:a|the|his|her|their) seat)\b", str(s["action"]).lower())):
            end = {k: v for k, v in end.items() if k == "face"}      # she only speaks, and sat on the sofa of the next shot by its end: 2.6 m in 2 seconds, through the sofa (12-29)
        elif (out[-1]["pose"] == end.get("pose", out[-1]["pose"]) == "stand" and _apart(out[-1], {**out[-1], **end}) > 1 and s.get("action") and not m.get("path")
                and not re.search(GOES, str(s["action"]), re.I)):
            end = {k: v for k, v in end.items() if k not in ("x", "z")}      # he only whispers, and was sent through a closed door to where the next shot begins (12-29)
        if end and w in said:
            out[-1]["to"] = end
        # moments between the start and the end: running, then falling, then lying there
        path = [{"k": _num(p.get("k"), .02, .98, .5), **{k: _num(p[k], *lim, 0) for k, lim in (("x", (-40, 40)), ("z", (-40, 40)), ("y", (-30, 6)), ("face", (-720, 720)), ("look", (-80, 80))) if k in p},
                 **({"pose": _pick(p["pose"], POSES, out[-1]["pose"])} if p.get("pose") else {})} for p in (m.get("path") or [])[:6] if isinstance(p, dict)] if w in said else []
        if path:
            out[-1]["path"] = sorted(path, key=lambda p: p["k"])
        before[w] = {**out[-1], **end}
    return out


HANDS = r"\b(hands?|fingers?|fingertips?|palms?|wrists?|knuckles?|thumbs?)\b"
FACE = r"\b(face|eyes?|eyebrows?|looks?|gaze|glances?|stares?|smiles?|lips|mouth|tears?|blinks?|frowns?|chin|cheeks?|head)\b"


def _hands(s: dict) -> bool:
    """A close picture of what hands do. The camera went for the eyes in every close picture: 3 of 3 extreme close-ups were about hands, and showed foreheads."""
    if s["size"] not in ("close-up", "extreme close-up") or not s["who"]:
        return False
    said = str(s["action"])
    return str(s.get("focus") or "").strip().lower() == "hands" or bool(
        re.search(HANDS, said, re.I) and not re.search(FACE, said, re.I) and (s["size"] == "extreme close-up" or not s.get("line")))


def _sounds(items) -> list[dict]:
    return [{"what": " ".join(str(x["what"]).split())[:80], "at": _num(x.get("at"), 0, 10, 0)} for x in items if isinstance(x, dict) and x.get("what")][:3] if isinstance(items, list) else []


def read(answer: str) -> dict:
    """The model's answer as a brief every compiler below can use; ValueError says what is missing."""
    raw = re.sub(r"^```\w*|```$", "", answer.strip(), flags=re.M)
    try:
        b = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    except ValueError as e:
        raise ValueError("the brief is not JSON") from e
    b["medium"] = _pick(b.get("medium"), MEDIA, "film")
    cast = [c for c in b.get("cast") or [] if isinstance(c, dict) and c.get("look")]
    for i, c in enumerate(cast):
        c["id"] = re.sub(r"[^a-z0-9]+", "", str(c.get("id") or "").lower()) or f"person{i + 1}"
        if re.match(r"\s*\d", str(c["look"])):           # "23, slight build": a picture model wants to know who that is
            c["look"] = f"a {c['id']} of {str(c['look']).strip()}"
        if (tall := _num(c.pop("tall", None), 0, 40, 0)) > .05:
            c["tall"] = tall
        if (body := str(c.pop("body", "")).strip().lower()) in BODIES:
            c["body"] = body                             # stands on four legs in the 3D plan
        if many := MEDIA[b["medium"]].get("heads"):      # how many heads high: a drawn or felt figure isn't built like a person
            c["heads"] = _num(c.get("heads"), 2, 8, many)
        else:
            c.pop("heads", None)
    b["cast"], b["place"], b["camera"] = cast, b.get("place") or {}, b.get("camera") or {}
    for part in (b["place"], b["camera"]):
        for k, v in part.items():
            if isinstance(v, list) and k != "sounds":
                part[k] = ", ".join(map(str, v))
    if not b["place"].get("look"):
        raise ValueError("the brief has no place")
    known, out, before = {c["id"] for c in cast}, [], {}
    b["set"] = _set(b.get("set"))
    names = {p["thing"] for p in b["set"]}
    b["props"] = [{"thing": p["thing"], "look": str(p["look"]), **({"filmed": str(p["filmed"])} if p.get("filmed") else {})} for p in b.get("props") or [] if isinstance(p, dict) and p.get("thing") in names and p.get("look")][:2]
    b["lens"] = _num(next(iter(re.findall(r"\b(\d{2,3})\s?mm", str(b["camera"].get("lens") or ""))), 40), 18, 100, 40)
    for s in b.get("shots") or []:
        if not isinstance(s, dict) or not s.get("action"):
            continue
        who = [w for w in (re.sub(r"[^a-z0-9]+", "", str(x).lower()) for x in s.get("who") or []) if w in known]
        try:
            seconds = min(10.0, max(2.0, float(s.get("seconds") or 5)))
        except (TypeError, ValueError):
            seconds = 5.0
        speaker = re.sub(r"[^a-z0-9]+", "", str(s.get("speaker") or "").lower())
        out.append({**{k: v for k, v in s.items() if k not in ("camera", "lens", "own")}, "size": _pick(s.get("size"), SIZES, "medium shot"), "angle": _pick(s.get("angle"), ANGLES, "eye level"),
                    "move": _pick(s.get("move"), MOVES, "static"), "who": who, "seconds": seconds,
                    "speaker": speaker if speaker in known else (who[0] if s.get("line") and who else ""), **_by_hand(s)})
        if out[-1]["move"] == "selfie":
            out[-1].update({k: _own_lens(out[-1][k]) for k in ("start", "action", "face", "end") if out[-1].get(k)})
        elif out[-1]["move"] == "handheld":              # "looks up into the phone": in 3 of 3 takes somebody stood there and held one, the same woman twice (12-29)
            out[-1].update({k: re.sub(r"\b(into|toward|towards) the (?:phone|camera)\b", r"\1 the lens", str(out[-1][k])) for k in ("start", "action", "face", "end") if out[-1].get(k)})
        out[-1].update(marks=_marks(out[-1], who, before), hands=_hands(out[-1]), sounds=_sounds(s.get("sounds")),
                       join="continue" if len(out) > 1 and str(s.get("join") or "").strip().lower().startswith("cont") else "cut")
    if not out:
        raise ValueError("the brief has no shots")
    for s in out:                                        # two kinds of voice fight for the same second: where somebody speaks the narrator is silent
        s["say"] = "" if s.get("line") else " ".join(str(s.get("say") or "").split())[:240]
        if s["say"]:
            s["seconds"] = min(10.0, max(s["seconds"], math.ceil(2 * (len(s["say"].split()) / WORDS + .6)) / 2))
    b["shots"] = _flow(out)
    return b


def _own_lens(text) -> str:
    """A selfie without the word phone: told "speaks into the phone", the video model gave the man a second one, held it to his ear and let him shout (12-28)."""
    text = re.sub(r"\bfilms (?:himself|herself|themsel\w+|itself)\b(?: with (?:his|her|their|a|the) (?:own )?(?:phone|camera))?", "is seen from close by", str(text))
    return re.sub(r"\b(?:his|her|their|the|a) (?:own )?(?:smart|i)?(?:phone|camera)\b", "the lens", text)


def _seated(shots: list[dict], things: list[dict]) -> list[dict]:
    """Whoever sits on something sits at its height. The planner is told how to work it out, and a man hung 35 cm over his sofa in three shots (12-27)."""
    for i, s in enumerate(shots, 1):
        for m in s["marks"]:
            for at in (m, *([{**m, **m["to"]}] if m.get("to") else [])):
                seats = [p["y"] + p["h"] for p in things if (not p.get("only") or i in p["only"]) and .3 <= p["y"] + p["h"] <= .9 and p["y"] < .3 and not p.get("turn")
                         and abs(at["x"] - p["x"]) <= p["w"] / 2 and abs(at["z"] - p["z"]) <= p["d"] / 2]
                if at.get("pose") == "sit" and seats:
                    (m if at is m else m["to"])["y"] = round(max(0.0, min(seats) - .45), 2)
    return shots


def chairs(b: dict) -> list[dict]:
    """Every chair with its back and whoever sits on it, in all shots, put together: the middle of the seat, the back behind them. A back has no right side for
    somebody who turns round, so there the chair is a stool. Pushed apart one by one, a man ended up sitting on air beside his chair (12-30)."""
    found = [{"seat": p, "back": next((q for q in b["set"] if re.search(r"\bback$", q["thing"], re.I) and abs(p["y"] + p["h"] - q["y"]) < .06 and math.hypot(p["x"] - q["x"], p["z"] - q["z"]) < .7), None), "sit": []}
              for p in b["set"] if re.search(r"chair$|\bstool$", p["thing"], re.I) and not p.get("turn") and not p.get("only") and .3 <= p["y"] + p["h"] <= .6 and max(p["w"], p["d"]) <= .9]
    for n, s in enumerate(b["shots"], 1):
        floor = re.search(r"\b(?:floor|ground|carpet|rug)\b", f"{s.get('start')} {s.get('action')}", re.I)      # "sits on the floor beside the chair" was the joke of a shot
        for m in s["marks"] if not s.get("own") and not floor else ():         # and a plan set by hand stays as it is
            free = [c for c in found if all(k != n for k, _ in c["sit"])]
            c = min(free, key=lambda c: math.hypot(c["seat"]["x"] - m["x"], c["seat"]["z"] - m.get("z", 0)), default=None) if m["pose"] == "sit" else None
            if c and math.hypot(c["seat"]["x"] - m["x"], c["seat"]["z"] - m.get("z", 0)) < .75:
                c["sit"].append((n, m))
    for c in found:
        p, q, faces = c["seat"], c["back"], []
        for _, m in c["sit"]:
            to = m.get("to") or {}
            stays = to.get("pose", "sit") == "sit" and math.hypot(to.get("x", m["x"]) - m["x"], to.get("z", m.get("z", 0)) - m.get("z", 0)) < .75
            for at in (m, to) if stays else (m,):
                if at is m or "x" in at or "z" in at:
                    at["x"], at["z"] = p["x"], p["z"]
                faces += [math.radians(at["face"])] if at.get("face") is not None else []
        if q and faces and any(math.cos(f - faces[0]) < -.2 for f in faces):
            b["set"] = [x for x in b["set"] if x is not q]
            c["back"] = None
        elif q and faces:
            dx, dz, wide, deep = math.sin(faces[0]), math.cos(faces[0]), max(q["w"], q["d"]), min(q["w"], q["d"])
            side = abs(dx) > abs(dz)
            q["w"], q["d"] = (deep, wide) if side else (wide, deep)
            q["x"] = round(p["x"] - (math.copysign(p["w"] / 2 - deep / 2, dx) if side else 0), 3)
            q["z"] = round(p["z"] - (0 if side else math.copysign(p["d"] / 2 - deep / 2, dz)), 3)
    return [c for c in found if c["sit"]]


def apart(b: dict, seen: list[dict], things: bool = False, seats: list[dict] | None = None) -> list[str]:
    """Moves whoever is inside something out of it by the shortest way the 3D set measured, and says what is still inside what. A chair's back that somebody
    faces was put on the wrong side: it changes sides. Grandpa's legs were 34 cm deep in an armchair in six shots, and the films grew a second man there (12-28).
    `seats` (from chairs()): a chair goes where its sitter goes. `things`: the furniture gives way, with what stands on it, for somebody caught between two pieces."""
    left, moved = [], set()
    for n, (s, x) in enumerate(zip(b["shots"], seen, strict=True), 1):
        for c in x.get("clips") or []:
            m = next((m for m in s["marks"] if m["who"] == c["who"]), None)
            if not m and c["deep"] <= .06:                # the product leans on it: a bear of roses 4 cm in an office chair's back stopped a whole film (12-29)
                continue
            left.append(f"shot {n}: {c['who']} is {round(100 * c['deep'])} cm inside the {c['thing']}")
            thing, (dx, dz) = b["set"][c["block"]], c["push"]
            if (n, c["who"]) in moved or c["block"] in moved:
                continue
            if own := next((k for k in seats or () if any(m is x for _, x in k["sit"])), None):       # the chair goes with whoever sits on it, in every shot
                if thing is not own["seat"] and thing is not own["back"] and id(own["seat"]) not in moved:
                    moved.add(id(own["seat"]))
                    for p in (own["seat"], own["back"] or {}, *(x for _, m in own["sit"] for x in (m, m.get("to") or {}))):
                        if "x" in p:
                            p["x"], p["z"] = round(p["x"] + dx, 3), round(p["z"] + dz, 3)
                continue
            if m and m["pose"] == "sit" and re.search(r"\bback$", thing["thing"], re.I) and not thing.get("turn"):
                turn = math.radians(m.get("face") or 0)
                seat = next((p for p in b["set"] if p is not thing and abs(p["y"] + p["h"] - thing["y"]) < .06 and math.hypot(p["x"] - thing["x"], p["z"] - thing["z"]) < .7), None)
                if seat and (thing["x"] - seat["x"]) * math.sin(turn) + (thing["z"] - seat["z"]) * math.cos(turn) > .05:
                    thing["x"], thing["z"] = round(2 * seat["x"] - thing["x"], 3), round(2 * seat["z"] - thing["z"], 3)
                    moved.add(c["block"])
                    continue
            # the seat stays under whoever sits on it, and what stands before their legs goes: a coffee table 16 cm before the sofa pushed them back in, eight times over (12-29)
            sits = m and m["pose"] == "sit" and (bool(re.search(r"\bback$", thing["thing"], re.I)) or abs(m["x"] - thing["x"]) < thing["w"] / 2 and abs(m["z"] - thing["z"]) < thing["d"] / 2)
            if m and things and not sits:
                on = [p for p in b["set"] if p is thing or abs(p["y"] - thing["y"] - thing["h"]) < .03 and abs(p["x"] - thing["x"]) < thing["w"] / 2 and abs(p["z"] - thing["z"]) < thing["d"] / 2]
                for p in on:
                    p["x"], p["z"] = round(p["x"] - dx, 3), round(p["z"] - dz, 3)
                moved.update(i for i, p in enumerate(b["set"]) if any(p is q for q in on))
                continue
            if not m:                                    # the product: its own block moves
                i = next((i for i, p in enumerate(b["set"]) if p["thing"] == c["who"] and (not p.get("only") or n in p["only"])), None)
                if i is None or i in moved:
                    continue
                m = b["set"][i]
                moved.add(i)
            moved.add((n, c["who"]))
            for at in (m, m.get("to") or {}):
                if "x" in at or at is m:
                    at["x"], at["z"] = round(at.get("x", m["x"]) + dx, 3), round(at.get("z", m["z"]) + dz, 3)
    return left


NEAR = {"extreme wide shot": 0, "wide shot": 1, "medium shot": 2, "medium close-up": 3, "close-up": 4, "extreme close-up": 5}
AGAINST = {("push in", "pull back"), ("pull back", "push in"), ("crane up", "crane down"), ("crane down", "crane up"), ("drone", "pull back"), ("fpv", "pull back")}


def _flow(shots: list[dict]) -> list[dict]:
    """What makes cuts feel random even when every shot is good: a jump from far to near, a camera that turns back on itself, and one that never moves."""
    for a, b in zip(shots, shots[1:], strict=False):
        if a.get("own") or b.get("own"):                 # a person chose this in the 3D plan and saw it
            continue
        if (a["move"], b["move"]) in AGAINST and b["join"] == "cut":
            b["move"] = "static" if a["move"] != "static" else "push in"
        jump = NEAR[b["size"]] - NEAR[a["size"]]
        if abs(jump) > 3:
            b["size"] = next(k for k, v in NEAR.items() if v == NEAR[a["size"]] + (3 if jump > 0 else -3))
        if a["move"] == b["move"] == "static":
            b["move"] = "push in"
    return shots


# ── the editor reads the plan ───────────────────────────────────────────────
LAMP = r"\b(lamp|lantern|bulb|tube|candle|fireplace|window|screen|monitor|beacon|headlight|torch|flashlight|sign|skylight)(?:e?s)?\b"
SKY = r"\b(sun\w*|moon\w*|sky|overcast|daylight|dawn|dusk|golden hour|blue hour|glow\w*|fire)\b"
WALKS = r"\b(walks?|crosses|enters|approaches|steps? (?:to|into|in|out|through|up|away|back|forward|closer|across))\b"
SITS = r"\b(?:sits|sinks|slides) (?:down|on|onto|into)\b"
TOUCHES = (r"\b(?:over|beside|on|onto) (?:hers|theirs|his(?=$|[,.;]| then| on the))\b|\bpasses (?:\w+ ){1,4}to\b|\bhands (?:him|her|them|it|the|an?)\b|\bgives (?:him|her|them)\b|"
           r"\b(?:grabs?|takes?|touches) (?:his|her|their) (?:hand|wrist|arm|shoulder)\b(?! (?:off|away|back|from|out))|\bside by side\b|\b(?:hugs?|embraces?|kisses)\b")
REACH, PACE, WORDS, BEAT = 1.4, 1.2, 2.5, 1.4         # metres between two who touch; metres, spoken words a second; seconds for one thing done


def _apart(a: dict, b: dict) -> float:
    return math.hypot(a["x"] - b["x"], a["z"] - b["z"])


TOO_FAR = r"\b(steps? (forward|back|closer|up)|walks?|crosses|reaches|knocks?|taps?|puts? (down|the)|picks? up|lifts? (his|her|their|the) hands?|kneels?|sits? down|stands? up|pours?|carries)\b"


def check(b: dict, shape: bool = True) -> list[str]:
    """What an editor would send back, each with what to do about it. Only what can be counted or measured. shape=False leaves out how the film is cut,
    for a plan that follows a reel. The line between two people, eyelines and lenses are not here: mockup.html keeps those itself."""
    out, shots, left, jumps = [], b["shots"], {}, set()
    many = shape and len(shots) > 2
    if many and shots[0]["who"] and "wide" in shots[0]["size"]:
        out.append("Shot 1 is a wide shot: on a phone the faces are a few millimetres high. Open on the face or hands in the middle of what is at stake, "
                   "medium shot or closer, and show the whole place in shot 2.")
    for i, s in enumerate(shots, 1):
        for m in s["marks"]:                             # where the shot before left them
            if was := left.get(m["who"]):
                turn = abs((m["face"] - was["face"] + 180) % 360 - 180)
                new = {**({"x": m["x"], "z": m["z"]} if _apart(m, was) > .6 else {}), **({"face": m["face"]} if turn > 60 else {}),
                       **({"pose": m["pose"]} if m["pose"] != was["pose"] and {"sit", "floor"} & {m["pose"], was["pose"]} else {})}
                if new:
                    jumps.add(was["shot"])
                    out.append(f'{m["who"]} jumps between shot {was["shot"]} and shot {i}. Either let it happen in shot {was["shot"]}: "to": {json.dumps(new)} in that mark, '
                               f"or start shot {i} where they were: {json.dumps({k: was[k] for k in new})}.")
            left[m["who"]] = {**m, **m.get("to", {}), "shot": i}
    for i, s in enumerate(shots, 1):
        ends, action = [{**m, **m.get("to", {})} for m in s["marks"]], str(s["action"])
        way = max((_apart(m, e) for m, e in zip(s["marks"], ends, strict=True)), default=0)
        if ends and i not in jumps:                      # said, but not on the map: the 3D plan, and the film after it, would stand still
            if way < .4 and re.search(WALKS, action, re.I):
                out.append(f'Somebody walks in shot {i}, but no mark says where to: add "to" with x and z.')
            if re.search(SITS, action, re.I) and not any(m["pose"] in ("sit", "floor") for m in ends):
                out.append(f'Somebody sits down in shot {i}, but no mark does: add "to" with "pose": "sit", or "floor" on the bare floor.')
        if len(ends) == 2 and re.search(TOUCHES, action, re.I) and (d := _apart(*ends)) > REACH:
            out.append(f"In shot {i} {ends[0]['who']} and {ends[1]['who']} are {d:.1f} m apart and can't reach each other. Put them 0.9 m apart, with their seats, in every shot, "
                       "or let one walk over first.")
        if s["size"] in ("close-up", "extreme close-up") and s["who"] and not s["hands"] and (m := re.search(TOO_FAR, action, re.I)):
            out.append(f"Shot {i} is a {s['size']} of a face, but its action needs more room ({m[0]}): the picture shows only the head and the shoulders. Say what the face does, "
                       "or make it a medium shot, or give the hands a shot of their own with focus hands.")
        if s.get("line") and s["angle"] in ("side view", "from behind", "overhead"):
            out.append(f"Somebody speaks in shot {i}, but {s['angle']} hides the mouth. Use eye level: the lips have to be seen.")
        beats, words = len(re.split(r"\bthen\b|;", action)), len(str(s.get("line") or "").split())
        need = max(way / PACE + (beats - (way > .4)) * BEAT, words / WORDS + .7 if words else 0)
        if need > s["seconds"] + .5:
            what = "words" if words / WORDS + .7 >= need else "action"
            out.append(f"Shot {i} needs about {math.ceil(need)} seconds for its {what} and has {s['seconds']:g}. Give it {min(10, math.ceil(need))} seconds or make the {what} shorter.")
        if shape and i > 1 and s["join"] == "cut" and all(s.get(k) == shots[i - 2].get(k) for k in ("size", "angle", "marks", "camera")) and s["hands"] == shots[i - 2]["hands"]:
            out.append(f"Shots {i - 1} and {i} are the same picture ({s['size']}, {s['angle']}): the cut will look like a fault. Change the size and the angle of one.")
    light, things = str(b["place"].get("light") or ""), " ".join(p["thing"] for p in b["set"]).lower()
    gone = [x for x in dict.fromkeys(m[1].lower() for m in re.finditer(LAMP, light, re.I)) if x.replace(" ", "") not in things.replace(" ", "")]
    if gone and b["set"]:
        out.append(f"The light comes from a {' and a '.join(gone[:2])}, but the set has none, so every shot will invent another one. Add it to \"set\" as a block where it hangs or stands.")
    elif light and not re.search(LAMP + "|" + SKY, light, re.I) and not any(len(w) > 3 and w in light.lower() for w in things.split()):
        out.append("The light has no source. Say which lamp, window or sky it comes from, and on which side.")
    if many:
        for c in b["cast"]:
            mine = [s for s in shots if c["id"] in s["who"]]
            near = max((NEAR[s["size"]] for s in mine if not s["hands"] and s["angle"] not in ("from behind", "overhead") and any(m["who"] == c["id"] and m["lead"] for m in s["marks"])), default=0)
            if len(mine) > 1 and near < 3:
                out.append(f"{c['id']} is never seen closer than a medium shot, so nobody gets to know that face. Give {c['id']} a medium close-up or close-up of their own, where it changes.")
        if len({s["seconds"] for s in shots}) == 1:
            out.append(f"Every shot lasts {shots[0]['seconds']:g} seconds, so the film has no rhythm. A close-up can be 3, the wide shot or the last one 6 or more.")
        if (n := sum(s["move"] == "push in" for s in shots)) > max(1, len(shots) // 2):
            out.append(f"{n} of {len(shots)} shots push in, so none of them means anything. Keep the one where it matters most; the others stay still, go beside or go around.")
    return out


MAP = ("size", "angle", "move", "lens", "camera", "own")


def moved(b: dict, new: dict) -> dict:
    """The plan with what a person moved in 3D, read and checked again; ValueError when it can't be filmed. Only places and camera choices are taken over: words
    and the names of things stay as they were."""
    try:
        things, shots = new["set"], new["shots"]
        if len(things) != len(b["set"]) or len(shots) != len(b["shots"]):
            raise ValueError("this is the plan of another film")
        places = {**b, "set": [{**p, **{k: q[k] for k in ("x", "y", "z", "turn")}} for p, q in zip(b["set"], things, strict=True)],
                  "shots": [{**{k: v for k, v in s.items() if k not in MAP}, **{k: t[k] for k in MAP if k in t}, "marks": t["marks"]} for s, t in zip(b["shots"], shots, strict=True)]}
        if any([m["who"] for m in s["marks"]] != [m["who"] for m in t["marks"]] for s, t in zip(b["shots"], shots, strict=True)):
            raise ValueError("somebody is missing from a shot")
    except (KeyError, TypeError) as e:
        raise ValueError("the plan is not complete") from e
    out = read(json.dumps(places))
    jumps = [sum(" jumps between shot " in x for x in check(p)) for p in (b, out)]
    if jumps[1] > jumps[0]:
        raise ValueError(next(x for x in check(out) if " jumps between shot " in x).split(". Either")[0])
    return out


FIX = """You planned this film. The editor read the plan and sent it back. Put these points right and change nothing else: the same story, people, words
and number of shots. Answer with the whole plan in the same form, as JSON only.

{points}

The plan:
{plan}"""


def plan(ask, question: str, shape: bool = True) -> dict:
    """The brief for a question. The model gets one second go: when the answer is no plan, or for what the editor found in it. The second plan
    counts only when it is better."""
    try:
        b = read(ask(question))
    except ValueError:
        return read(ask(question))
    if faults := check(b, shape):
        try:
            new = read(ask(FIX.format(points="\n".join(f"- {x}" for x in faults[:6]), plan=json.dumps(b, ensure_ascii=False))))
        except Exception:                                # noqa: BLE001 - whatever went wrong the second time, the first plan can be filmed
            return b
        same = [c["id"] for c in new["cast"]] == [c["id"] for c in b["cast"]] and len(new["shots"]) == len(b["shots"])
        if same and len(check(new, shape)) < len(faults):
            return new
    return b


# ── the stage: everybody a shot names is in its picture ─────────────────────
SEAT = r"\b(armchair|chair|couch|sofa)(?: (?:one|two|three|left|right|\d))?$"             # "beach chair two" stayed a solid block, the bear on top of it (12-27)


def _word(thing: str) -> str:
    return rf"\b{re.escape(thing.split()[-1])}s?\b"


def staged(b: dict) -> dict:
    """The plan as it can be filmed. Three of four plans of one night had the product outside the picture or 2 % of its height, and people sat inside solid chairs (12-27).
    So: a chair is a seat and a back, the product's seat stands beside the seat of whoever is with it, and a shot that names both gets a camera that sees both."""
    out = []
    for x in b["set"]:
        if x["h"] > .6 and re.search(SEAT, x["thing"], re.I) and not x.get("parts"):
            way, deep = math.radians(x["turn"]), min(.14, x["d"] * .25)
            back = (x["d"] - deep) / 2
            out += [{**x, "h": .45}, {**x, "thing": x["thing"] + " back", "h": round(x["h"] - .45, 3), "y": round(x["y"] + .45, 3), "d": round(deep, 3),
                                      "x": round(x["x"] - math.sin(way) * back, 3), "z": round(x["z"] - math.cos(way) * back, 3)}]
            for q in b["set"]:                           # what stood on top of the solid block sits on the seat now, not in the air over it
                if q is not x and abs(q["y"] - x["y"] - x["h"]) < .05 and abs(q["x"] - x["x"]) <= x["w"] / 2 and abs(q["z"] - x["z"]) <= x["d"] / 2:
                    q["y"] = round(x["y"] + .45, 3)
        else:
            out.append(x)
    b["set"], b["shots"] = out, _seated(b["shots"], out)
    thing = b["props"][0]["thing"] if b.get("product") and b.get("props") else ""      # bind() puts it first; by its name the "rose-bear-heart" was not found (12-27)
    ware = next((x for x in out if x["thing"] == thing), None)
    if not ware:
        return b
    both = [s for s in b["shots"] if s["marks"] and not s.get("elsewhere") and not s.get("camera") and s["size"] != "extreme close-up" and s["size"] != "close-up"
            and re.search(_word(thing), f"{s.get('start')} {s['action']}", re.I)]
    under = lambda x, z, y: next((q for q in out if q is not ware and abs(q["x"] - x) <= q["w"] / 2 and abs(q["z"] - z) <= q["d"] / 2 and abs(q["y"] + q["h"] - y) < .12), None)  # noqa: E731
    mine = under(ware["x"], ware["z"], ware["y"])
    for m in [m for s in both for m in s["marks"] if m["lead"] and m["pose"] == "sit"][:1]:
        theirs = under(m["x"], m["z"], m["y"] + .45)
        if mine and theirs and mine is not theirs and abs(ware["z"] - m["z"]) < .5:
            by = round(m["x"] + math.copysign((mine["w"] + theirs["w"]) / 2 + .03, ware["x"] - m["x"]) - mine["x"], 3)
            if abs(ware["x"] + by - m["x"]) < abs(ware["x"] - m["x"]):
                for q in [q for q in out if q is not theirs and (q is ware or abs(q["x"] - mine["x"]) < .2 and abs(q["z"] - mine["z"]) <= mine["d"] / 2 + .1 and abs(q["w"] - mine["w"]) < .1)]:
                    q["x"] = round(q["x"] + by, 3)
    last = None
    for s in both:
        if view := _sees(b, s, ware, last):
            last = view.pop("turn")
            s["camera"], s["lens"] = view, 40.0
    if seen := [s["camera"]["at"] for s in both if s.get("camera")]:                # it faces the camera: side-on the video model gave a faceless bear a snout (12-27)
        ware["turn"] = round(math.degrees(math.atan2(sum(p[0] - ware["x"] for p in seen), sum(p[2] - ware["z"] for p in seen))), 1)
    return b


def _sees(b: dict, s: dict, ware: dict, last: float | None = None) -> dict | None:
    """Where a camera stands that has the leading face and the product in one upright picture, both large, neither behind something. None when there is no such place.
    `last`: the side the shot before was seen from. A cut to nearly the same view looks like a mistake, so it moves by 30 degrees or more where it can: five shots of seven had one view (12-27)."""
    m = next((m for m in s["marks"] if m["lead"]), s["marks"][0])
    k = float(person(b, m["who"]).get("tall") or 1.72) / 1.72
    eye = (m["x"], m["y"] + {"sit": 1.17, "floor": .75, "lean": 1.5}.get(m["pose"], 1.62) * k, m["z"])
    half, wide = 18 / 40, 9 / 16
    box = [(ware["x"] + i * ware["w"] / 2, ware["y"] + j * ware["h"], ware["z"] + l * ware["d"] / 2) for i in (-1, 1) for j in (0, 1) for l in (-1, 1)]  # noqa: E741
    head, chest = [(eye[0] + i * .11, eye[1] + j, eye[2]) for i in (-1, 1) for j in (-.13, .15)], [(eye[0] + i * .2, eye[1] - .4, eye[2]) for i in (-1, 1)]
    mid = (ware["x"], ware["y"] + ware["h"] / 2, ware["z"])
    solid = [x for x in b["set"] if x is not ware and not x.get("only")]
    want, best = {"medium close-up": .2, "medium shot": .16}.get(s["size"], .12), None

    def hidden(a, c) -> bool:
        """Whether a block stands between two points."""
        for x in solid:
            t0, t1 = 0.0, .97
            for p, q, low, high in ((a[0], c[0], x["x"] - x["w"] / 2, x["x"] + x["w"] / 2), (a[1], c[1], x["y"], x["y"] + x["h"]), (a[2], c[2], x["z"] - x["d"] / 2, x["z"] + x["d"] / 2)):
                if abs(q - p) < 1e-9:
                    if not low < p < high:
                        t1 = -1
                    continue
                u, v = sorted(((low - p) / (q - p), (high - p) / (q - p)))
                t0, t1 = max(t0, u), min(t1, v)
            if t0 < t1:
                return True
        return False
    for turn in range(-75, 76, 15):
        for far in (.9, 1.1, 1.3, 1.6, 1.9, 2.3, 2.8, 3.4):
            for up in (-.1, .1, .3):
                for part in (.35, .5, .65):
                    aim = tuple(e + (w - e) * part for e, w in zip(eye, mid, strict=True))
                    at = (aim[0] + far * math.sin(math.radians(turn)), eye[1] + up, aim[2] + far * math.cos(math.radians(turn)))
                    fwd = [(q - p) / math.dist(at, aim) for p, q in zip(at, aim, strict=True)]
                    flat = math.hypot(fwd[0], fwd[2])
                    right = (-fwd[2] / flat, 0, fwd[0] / flat)
                    top = (right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0])

                    def on(points):
                        d = [[q - p for p, q in zip(at, x, strict=True)] for x in points]  # noqa: B023
                        deep = [sum(i * j for i, j in zip(v, fwd, strict=True)) for v in d]  # noqa: B023
                        if min(deep) < .4:
                            return None
                        xs = [sum(i * j for i, j in zip(v, right, strict=True)) / z / half / wide for v, z in zip(d, deep, strict=True)]  # noqa: B023
                        ys = [sum(i * j for i, j in zip(v, top, strict=True)) / z / half for v, z in zip(d, deep, strict=True)]  # noqa: B023
                        return min(xs), max(xs), min(ys), max(ys)
                    f, w, c = on(head), on(box), on(chest)
                    if not f or not w or not c or max(-f[0], f[1], -w[0], w[1]) > .92 or f[3] > .85 or w[2] < -.95 or min(f[1], w[1]) > max(f[0], w[0]) and min(f[3], w[3]) > max(f[2], w[2]):
                        continue
                    face = abs((math.degrees(math.atan2(at[0] - eye[0], at[2] - eye[2])) - m["face"] - m.get("look", 0) + 180) % 360 - 180)
                    cost = (abs(math.log((f[3] - f[2]) / 2 / want)) + 1.2 * max(0, math.log(.3 / ((w[3] - w[2]) / 2))) + max(0, face - 40) / 40 + max(0, -.95 - c[2]) + abs(turn) / 300
                            + max(0, .15 - f[3]) + 3 * (hidden(at, eye) + hidden(at, mid)) + (last is not None and abs(turn - last) < 30) * .8)
                    if best is None or cost < best[0]:
                        best = cost, {"at": [round(v, 3) for v in at], "aim": [round(v, 3) for v in aim], "turn": turn}
    return best[1] if best and best[0] < 3 else None


# ── what every model is told in the same words ──────────────────────────────
def _s(text) -> str:
    """A sentence: trimmed, capital first, one full stop."""
    t = " ".join(str(text or "").split()).strip(" .")
    return t[:1].upper() + t[1:] + "." if t else ""


def person(b: dict, who: str) -> dict:
    return next((c for c in b["cast"] if c["id"] == who), {})


def people(b: dict, shot: dict) -> str:
    return " and ".join(str(person(b, w).get("look", "")).strip(" .") for w in shot["who"])


def light(b: dict) -> str:
    """With the name of the light spelled out: a model knows "Rembrandt" as a painter first."""
    return _s(lexicon.expand(str(b["place"].get("light") or ""), "light"))


def grade(b: dict) -> str:
    c = b["camera"]
    return ", ".join(lexicon.expand(str(x), "colour", "texture").strip(" .") for x in (c.get("palette") or "", c.get("contrast") or "", c.get("stock") or MEDIA[b["medium"]]["stock"]) if str(x).strip())


def bed(b: dict) -> list[str]:
    """The steady sounds of the place."""
    p = b["place"]
    said = p.get("sounds") if isinstance(p.get("sounds"), list) else re.split(r",|;| and ", str(p.get("sound") or ""))
    return [x for x in (" ".join(str(y).split()).strip(" .") for y in said) if x][:3]


def heard(b: dict, n: int) -> list[str]:
    s = b["shots"][n]
    own = [x["what"] for x in s.get("sounds") or []] or [x for x in [str(s.get("sound") or "").strip(" .")] if x]
    return own + bed(b) or ["quiet"]


def video(b: dict, n: int) -> str:
    """LTX-2.5: one paragraph in the order its makers train on, everything visible or audible, dialogue in quotes."""
    s = b["shots"][n]
    who = people(b, s)
    first = str(person(b, s["who"][0]).get("look", "the subject")).split(",")[0].strip(" .") if s["who"] else "the place"
    move = MOVES[s["move"]].format(s="the " + re.sub(r"^(a|an|the)\s+", "", first, flags=re.I))
    article = "An" if s["size"][0] in "aeiou" else "A"
    said = ""
    if s.get("line"):
        v = str(person(b, s["speaker"]).get("voice") or "").strip(" .")
        said = f'{"She or he" if not v else "In a voice that is " + v + ", the speaker"} says: "{str(s["line"]).strip()}"'
    place = b["place"]
    return " ".join(x for x in (
        f"{article} {s['size']}, seen {'from ' if s['angle'] in SIZES else ''}{s['angle']}, shows {who or str(place.get('look')).strip(' .')}.",
        _s(s.get("start")), _s(place.get("look")) if who else "", _s(place.get("when")), light(b),
        _s(s["action"]), _s(move), said,
        _s("The sound is " + ", ".join(heard(b, n)) + (", no music" if not re.search(r"\bmusic|radio|song\b", " ".join(heard(b, n)), re.I) else "")),
        _s(grade(b))) if x)


MARK = r"\b(scars?|scarred|bruis\w+|warts?|moles?|acne|pimples?|blemish\w*|wounds?|birthmark|sun-spotted|spots?|crooked)\b"


def plain(look: str) -> str:
    """Somebody's look without the marks on the skin. The chart shows them as they are; named again, an old scar came back as a fresh wound (12-23)."""
    kept = []
    for part in re.split(r",\s*", look):
        if re.search(MARK, part, re.I):                  # "close-cropped hair and a small scar through one eyebrow" keeps the hair
            part = " and ".join(x for x in re.split(r"\s+and\s+|\s+with\s+(?=an? \w+ (?:scar|mole))", part) if not re.search(MARK, x, re.I))
        kept += [part] if part.strip() else []
    return ", ".join(kept) or look


def called(b: dict, who: str) -> str:
    """What to call somebody who can be seen: "the tired waitress". A model knows no names."""
    look = str(person(b, who).get("look") or "the person")
    first = re.sub(r"^(a|an|the)\s+", "", re.split(r",| of about | of \d| with | in a | in an | wearing ", look)[0].strip(" ."), flags=re.I)
    years = re.match(r"(?:an? )?(?:man|woman) of (?:about )?(\d+)", look, re.I)
    return f"the {'old ' if years and int(years[1]) >= 65 else ''}{first}"


def tag(look: str, words: int = 34) -> str:
    """What tells somebody or something apart, in one line: "A man of 80, bald on top, brown knitted cardigan". The video model has the chart for the rest. With the whole
    description as a label a man wore the bear's roses, with "the old man" he was some old man (12-27)."""
    out: list[str] = []
    for i, part in enumerate(x.strip(" .") for x in str(look).split(",")):
        if i and re.search(r"\b(skin|pores|wrinkles?|eyebrows?|brows|nose|jaw|lips|eyes|build|cheeks?|face|writing|handwriting|print(?:ed)?)\b", part, re.I):
            continue
        if out and len(" ".join([*out, part]).split()) > words:
            break
        out.append(part)
    return ", ".join(x for x in out if x)


def extras(b: dict, n: int, things: list[str]) -> list[dict]:
    """The small things that are only in this shot: a mug, a bowl of popcorn. No picture shows them, so they have to be named: the video model saw a flat block in the
    plan next to the rose bear, and a croissant became a block of roses, a bowl a tub with roses on it (12-28)."""
    return [o for o in b.get("set") or [] if n + 1 in (o.get("only") or []) and o["thing"] not in things and max(o["w"], o["d"]) < .5]


def placed(b: dict, n: int, things: list[str]) -> str:
    """Where everybody and each of `things` is in a shot, told from the 3D plan alone. The writer's own words said "leans in behind its shoulder" of a man the plan had
    beside it, and the video model filmed both: two men, two bears (12-27)."""
    small = extras(b, n, things)
    here = [o for o in b.get("set") or [] if n + 1 in (o.get("only") or [n + 1]) and o not in small]

    def under(x: float, z: float, y: float) -> str:
        ways = [o for o in here if o["thing"] not in things and abs(o.get("y", 0) + o["h"] - y) < .16 and not re.search(r"\b(floor|wall|back|rug|carpet)\b", o["thing"])
                and math.hypot(o["x"] - x, o["z"] - z) < max(o["w"], o["d"]) / 2 + .1]
        return min(ways, key=lambda o: math.hypot(o["x"] - x, o["z"] - z))["thing"] if ways else ""
    out, marks = [], b["shots"][n].get("marks") or []
    for m in marks:
        on = under(m["x"], m["z"], .45 + (m.get("y") or 0)) if m.get("pose") in ("sit", "lie") else ""
        how = {"sit": "sits", "lie": "lies", "kneel": "kneels", "crouch": "crouches"}.get(m.get("pose"), "stands")
        out.append(f"{_s(called(b, m['who']))[:-1]} {how}{' on the ' + on if on else ''}.")
    for o in {o["thing"]: o for o in sorted(here, key=lambda o: bool(o.get("only"))) if o["thing"] in things}.values():      # one that is only in this shot stands for the other
        near = min(marks, key=lambda m: math.hypot(m["x"] - o["x"], m["z"] - o["z"]), default=None)
        on = under(o["x"], o["z"], o["y"]) if o.get("y") else ""
        which = "another" if any(x.endswith(f" on the {on}.") for x in out) else "the"
        out.append(f"The {o['thing']} is{f' on {which} {on}' if on else ' there'}" + (f" beside {called(b, near['who'])}" if near and math.hypot(near["x"] - o["x"], near["z"] - o["z"]) < 1.3 else "") + ".")
    for o in small:
        on = under(o["x"], o["z"], o["y"]) if o.get("y") else ""
        out.append(f"{_s(re.sub(r'^(?:an?|the) ', '', o['thing']))[:-1]}{f' on the {on}' if on else ''}, real and whole.")
    return " ".join(out)


def once(text: str, things: list[str]) -> str:
    """What happens, without saying again where everybody sits. "The bear sits in the armchair; the man beside it looks down" after "The man sits on the chair. The bear is on
    the armchair" gave two men and two bears, three times in a row (12-27)."""
    for t in things:
        # a clause that only seats the thing goes; what it wears stays: "the rose bear with a small blanket over its legs"
        text = re.sub(rf"\bthe {re.escape(t)} (?:sits|is sitting|stands|rests|is)\b[^,;.]*(?:, (?=an? )([^;.]*)|)([;.]) *",
                      lambda m, t=t: f"the {t} with {m[1]}{m[2]} " if m[1] else "", text, flags=re.I)
        text = re.sub(rf",? with the {re.escape(t)} (?:on|in|at) the [^,;.]*?(?=,|;|\.| then | and |$)", "", text, flags=re.I)
        text = re.sub(rf" (?:beside|next to|behind) the {re.escape(t)}\b(?: (?:on|in) the [\w ]+?(?=,|;|\.| then | and |$))?", "", text, flags=re.I)
    text = re.sub(r" (?:beside|next to|behind) (?:it|him|her|them)\b", "", text, flags=re.I)
    return re.sub(r"(^|[.;] )([a-z])", lambda m: m[1] + m[2].upper(), text.strip())


def nameless(b: dict, text: str) -> str:
    """The same words with "the waitress" for "Mia". With "a man of 28 on the right" and "Dan stands at the door" in one prompt a picture gets two men."""
    for c in b["cast"]:
        text = re.sub(rf"\b(?:the\s+)?(?:(?:old|young|little)\s+)?{re.escape(c['id'])}\b", called(b, c["id"]), str(text or ""), flags=re.I)
    return text


def start(b: dict, n: int) -> str:
    """The first frame in words, without what is said about people who are not in it: "the teacher stands across from her" put a man behind her (3 of 3, 12-23)."""
    s = b["shots"][n]
    gone = [c["id"] for c in b["cast"] if c["id"] not in s["who"]]
    parts = re.split(r"(?<=[.;])\s+|,\s+(?=while |and )", str(s.get("start") or ""))
    return nameless(b, " ".join(p for p in parts if not any(re.search(rf"\b{re.escape(g)}\b", p, re.I) for g in gone)))


LIVELY = r"\b(laugh|smil|grin|giggl|cry|cries|crying|weep|shout|scream|sing|talk|speak|chat|yell|cheer|sob)\w*"


def motion(b: dict, n: int) -> str:
    """The film from its finished first frame: only what moves. Told again what the place and the people look like, the video model staged them
    anew after the first frame and cut away from it (2 of 2)."""
    s = b["shots"][n]
    said, face = nameless(b, s["action"]), nameless(b, s.get("face") or "")
    # left open, a face gets lively: an old woman who only had to listen began with a laugh (12-23)
    # closed lips and a mouth that falls open were asked for in one breath, and a man smiled at what should have frightened him (12-24)
    opens = re.search(r"\b(mouth|jaw|gasp\w*|yawn\w*|scream\w*|shout\w*|laugh\w*|sing\w*|eats?|eating|bites?|drinks?)\b", f"{said} {face}", re.I)
    calm = "" if s.get("line") or not s["who"] else "Nobody speaks" + ("" if opens else ", the lips stay closed") + ("." if face or re.search(LIVELY, said, re.I) else ", the faces stay calm and serious.")
    walks = any((m.get("to") or {}).keys() & {"x", "z"} for m in s.get("marks") or [])
    way = "the camera glides slowly sideways" if s["move"] == "side tracking" and not walks else MOVES[s["move"]]
    voice = str(person(b, s["speaker"]).get("voice") or "").strip(" .")
    who = called(b, next((m["who"] for m in s.get("marks") or [] if m.get("lead")), s["who"][0])) if s["who"] else "the place"
    return " ".join(x for x in ("One continuous shot without cuts, the same picture coming to life.", _s(said), _s(face), _s(way.format(s=who)),
                                f'{_s(called(b, s["speaker"]))[:-1]} says{", in a voice that is " + voice if voice else ""}: "{str(s["line"]).strip()}"' if s.get("line") else "",
                                calm, "Everything that is not named stays still and unchanged.") if x)


def still(b: dict, n: int) -> str:
    """Z-Image, Chroma, Ideogram: what it is, who, where, how it sits, the light, and the camera last."""
    s, m, place = b["shots"][n], MEDIA[b["medium"]], b["place"]
    return " ".join(x for x in (
        f"{m['format']}, {s['size']}, {s['angle']}: {people(b, s) or str(place.get('look')).strip(' .')}.", _s(s.get("start")),
        _s(place.get("look")) if s["who"] else "", _s(place.get("when")), light(b),
        "Real skin with pores and uneven tone, creased cloth, small signs of use." if m["real"] and s["who"] else "",
        _s(", ".join(x for x in (str(b["camera"].get("lens") or "").strip(" ."), grade(b)) if x))) if x)


def _bare(b: dict, text: str) -> str:
    """Words about the place without the people and things of the story: "the man and the bear stay readable" painted both into the empty train (12-27)."""
    about = "|".join([*(_word(p["thing"]) for p in b.get("props") or []), *(rf"\b{re.escape(c['id'])}\b" for c in b["cast"]), r"\b(?:faces?|people|person|passengers?|m[ae]n|wom[ae]n)\b"])
    return ", ".join(x for x in re.split(r",\s*", text) if not re.search(about, x, re.I))


def scene_look(b: dict) -> str:
    """`look` for film_from_3d: the place, light and film, without the people."""
    return " ".join(x for x in (_s(_bare(b, str(b["place"].get("look") or ""))), _s(b["place"].get("when")), light(b),
                                _s(", ".join(x for x in (_bare(b, str(b["camera"].get("lens") or "")).strip(" ."), grade(b)) if x))) if x)


GREY = "a plain solid mid-grey background"


BELOW_WAIST = r"(?:\b(?:and|with|over)\s+)?(?:\b(?!and\b|with\b|over\b)[\w-]+\s+){0,4}\b(?:trousers|pants|jeans|skirt|shorts|shoes?|boots?|sneakers|sandals|socks?|slippers|leggings|tights|heels)\b"


def sheet_panels(look: str, real: bool = True, stock: str = "") -> dict[str, str]:
    """The three pictures of a character sheet: the face, and the whole body from the front and from behind. The two bodies
    are drawn from the face (as image 1). previz.character_sheet puts them side by side. "plain" is the face for Ideogram: told like a snapshot it draws skin,
    told like a portrait it draws a model."""
    end = ("Soft even light from the front left. " + ("Real skin with pores and uneven tone. " if real else "") + _s(stock)).strip() + " No props, no writing."
    keep = "The same person as in image 1: the same face, hair, skin tone, clothes and colours. One person, once, in one single picture."
    # told of trousers and shoes, the close-up showed them: a boy from above with a giant head (12-26)
    head = ", ".join(x for x in (re.split(BELOW_WAIST, part, maxsplit=1, flags=re.I)[0].strip() for part in look.strip(" .").split(", ")) if x) or look.strip(" .")
    return {"plain": f"A plain, unedited close-up photograph of the face of {head}. The head fills most of the picture, from the hair to the collar, no hands, the camera at the height of the eyes. Facing the camera "
                     "with a neutral, relaxed face, not posing. Nothing behind but an even mid-grey wall, soft daylight from one side. Visible pores, fine hairs, uneven skin tone, a few stray hairs. Sharp eyes, natural colours, slight sensor noise.",
            "face": f"Close-up portrait, the head filling most of the picture, of {head}. Facing the camera, neutral expression, mouth closed, on {GREY}. {end}",
            "front": f"{keep} Now a full body picture from head to shoes, standing upright, facing the camera, arms relaxed at the sides, feet on the "
                     f"ground, space above the head and below the shoes, on {GREY}. {look.strip(' .')}. {end}",
            "back": f"{keep} Now a full body picture from head to shoes, seen exactly from behind, the back of the head to the camera, standing "
                    f"upright, arms relaxed at the sides, space above the head and below the shoes, on {GREY}. {look.strip(' .')}. The back of the coat, shirt or dress is plain cloth: buttons, lapels, zips, pockets and the opening are at the front and can't be seen. {end}"}


def location_sheet(b: dict) -> str:
    """The empty place from four sides, so a cut to another angle lands in the same room."""
    m = MEDIA[b["medium"]]
    return (f"Location reference of one place without people, four panels in a two by two grid. {_s(b['place'].get('look'))} "
            f"{_s(b['place'].get('when'))} {light(b)} Top left: the whole place, wide. Top right: the same place from the opposite side. "
            "Bottom left: the spot where the action happens, closer. Bottom right: a detail of its materials. The same furniture, "
            f"colours and light in all four. No writing. {_s(', '.join(x for x in (m['stock'], grade(b)) if x))}")


def sheet(b: dict) -> str:
    """The brief as a page a person can read and correct."""
    out = [f"# {b.get('title') or 'Untitled'}", "", str(b.get("logline") or ""), "", f"Medium: {b['medium']}", "", "## Cast"]
    out += [f"- **{c['id']}**: {c['look']}" + (f" Moves: {c['manner']}." if c.get("manner") else "") for c in b["cast"]] or ["- nobody"]
    out += ["", "## Place", _text(b["place"], "look"), f"When: {b['place'].get('when', '')}", f"Light: {b['place'].get('light', '')}",
            f"Sound: {', '.join(bed(b))}", "", "## Camera", f"{b['camera'].get('lens', '')}. {grade(b)}", "", "## Shots"]
    for i, s in enumerate(b["shots"], 1):
        out.append(f"{i}. {s['size']}, {s['angle']}, {s['move']}, {s['seconds']:g} s: {s['action']}" + (f' "{s["line"]}"' if s.get("line") else ""))
    out += ["", "## Never changes", *[f"- {x}" for x in b.get("constant") or []]]
    if faults := check(b):
        out += ["", "## The editor would change", *[f"- {x}" for x in faults]]
    return "\n".join(out)
