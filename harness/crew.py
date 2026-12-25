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
POSES = ("stand", "sit", "lean", "walk", "run", "reach", "startle", "lie", "fall")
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
    "selfie": "{s} holds the camera at arm's length, and it sways a little with the arm",
    "pendulum": "the camera swings from one side to the other and back in one smooth arc",
    "handheld": "the camera is handheld, with small natural shifts of weight",
}
MEDIA = {
    "film": {"format": "Film still", "real": True, "stock": "35mm film, natural colour, soft contrast, fine grain"},
    "phone": {"format": "Plain unedited snapshot that fills the whole frame", "real": True, "stock": "deep focus, slight sensor noise, plain colours"},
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
 "cast": [{{"id": "one lower-case word", "tall": "height in metres: 1.72 for a man, 1.2 for a child of 7, the height of its back for an animal", "body": "only for an animal: cat, dog or mouse", "heads": "only in an animated medium: how many heads high the figure is, 2.5 for a round puppet, 7 for a grown person", "look": "a man or a woman of what age, build, hair, face with one imperfection, exact clothes and their colours", "manner": "posture and how they move", "voice": "pitch, pace, accent"}}],
 "place": {{"look": "what is there, materials, wear, colours, what lies about", "when": "time of day and weather", "light": "a light from the list below, then its source in this place, from which side, hard or soft, and where it stays dark", "sounds": ["1 to 3 steady quiet sounds of the place, each in 2 to 5 plain words, e.g. rain on a window"]}},
 "set": [{{"thing": "counter", "x": 0, "z": 0, "w": 4, "h": 1.05, "d": 0.7, "y": 0, "turn": 0, "round": false, "colour": "#e8dcc0"}}],
 "props": [{{"thing": "a thing of the set the story is about, by its name there; 0 to 2 of them", "look": "what it is, shape, material, colours, one mark of use"}}],
 "camera": {{"lens": "a focal length and why the picture looks as it does, e.g. 35mm, the room stays readable behind them", "stock": "film stock or texture", "palette": "3 or 4 named colours", "contrast": "how deep the shadows go"}},
 "shots": [{{"size": "one of: {sizes}", "angle": "one of: {angles}", "move": "one of: {moves}", "seconds": "a number from 3 to 8: a close-up short, the last shot longer", "who": ["ids in the picture, left to right"], "join": "cut, or continue when the camera simply keeps rolling from the shot before", "start": "the first frame: where each one is, what their hands hold, what stands on the table", "marks": [{{"who": "id", "x": 0, "z": -0.9, "y": 0, "face": 0, "pose": "one of: {poses}", "to": {{"x": 0, "z": 0, "face": 0, "pose": "only what is different at the end of the shot, or leave to out"}}}}], "focus": "the id the shot is about, hands when it is about what they do, a thing of the set when nobody is in the shot, or empty for everyone", "action": "1 to 3 beats in the present tense, each something a body does, joined with then", "face": "what the face shows from the first second to the last, small and exact: tired eyes, then the corners of the mouth lift; empty when no face is seen", "line": "words spoken in this shot, or empty", "speaker": "id or empty", "say": "what a narrator says over this shot, one short spoken sentence, or empty; a film has a narrator or people who speak, never both", "sounds": [{{"what": "a cup put down on a table", "at": 2.5}}], "end": "the last frame: what is different from the first"}}],
 "music": "instruments, mood and tempo of quiet music under the whole film, no vocals; or empty when silence is stronger", "score": {{"from": "the number of the shot the music comes in with; 1, or later when something in the story starts it"}},
 "narrator": "Miles, a warm man, or Zoey, a young woman; empty without a narrator",
 "constant": ["what must never change between shots"]}}

The trade's own words, to choose from (use the exact names):
{terms}

The set is a 3D model of the place, in metres, built once for all shots: 4 to 14 blocks for the walls, furniture, the lamps and windows
the light comes from and large things a viewer would remember, each in its real size and colour. x goes right, z comes towards the viewer, y is the height of its underside (a window
in a wall has y 1). Leave the side of z above 3 open. "marks" say where people are at the start of the shot, on the same map: standing on free
floor, not inside a block; a seated person has y = seat height minus 0.45. face 0 looks towards +z, 90 to +x, 180 away, -90 to -x; people who talk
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
        to = m.get("to") if isinstance(m.get("to"), dict) else {}
        end = {**{k: _num(to[k], *lim, out[-1].get(k, 0)) for k, lim in (("x", (-40, 40)), ("z", (-40, 40)), ("y", (0, 6)), ("face", (-360, 360)), ("look", (-80, 80))) if k in to},
               **({"pose": _pick(to["pose"], POSES, out[-1]["pose"])} if to.get("pose") else {})}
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
    b["props"] = [{"thing": p["thing"], "look": str(p["look"])} for p in b.get("props") or [] if isinstance(p, dict) and p.get("thing") in names and p.get("look")][:2]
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
        out[-1].update(marks=_marks(out[-1], who, before), hands=_hands(out[-1]), sounds=_sounds(s.get("sounds")),
                       join="continue" if len(out) > 1 and str(s.get("join") or "").strip().lower().startswith("cont") else "cut")
    if not out:
        raise ValueError("the brief has no shots")
    if any(s.get("line") for s in out):                  # two kinds of voice in one film fight for the same second
        for s in out:
            s["say"] = ""
    for s in out:
        s["say"] = " ".join(str(s.get("say") or "").split())[:240]
        if s["say"]:
            s["seconds"] = min(10.0, max(s["seconds"], math.ceil(2 * (len(s["say"].split()) / WORDS + .6)) / 2))
    b["shots"] = _flow(out)
    return b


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
                       **({"pose": m["pose"]} if (m["pose"] == "sit") != (was["pose"] == "sit") else {})}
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
            if re.search(SITS, action, re.I) and not any(m["pose"] == "sit" for m in ends):
                out.append(f'Somebody sits down in shot {i}, but no mark does: add "to" with "pose": "sit".')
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
    first = re.split(r",| of about | of \d| with | in a | in an | wearing ", str(person(b, who).get("look") or "the person"))[0].strip(" .")
    return "the " + re.sub(r"^(a|an|the)\s+", "", first, flags=re.I)


def nameless(b: dict, text: str) -> str:
    """The same words with "the waitress" for "Mia". With "a man of 28 on the right" and "Dan stands at the door" in one prompt a picture gets two men."""
    for c in b["cast"]:
        text = re.sub(rf"\b(?:the\s+)?{re.escape(c['id'])}\b", called(b, c["id"]), str(text or ""), flags=re.I)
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


def scene_look(b: dict) -> str:
    """`look` for film_from_3d: the place, light and film, without the people."""
    return " ".join(x for x in (_s(b["place"].get("look")), _s(b["place"].get("when")), light(b),
                                _s(", ".join(x for x in (str(b["camera"].get("lens") or "").strip(" ."), grade(b)) if x))) if x)


GREY = "a plain solid mid-grey background"


def sheet_panels(look: str, real: bool = True, stock: str = "") -> dict[str, str]:
    """The three pictures of a character sheet: the face, and the whole body from the front and from behind. The two bodies
    are drawn from the face (as image 1). previz.character_sheet puts them side by side. "plain" is the face for Ideogram: told like a snapshot it draws skin,
    told like a portrait it draws a model."""
    end = ("Soft even light from the front left. " + ("Real skin with pores and uneven tone. " if real else "") + _s(stock)).strip() + " No props, no writing."
    keep = "The same person as in image 1: the same face, hair, skin tone, clothes and colours."
    return {"plain": f"A plain, unedited close-up photograph of the face of {look.strip(' .')}. The head fills most of the picture, from the hair to the collar, no hands. Facing the camera "
                     "with a neutral, relaxed face, not posing. Nothing behind but an even mid-grey wall, soft daylight from one side. Visible pores, fine hairs, uneven skin tone, a few stray hairs. Sharp eyes, natural colours, slight sensor noise.",
            "face": f"Close-up portrait, the head filling most of the picture, of {look.strip(' .')}. Facing the camera, neutral expression, mouth closed, on {GREY}. {end}",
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
