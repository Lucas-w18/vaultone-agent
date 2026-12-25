"""From a brief to a film, in the order a studio works: a 3D mock-up of every shot, the cast, a still drawn over each mock-up, touch-ups,
then every still moving, and one cut with sound.

The mock-up decides the camera and where everybody is, because the picture models ignore words like "overhead" or "close-up". The set is
built once, so a cut to another angle lands in the same room. The character sheets decide who it is, the brief the light and the
film stock. Each step leaves its result in the film's folder and is skipped when that is there: a restart loses nothing, and
one still can be done again without the others.

The shapes stay plain on purpose: they decide who stands where and how the camera goes, nothing else. Drawn over detailed bodies the same shots came
out worse (12-23, 12 pairs).

  brief.json  mock1.png  outside1.mp4  cast-<id>.png  still1.png  shot1.mp4  film.mp4
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import re
import subprocess
import sys

from . import crew

WIDE, TALL = (1920, 1088), (1088, 1920)
KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_skills", "code-video", "scripts")
FIGURES = ("yellow", "blue", "red", "green")            # the dummies in mockup.html, in the order of the cast
TAKES = 3
FINE = 20                                             # steps of the editor. The 4-step shortcut gave metallic hair, hard contrast and a visible square round a face
CUT = 4.2                                             # the square around a face, in heads
ACTOR = ("The person in image 1 is played by the actor in image 2. Change only the facial features to this actor's: same bone structure, nose, eyes, freckles and hair colour. "
         "Everything else in image 1 stays exactly as it is: head position, tilt and size, gaze, expression, hairstyle, shadows, light, colours, clothes and background. "
         "Natural unretouched photograph.")
CAST = ("Edit image 1, a frame from a feature film. {each} Take only who they are and what they wear from the other images, not their pose, expression, gaze, light or grey background. "
        "Everything else in image 1 stays exactly as it is: camera, framing, light, the place, every object, and each person's size, place, pose, tilt of the head, "
        "direction of the eyes, expression and hands. An unretouched photograph with natural skin.")
ROOM = ("Image 1 is a rough montage: {who} cut out and laid over a blurred picture of the room. Make one real photograph of it, an unretouched frame from a feature film. The camera, the framing, and {who} with face, pose, size, "
        "hair and clothes stay exactly as they are. The room gets sharp and finished where it is blurred, in the colours and materials image 1 shows: smooth plain walls{things}. {look} Ghosts, smudges and cut edges are gone; the light of "
        "image 1 falls on everything, with soft contact shadows. No window, furniture or object is added.")
PUT = ("Edit image 1. Put {things} of image 2, cut out on grey there, back at the same place, in the same size and turned the same way as in image 2, standing firmly with a soft contact shadow in the light of image 1. What it stands on keeps the "
       "material and colour of image 1. Everything else in image 1 stays exactly as it is. One real photograph.")
PRODUCT = ("Edit image 1. The {thing} in it becomes exactly the {thing} from image 2: the same surface, the same small parts in the same size and number, the same shape and colours, nothing added "
           "({look}). It keeps the place, size and direction it has in image 1, lit by the light of image 1, with its soft shadow on what it stands on. There is only one of it. Everything else in "
           "image 1 stays exactly as it is. An unretouched photograph.")
WARE = ("Image 1 is a photo of a real product, the {thing}: {look}. Image 2 is cut out of a film still in which this same product stands. Somebody will buy it because of the film, so it has to be the real one.\n"
        "Compare them part by part: 1. the outline and the proportions of its parts; 2. what the surface is made of, and how large and how many its small parts are; 3. the colours, allowing for the light; "
        "4. everything on it, such as ribbons, bows, labels and print: there, in the same place, in the same colour; 5. nothing added that the real one doesn't have, such as eyes, a nose, a mouth, legs or a box; "
        "6. there is one of it, whole. Another side of it, softness, or print too small to read are not mistakes.\n"
        'Answer with JSON only: {{"ok": true or false, "problem": "what differs, or empty", "fix": "one short sentence for the artist, or empty"}}')
RIGHT = ("The FIRST image is a 3D mock-up of a film shot, made of simple shapes. The SECOND is the first frame of the film made from it.\n"
         "The cone on a figure's head is its nose. {sides}Look like a strict director. 1. Does the second show the same number of people, in the same places and about the same size, looking the same way? "
         "2. Is the camera's height, angle and distance the same? 3. Is everybody whole, with two arms, two legs and normal hands, nobody copied or "
         "cut in pieces? 4. Is any block figure, mannequin, plain grey room or empty studio still left? 5. Any stray writing, or several pictures in one? "
         "6. Look closely at every neck, collar, shoulder and hand: is anything see-through, doubled or ghosted, one thing showing through another?\n"
         "{same}Ignore light, material and small things added in the background.\n"
         'End with one line of JSON: {{"ok": true or false, "problem": "the worst fault, or empty", "fix": "what the picture must show instead, in one '
         'positive sentence, or empty"}}')
SAME = ("7. The other images are the actors' charts, in this order: {who}. Is everybody whose face can be seen clearly the same actor as on the chart: face shape, eyes, "
        "nose, mouth, hair colour, beard, age, and the same clothes?\n")


TWO = ("The FIRST image is the first frame of a film shot. The SECOND is a sheet of twelve moments of take A, the THIRD the same of take B, both left to right, top to bottom. "
       "The shot should show: {want}.{face}\nAn editor said about take A: {first}\nWhich take goes into the film? Judge like a strict director, in this order: nothing appears, vanishes, "
       'melts or doubles; faces and hands are right and stay the same person; the action happens; the acting is believable and fits. Answer as JSON only: {{"better": "A" or "B", "why": "one sentence"}}')
DAILIES = ("The FIRST image is the first frame of a film shot. The SECOND is a sheet of {n} moments of that shot, left to right, top to bottom, one every "
           "{step:.2f} s. It should show: {want}\n"
           "Watch it like a strict editor. Does anything appear from nowhere, vanish, float or change into something else? Does a hand, face or body bend "
           "wrongly, or a person turn into another one? Does the picture dissolve or double? Does the action not happen at all?\n"
           "Small changes of light and unclear details are fine.\n"
           'End with one line of JSON: {{"ok": true or false, "problem": "the worst fault and at which moment, or empty", "fix": "what must be seen instead, in '
           'one positive sentence, or empty"}}')
CHART = ("This is the reference sheet of one character for a film, on plain grey. Everything later is drawn from it, so one mistake here is in every shot. The character: {look}\n"
         "Check each point by looking, not by guessing:\n"
         "1. Left: one large close-up of the face, from the front, eyes open, nothing of the head cut off at the sides.\n"
         "2. Middle: the whole body from the front down to the shoes, WITHOUT a head. Any chin, beard, mouth, ear, hat or face left on it is a mistake.\n"
         "3. Right: the whole body from BEHIND, with the back of the head. A face, buttons, a zip or an open coat on this side is a mistake.\n"
         "4. Both bodies wear the same clothes, colours and shoes, the ones in the description, and belong to the same character as the face.\n"
         "5. Two arms, two hands, two legs, two shoes each; nothing doubled, melted, floating or missing.\n"
         'Answer with JSON only: {{"ok": true or false, "problem": "which point and what is wrong, or empty", "fix": "one short sentence for the artist, or empty"}}')
LIKE = ("The FIRST image is an actor's chart: the face large on the left. The next {n} are drafts of a film frame, numbered 1 to {n}. In which draft is it most clearly the same person: "
        "age and wrinkles, face shape, eyes, nose, mouth, hair, and the same clothes? Compare the skin and the age first.\nEnd with one line of JSON: {{\"best\": the number}}")
DRAFTS = 3                                              # of a close shot of one face
BEST = ("The FIRST image is a 3D plan of a film shot. The next {n} are takes of its first frame, numbered 1 to {n}. Which one would a director keep? "
        "First: nobody extra, copied or cut in pieces, whole bodies, normal hands. Then: the same people in the same places, the same camera. Then: how real "
        'and beautiful it is.\nEnd with one line of JSON: {{"best": the number}}')
HUES = ((12, "red"), (40, "orange"), (68, "yellow"), (165, "green"), (195, "teal"), (258, "blue"), (290, "purple"), (335, "pink"), (361, "red"))
# after every delay: without it a mix of one track dropped the silence a voice waits through, and both lines of a film were heard 9 s early (12-23)
EARLY = 36                                              # ms: how far loudnorm puts a voice before its lips, the same in 6 measurements of two films
HOLD = "aresample=async=1:first_pts=0"
BED, FOLEY, KNOCK, VOICE, MUSIC = -36, -27, -25, -17, -23        # loudness: the place is felt, the actions are noticed, words are understood


def seam(old, new, cx: float, cy: float, head: float, turns: int = 180, steps: int = 40) -> list[tuple[float, float]]:
    """The closed line around a head along which two pictures of it differ least. A soft edge at a fixed distance ran through the collar, and where the
    two collars were not the same both were seen, one through the other. Here the picture changes over on the neck and the plain wall."""
    from PIL import ImageChops, ImageFilter
    diff = ImageChops.difference(old, new).convert("L").filter(ImageFilter.BoxBlur(max(1, head * .02)))
    w, h, near, far = *diff.size, .62, 1.5
    px, at = diff.load(), lambda i, k: (cx + math.cos(i / turns * math.tau) * head * (near + (far - near) * k / (steps - 1)),
                                       cy + math.sin(i / turns * math.tau) * head * (near + (far - near) * k / (steps - 1)))
    inside = lambda q: 1 <= q[0] < w - 1 and 1 <= q[1] < h - 1                          # noqa: E731
    # squared: one strong edge crossed is worse than a long way round; a little for distance, so a plain wall does not draw it far out
    cost = [[(px[int(q[0]), int(q[1])] ** 2 if inside(q) else 0) + 2 + k * .5 for k in range(steps) for q in [at(i, k)]] for i in range(turns)]
    best: tuple[float, list[int]] = (math.inf, [])
    for start in range(0, steps, 4):                     # it must end where it began
        row, back = [cost[0][k] if k == start else math.inf for k in range(steps)], []
        for i in range(1, turns + 1):
            frm = [min(range(max(0, k - 1), min(steps, k + 2)), key=lambda j, r=row: r[j]) for k in range(steps)]
            back.append(frm)
            row = [row[frm[k]] + cost[i % turns][k] for k in range(steps)]
        if row[start] < best[0]:
            k, way = start, [start]
            for frm in reversed(back):
                k = frm[k]
                way.append(k)
            best = (row[start], way[::-1][:turns])
    return [at(i, k) for i, k in enumerate(best[1])]


def colour(code: str) -> str:
    """'dark red' for #7a2222: the drawing model sees distances, not colours, so the set says its own."""
    import colorsys
    r, g, b = (int(code[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    if s < .14 or light > .93 or light < .07:
        return "black" if light < .12 else "dark grey" if light < .35 else "grey" if light < .7 else "off-white" if light < .95 else "white"
    name = next(n for top, n in HUES if h * 360 < top)
    if name in ("orange", "yellow") and light < .42:
        return "dark brown" if light < .25 else "brown"
    if name in ("orange", "yellow") and light > .78:
        return "cream"
    return f"{'dark ' if light < .34 else 'pale ' if light > .74 else ''}{name}"


SPEAK, SURE = 4, 6.5                                    # takes of a spoken line at most; real footage scores 6 to 9
WARM = 16                                               # frames filmed before a shot with references begins; a multiple of 8, as the video model counts
ROOF = "Indoors: the plain ceiling of the room closes the top of the picture."                  # not named, it became the dawn sky (3 of 3, 12-23)
BELOW = r"\b(trousers|pants|jeans|skirt|shorts|shoes?|boots?|sneakers|sandals|socks?|barefoot|bare feet|apron|belt|leggings|tights|heels)\b"
SMALL = .12                                             # a head under this share of the picture's height is cast in an enlarged cut-out


def copied(scene: bytes, made: bytes) -> bool:
    """Whether the actor step gave back the photograph on the chart instead of the scene: then what is behind the person is another place. Honest drafts lay
    0 to 30 apart, the one copy 79 (15 pictures, 12-23), and it was chosen for being so like the chart."""
    from PIL import Image, ImageChops, ImageStat
    try:
        a, b = (Image.open(io.BytesIO(x)).convert("RGB").resize((24, 24), Image.BOX) for x in (scene, made))
    except OSError:
        return False
    edge = Image.new("L", (24, 24), 255)
    edge.paste(0, (5, 4, 19, 24))
    return sum(ImageStat.Stat(ImageChops.difference(a, b), edge).mean) / 3 > 50


def facing(side: str) -> str:
    """The side of somebody the camera sees, in words a picture model follows."""
    return ("seen from behind, only the back of the head, the hair and the shoulders" if side == "back" else "facing us" if side == "front" else
            f"in profile, looking to the {side}" if side in ("left", "right") else
            f"in three-quarter view, the head turned to the {side.split()[-1]}, the eyes on something outside the picture on the {side.split()[-1]}")


class Film:
    def __init__(self, folder: str, cfg: dict, ffmpeg: str, say=lambda _t: None, comfy=None):
        self.folder, self.cfg, self.ffmpeg, self.say, self._comfy, self._up = os.path.abspath(folder), cfg, ffmpeg, say, comfy, False
        self._measured: dict[int, dict] = {}             # lips of a take that was just chosen for them
        with open(self.path("brief.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.b, self.tall = d["brief"], d["tall"]
        self.size = TALL if self.tall else WIDE
        self.count, self.real = len(self.b["shots"]), crew.MEDIA[self.b["medium"]]["real"]

    # ── the folder ───────────────────────────────────────────────────────────
    @staticmethod
    def begin(folder: str, brief: dict, tall: bool) -> None:
        from .hardlines import check
        check(" ".join([crew.sheet(brief), *(crew.video(brief, i) for i in range(len(brief["shots"])))]))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "brief.json"), "w", encoding="utf-8") as f:
            json.dump({"brief": brief, "tall": tall}, f, ensure_ascii=False, indent=1)

    def path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def has(self, name: str) -> bool:
        return os.path.isfile(self.path(name))

    def read(self, name: str) -> bytes:
        with open(self.path(name), "rb") as f:
            return f.read()

    def write(self, name: str, data: bytes) -> None:
        with open(self.path(name + ".part"), "wb") as f:
            f.write(data)
        os.replace(self.path(name + ".part"), self.path(name))          # a half-written file never counts as done

    # ── the picture server, started when a step needs it ─────────────────────
    @property
    def c(self):
        from . import media
        if not self._up:
            self._comfy = self._comfy or media.Comfy(self.cfg)
            media.unload_llms()
            self._comfy.start()
            self._up = True
        return self._comfy

    def close(self) -> None:
        from . import media
        if self._up:
            self._comfy.free()
            media._stop_later()
            self._up = False

    def run(self, graph) -> bytes:
        return self.c.fetch(self.c.run(graph)[0])

    # ── the steps ────────────────────────────────────────────────────────────
    def mock(self) -> None:
        if all(self.has(f"mock{i + 1}.{x}") for i in range(self.count) for x in ("png", "mp4")):
            return
        self.say("Building the set in 3D")
        with open(self.path("set.json"), "w", encoding="utf-8") as f:
            json.dump(self.b, f)
        p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("set.json"), self.folder, "--size", "{}x{}".format(*self.size)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=900)
        if p.returncode:
            raise RuntimeError("the 3D mock-up failed: " + p.stderr.strip()[-300:])
        with open(self.path("view.json"), "w", encoding="utf-8") as f:
            f.write(said := p.stdout.strip().splitlines()[-1])
        for n, seen in enumerate(json.loads(said), 1):
            for wrong in seen.get("motion") or []:       # every frame was looked at: what is wrong here is wrong in the finished film
                self.say(f"Shot {n}, movement: {wrong}")
            if seen.get("gone") and "close-up" not in self.b["shots"][n - 1]["size"]:
                self.say(f"Shot {n}: the {seen['gone'][0]} is outside the picture. Move the camera in the 3D plan if it should be seen")

    def replan(self, brief: dict) -> None:
        """The owner moved something in the 3D plan. What was drawn from the old one goes; its first frames stay aside until settle() has compared them."""
        old, self.b = self.b, brief
        for f in os.listdir(self.folder):
            if (m := re.fullmatch(r"mock(\d+)\.png", f)) and not self.has(f"was{m[1]}.png"):
                os.replace(self.path(f), self.path(f"was{m[1]}.png"))
            elif re.fullmatch(r"(mock|depth|outside|guide)\d+(-fine)?\.\w+|(plan|set|film|film-nomusic)\.mp4|view\.json", f):
                os.remove(self.path(f))
        if old["set"] != brief["set"] and self.has("place.png"):
            os.replace(self.path("place.png"), self.path("place.before.png"))
        gone = False
        for i, (a, b) in enumerate(zip(old["shots"], brief["shots"], strict=True)):      # what goes on from a changed shot goes with it
            gone = a != b or old["set"] != brief["set"] or gone and i not in self.cuts()
            if gone and self.has(f"shot{i + 1}.mp4"):
                os.replace(self.path(f"shot{i + 1}.mp4"), self.path(f"shot{i + 1}.before.mp4"))
        self.write("brief.json", json.dumps({"brief": brief, "tall": self.tall}, ensure_ascii=False, indent=1).encode())

    def settle(self) -> None:
        """A still has to be drawn again only when the first frame of its shot is another picture now: a new camera move alone leaves it."""
        from PIL import Image, ImageChops
        for i in range(self.count):
            if not self.has(f"was{i + 1}.png"):
                continue
            with Image.open(self.path(f"was{i + 1}.png")) as a, Image.open(self.path(f"mock{i + 1}.png")) as b:
                same = a.size == b.size and not ImageChops.difference(a.convert("L"), b.convert("L")).point(lambda v: 255 * (v > 8)).getbbox()
            if not same:
                self._place(i, False)
                if self.has(f"still{i + 1}.png"):
                    os.replace(self.path(f"still{i + 1}.png"), self.path(f"still{i + 1}.before.png"))
            os.remove(self.path(f"was{i + 1}.png"))

    def plan(self) -> None:
        """The whole film in blocks, to watch before anything is drawn: through the film camera, and from outside with the camera in the picture."""
        for kind, to in (("mock", "plan.mp4"), ("outside", "set.mp4")):
            if not self.has(to) and self.has(f"{kind}1.mp4"):
                self._row(kind, to)

    def _row(self, kind: str, to: str) -> None:
        clips = [x for i in range(self.count) for x in ("-i", self.path(f"{kind}{i + 1}.mp4"))]
        self._ff(*clips, "-filter_complex", "".join(f"[{i}:v]" for i in range(self.count)) + f"concat=n={self.count}:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-crf", "20",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", self.path(to))

    def cast(self) -> None:
        from . import previz
        seen = {w for s in self.b["shots"] for w in s["who"]}
        m, new, fix = crew.MEDIA[self.b["medium"]], [p for p in self.b["cast"] if p["id"] in seen and not self.has(f"cast-{p['id']}.png")], {}
        for take in range(2):
            for p in new:
                self.say(f"Casting {p['id']}" + (", again" if take else ""))
                self.write(f"cast-{p['id']}.png", previz.character_sheet(self.cfg, self.c, (p["look"] if self.real else f"{p['look']}, {m['format'].lower()}") + fix.get(p["id"], ""),
                                                                         self.real, m["stock"], **({"heads": p["heads"]} if p.get("heads") else {})))
            if new := self._charts(new, fix):
                self.say(f"The sheet of {new[0]['id']} has a mistake: {fix[new[0]['id']].strip()}")
            else:
                break
        for k, p in enumerate(self.b.get("props") or []):
            if not self.has(f"prop-{k + 1}.png"):
                self.say(f"Drawing the {p['thing']}")
                self.write(f"prop-{k + 1}.png", previz.prop_sheet(self.cfg, self.c, p["look"]))

    def _charts(self, new: list[dict], fix: dict[str, str]) -> list[dict]:
        """Whose sheet has to be drawn again. A second one with a mistake too stays: the stills are checked against it anyway."""
        from . import qa
        if not new or fix:
            return []
        self.say("Checking the character sheets")
        self.c.stop()                                    # the judge needs the memory
        self._up = False
        for p in new:
            v = qa.ask([self.read(f"cast-{p['id']}.png")], CHART.format(look=p["look"]))
            if not v["ok"] and not v.get("unread"):
                fix[p["id"]] = ". " + str(v.get("fix") or v["problem"]).strip()
        qa.unload()
        for w in fix:
            self.write(f"cast-{w}.before.png", self.read(f"cast-{w}.png"))
        return [p for p in new if p["id"] in fix]

    def cuts(self) -> list[int]:
        """The shots that need a still of their own; the others go on from the last frame of the one before."""
        return [i for i, s in enumerate(self.b["shots"]) if i == 0 or s.get("join") != "continue"]

    def _view(self, n: int) -> list[dict]:
        """What the camera of this shot sees of the set, largest first, from the mock-up."""
        try:
            with open(self.path("view.json"), encoding="utf-8") as f:
                return json.load(f)[n]["view"]["things"]
        except (OSError, ValueError, LookupError, TypeError):
            return []

    def _ceiling(self, n: int) -> bool:
        try:
            with open(self.path("view.json"), encoding="utf-8") as f:
                return bool(json.load(f)[n]["view"].get("ceiling"))
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            return False

    def _figure(self, who: str) -> str:
        return FIGURES[[c["id"] for c in self.b["cast"]].index(who) % 4]

    def _prompt(self, n: int) -> str:
        """The still from its mock-up, in words only. It names nothing the camera doesn't see: told about the whole diner, the picture model steps back
        until the whole diner fits (0 of 3 closer shots kept their framing, the wide one did)."""
        from . import previz
        b, s, seen, faces = self.b, self.b["shots"][n], [], {w: crew.person(self.b, w)["look"].strip(" .") for w in self._who(n)}
        for t in self._view(n)[:7]:
            if t["thing"] not in ("floor",):
                seen.append("the far side of the room, dark and out of focus, behind everything" if t["thing"].startswith("far wall") else
                            f"the {t['thing']}" + ("" if t["side"] == "middle" else f" on the {t['side']}"))
        close = {"medium close-up": "head and chest fill", "close-up": "face fills", "extreme close-up": "eyes and nose fill"}.get(s["size"])
        close = "hands fill" if s.get("hands") else close
        where = str(b["place"].get("look") or "").split(",")[0].strip(" .")
        out = [f"Turn the 3D mock-up in image 1 into a real {crew.MEDIA[b['medium']]['format'].lower()}: {s['size']}. Keep its exact camera angle, framing, perspective and "
               "horizon, and the place and size of every shape.",
               previz.cast([{"figure": f"{self._figure(w)} figure", "becomes": look} for w, look in faces.items()]).strip(),
               f"As in image 1, the {close} the picture; the camera does not step back." if close and len(faces) == 1 else "",
               f"The simple shapes around are {', '.join(seen)}: give each its real form and material, where it already is." if seen else "",
               f"Nothing else of the place is in the picture. It is {where}, {str(b['place'].get('when') or '').strip(' .')}.", crew._s(crew.start(b, n)), self._light(n),
               crew._s(crew.grade(b)), "Real skin with pores and uneven tone, creased cloth, small signs of use." if self.real and faces else "", "One single picture, no text."]
        return " ".join(x for x in out if x)

    def place(self) -> None:
        """The scene sheet: the whole set without people. Every closer shot takes its walls, lamps and materials from it."""
        from . import workflows as wf
        if self.has("place.png"):
            return
        self.say("Drawing the place")
        os.makedirs(self.path("empty"), exist_ok=True)
        with open(self.path("empty/set.json"), "w", encoding="utf-8") as f:
            json.dump({**self.b, "shots": [{**self.b["shots"][0], "who": [], "marks": [], "size": "wide shot", "angle": "eye level", "move": "static", "camera": None, "lens": None}]}, f)
        p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("empty/set.json"), self.path("empty"), "--still", "--size", "{}x{}".format(*self.size)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
        if p.returncode:
            raise RuntimeError("the empty set failed: " + p.stderr.strip()[-300:])
        things = ", ".join(dict.fromkeys(self._thing(x["thing"]) for x in self.b["set"] if x["thing"] and not x.get("only")))
        if self._in_one_go():                            # by the model that draws the stills, so it is the same room in the same light
            from . import media
            m, fine = crew.MEDIA[self.b["medium"]], "empty/depth1-fine.png"
            self.write("place.png", self.run(wf.shaped(
                self.c.upload(self.read("empty/depth1.png"), "film-empty.png"), f"{m['format']}, wide shot of an empty place, nobody is there. {crew.scene_look(self.b)} In it: {things}. "
                f"{ROOF if any(self._ceiling(n) for n in range(self.count)) else ''} {crew.light(self.b)} {crew._s(crew.grade(self.b))} No text.", *self.size, have=media.available_models(self.cfg),
                fine=self.c.upload(self.read(fine), "film-empty-fine.png") if self.has(fine) else "")))
            return
        self.write("place.png", self.run(wf.scene(
            self.cfg, self.c.upload(self.read("empty/mock1.png"), "film-empty.png"),
            f"Turn the 3D mock-up in image 1 into a real {crew.MEDIA[self.b['medium']]['format'].lower()} of an empty place without people. Keep its exact camera angle, perspective "
            f"and the place, size and colour of every shape. The shapes are {things}: give each its real form and material. {crew.scene_look(self.b)} Nobody is in the picture. No text.",
            self.size[0] * 7 // 10, self.size[1] * 7 // 10)))

    def _dress(self, n: int, who: list[str], room: bool = False) -> str:
        """The second pass: the people of the character sheets and the walls of the scene sheet, in the finished framing."""
        said = [f"Give the person {self._spot(n, w)} ({crew.person(self.b, w)['look'].strip(' .')}) the face, hair and clothes of the person in image {i + 2}." for i, w in enumerate(who)]
        if room:
            seen = ", ".join(self._thing(t["thing"]) for t in self._view(n)[:5] if t["thing"] != "floor")
            said.append(f"The room is the one in image {len(who) + 2}: behind the people there is only {seen}, with the walls, materials, colours and lamps of image {len(who) + 2}"
                        + ("." if "window" in seen else ", and no window."))
        return " ".join([*said, "Keep everything else in image 1 exactly as it is: the camera angle, the framing, how large everybody is, poses, hands, place and light. No text."])

    def _seen(self, n: int) -> dict[str, dict]:
        """Where everybody is in the picture and which side of them the camera sees: {id: {"x", "sees", "away", "pose"}}."""
        try:
            with open(self.path("view.json"), encoding="utf-8") as f:
                return {p["who"]: p for p in json.load(f)[n]["people"]}
        except (OSError, ValueError, LookupError):
            return {}

    def _who(self, n: int) -> list[str]:
        """Who is in the picture. The brief may name somebody the camera leaves out: the still then had two people where the plan shows one."""
        s, seen = self.b["shots"][n], self._seen(n)
        return [w for w in s["who"] if s.get("hands") or seen.get(w, {}).get("in", True)]

    def _thing(self, name: str) -> str:
        """A block of the set with its colour: "a dark red back wall"."""
        walls = [p for p in self.b["set"] if p["h"] >= 2.2 and min(p["w"], p["d"]) <= .5]
        if name.startswith("far wall"):
            return f"a plain {colour(walls[0]['colour']) + ' ' if walls else 'dark '}wall far behind, out of focus"
        block = next((p for p in self.b["set"] if p["thing"] == name), None)
        if block and block.get("parts") and (known := next((p["look"] for p in self.b.get("props") or [] if p["thing"] == name), "")):
            return known.strip(" .")                     # a real product: said as what it is, "a red rose bear" can be anything
        said = f"{colour(block['colour'])} {name}" if block and "window" not in name else name
        return f"{'an' if said[0] in 'aeiou' else 'a'} {said}"

    def _light(self, n: int) -> str:
        """The light in words, without the lamp when this shot doesn't see it: a lamp that is named is drawn, here into the top of every close-up."""
        seen, said = {t["thing"] for t in self._view(n)}, crew.light(self.b)
        lamps = [p["thing"] for p in self.b["set"] if p["thing"] and p["thing"] not in seen and re.search(crew.LAMP, p["thing"], re.I) and "window" not in p["thing"].lower()]
        kept = [x for x in said.split(", ") if not any(re.search(rf"\b{re.escape(w)}\b", x, re.I) for w in lamps)] if seen else []
        return crew._s(", ".join(kept)) if kept else said

    def _spot(self, n: int, who: str) -> str:
        x = self._seen(n).get(who, {}).get("x")
        return "in the picture" if x is None else "on the left" if x < .42 else "on the right" if x > .58 else "in the middle"

    def _shaped(self, n: int) -> str:
        """The still for the model that draws over the depth of the mock-up. The depth has the camera and the places; the words say what the shapes
        are. It takes the back of a head for a lamp unless it is told whose head it is."""
        b, s, seen = self.b, self.b["shots"][n], self._seen(n)
        m, near = crew.MEDIA[b["medium"]], min((p.get("away") or 9 for p in seen.values()), default=9)
        people, who = [], self._who(n)
        close = s["size"] in ("close-up", "extreme close-up") and len(who) == 1 and not s.get("hands")
        fills = "The head and shoulders fill the whole picture, cropped at the chest." if close else ""
        only = next((p for p in b.get("props") or [] if p["thing"] == s.get("focus")), None) if not who and "wide" not in s["size"] else None
        if only:                                         # told about the place, the model stepped back until the whole fridge was in the picture (12-23)
            fills = f"The picture is filled by one thing, seen from close by: {only['look'].strip(' .')}. The place around it is cropped away, only what lies right under and behind it is seen, out of focus."
        for w in sorted(who, key=lambda w: seen.get(w, {}).get("away") or 0):
            p, look = seen.get(w, {}), crew.plain(crew.person(b, w)["look"]).strip(" .")
            if close and (crew.person(b, w).get("heads") or 8) > 5:   # a puppet's close-up shows its legs too. Told of his trousers and the loaf on the table in a close-up, the model drew him whole and small, and the shape of his head as a disc behind him (12-23)
                look = ", ".join(x for x in look.split(", ") if not re.search(BELOW, x, re.I)) or look
            front = len(who) > 1 and p.get("away") == near and any((o.get("away") or 0) > near * 1.5 for o in seen.values())
            how = facing(p.get("sees") or "front")
            if s.get("hands"):                           # told about a face, the model draws one
                worn = [x.strip() for x in look.split(",") if not re.search(crew.FACE + r"|\b(hair|beard|braids?|bun|ponytail|freckles?|nose|tooth|teeth|scar|mole)\b", x, re.I)]
                people.append(f"only hands and forearms, close, of somebody wearing {', '.join(worn) or 'plain clothes'}")
                continue
            people.append(f"{'large in the foreground' if front else ''} {self._spot(n, w)}, {'sitting, ' if p.get('pose') == 'sit' else ''}{how}: {look}".strip())
        things = [self._thing(t["thing"]) for t in self._view(n)[:6] if t["thing"] != "floor" and not (only and t["thing"] == only["thing"])]      # named twice, it was drawn twice
        count = "" if s.get("hands") else {0: "", 1: "One person. ", 2: "Exactly two people. "}.get(len(people), f"Exactly {len(people)} people. ")
        where = str(b["place"].get("look") or "").split(",")[0].strip(" .")
        face = re.split(r",? then ", crew.nameless(b, s.get("face") or ""))[0]
        roof = ROOF if self._ceiling(n) else ""
        return " ".join(x for x in (f"{m['format']}, {s['size']}, {s['angle']}. {count}" + " ".join(crew._s(p) for p in people), fills, roof, "" if close else crew._s(crew.start(b, n)),
                                    crew._s(f"Expression: {face}") if people and face else "",
                                    f"Around: {', '.join(things)}." if things else "", crew._s(f"{where}, {b['place'].get('when') or ''}") if not only else "", self._light(n), crew._s(crew.grade(b)),
                                    "Real skin with pores and uneven tone, creased cloth, small signs of use." if self.real and people else "") if x)

    def _draw(self, n: int, take: int, fix: str) -> bytes:
        """Two ways to a still. Over the depth of the mock-up (Z-Image and its control model, 8 s): the best with one person or a close shot. Editing the
        mock-up itself (Qwen, 40 s): the best with a whole set in view. Each shot starts with the one that suits it, the next take tries the other."""
        from . import media
        from . import workflows as wf
        who, w, h = self._who(n)[:2], self.size[0] * 7 // 10, self.size[1] * 7 // 10
        up = lambda f: self.c.upload(self.read(f), f"film-{f}")                          # noqa: E731
        whole = len(self._who(n)) != 1 and "wide" in self.b["shots"][n]["size"]
        have = media.available_models(self.cfg)
        light = wf.Z_LITE in have and wf.Z_FULL in have                                  # keeps to the plan in wide shots too
        depth = light and take < 2 or (take + whole) % 2 == 0 and wf.Z_CONTROL in have
        if depth and light:
            # one pass at the film's full size, then only the faces. Dressing, texture and a second look each made it worse: another room, another pose, grime (12-23)
            return self._actors(n, self._framed(n, fix))
        if depth:
            made = self.run(wf.shaped(up(f"depth{n + 1}.png"), self._shaped(n) + fix, w, h, have=have))
        else:
            made = self.run(wf.scene(self.cfg, up(f"mock{n + 1}.png"), self._prompt(n) + fix, w, h, steps=FINE))
        # a face too small to know somebody by comes back as a giant one pasted into the room, so a wide shot keeps the words' people
        faces = [x for x in who if self._seen(n).get(x, {}).get("sees") != "back"] if "wide" not in self.b["shots"][n]["size"] and not self.b["shots"][n].get("hands") else []
        room = len(faces) < 2 and "wide" not in self.b["shots"][n]["size"] and self.has("place.png")      # the editor takes three pictures at most
        if faces or room:                                # sheets beside the mock-up win over it, so they come after it
            made = self.run(wf.scene(self.cfg, self.c.upload(made, "film-framed.png"), self._dress(n, faces, room), w, h,
                                     extra=[up(f"cast-{x}.png") for x in faces] + ([up("place.png")] if room else []), steps=FINE))
        return self._finish(n, self._actors(n, made))

    def _finish(self, n: int, png: bytes) -> bytes:
        """Real texture over the smooth look of an edit, too weak to move anything."""
        from . import media
        from . import workflows as wf
        return self.run(wf.realism(self.c.upload(png, "film-raw.png"), crew.still(self.b, n), 0.12, media.available_models(self.cfg))) if self.real else png

    def stills(self) -> dict[int, str]:
        """A still for every shot that has none; {shot: what the check still found} for the ones to look at."""
        from . import qa
        todo, fixes, notes = [i for i in self.cuts() if not self.has(f"still{i + 1}.png")], {}, {}
        for take in range(TAKES):
            if not todo:
                break
            framed, drafts = {}, {}
            if self._in_one_go():
                for i in todo:
                    self.say(f"Shot {i + 1} of {self.count}: the picture" + (", again" if take else ""))
                    framed[i] = self._framed(i, fixes.get(i, ""))
                    self.write(f"framed{i + 1}-{take + 1}.png", framed[i])
                    if not take and len(self._faces(i)) == 1 and "close" in self.b["shots"][i]["size"]:
                        drafts[i] = [self._framed(i) for _ in range(DRAFTS - 1)]
                for i in todo:                           # all the heads this needs, before the model changes
                    for w in self._faces(i)[:3]:
                        self._chart(i, w)
            for i in todo:
                self.say(f"Shot {i + 1} of {self.count}: " + ("the actors" if framed else "the still") + (", again" if take else ""))
                png = self._cast(i, framed[i]) if framed else self._draw(i, take, fixes.get(i, ""))
                self.write(f"still{i + 1}.png", png)
                self.write(f"take{i + 1}-{take + 1}.png", png)
            for i, more in drafts.items():
                drafts[i] = [self.read(f"still{i + 1}.png"), *(self._cast(i, x) for x in more)]
            self.say("Checking the stills")
            self.c.stop()                                # the judge needs the memory
            self._up = False
            for i, pictures in drafts.items():
                png = pictures[self._likest(i, pictures)]
                self.write(f"still{i + 1}.png", png)
                self.write(f"take{i + 1}-{take + 1}.png", png)
            said = {i: qa.ask(*self._question(i)) for i in todo}
            wares = self._wares([i for i in todo if said[i]["ok"]])
            qa.unload()
            self._again(wares)
            for i, v in said.items():
                self._place(i, v["ok"] and not v.get("unread"))
            notes = {i: v["problem"] or "the check was not happy" for i, v in said.items() if not v["ok"]}
            todo = list(notes)
            fixes = {i: " " + said[i]["fix"] for i in todo if said[i].get("fix")}
            with open(self.path("notes.jsonl"), "a", encoding="utf-8") as f:
                f.writelines(json.dumps({"shot": i + 1, "take": take + 1, **v}, ensure_ascii=False) + "\n" for i, v in said.items())
        for i in todo:                                   # none was right: the best of them, not the last
            best = self._best(i)
            self.write(f"still{i + 1}.png", self.read(f"take{i + 1}-{best}.png"))
        qa.unload()
        self._one_room(notes)
        return notes

    def _one_room(self, notes: dict[int, str]) -> None:
        """One room in every shot of a filmed-looking film. Drawn shot by shot the same words gave a dark table and then a red one. The widest good still is
        thrown onto the 3D set and seen by every other camera; the actors are cut out of their own stills and laid over it, one pass makes a photograph of
        that, and what stands on the table goes back in after it. A shot the check likes less this way keeps the still it had."""
        from . import qa
        shots = [i for i in self.cuts() if i not in notes and self.has(f"still{i + 1}.png")]
        wide = next((i for i in shots if "wide" in self.b["shots"][i]["size"]), None)
        if wide is None or not self.real or not self._in_one_go():
            return
        todo = [i for i in shots if i != wide and not self.has(f"still{i + 1}.own.png")]
        if not todo:
            return
        self.say("One room for every shot")
        p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("set.json"), self.folder, "--room", f"{wide + 1}={self.path(f'still{wide + 1}.png')}", "--size", "{}x{}".format(*self.size)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
        if p.returncode:
            self.say("The rooms stay as they are: " + p.stderr.strip()[-200:])
            return
        loose = {x["shot"] - 1: x["loose"] for x in json.loads(p.stdout.strip().splitlines()[-1])}
        new = {i: self._in_room(i, loose.get(i) or []) for i in todo}
        for i, png in new.items():
            os.replace(self.path(f"still{i + 1}.png"), self.path(f"still{i + 1}.own.png"))
            self.write(f"still{i + 1}.png", png)
        self.c.stop()
        self._up = False
        said = {i: qa.ask(*self._question(i)) for i in todo}
        wares = self._wares([i for i in todo if said[i]["ok"]])
        qa.unload()
        for i in todo:
            if not said[i]["ok"] or i in wares:
                self.say(f"Shot {i + 1} keeps its own room: " + (said[i]["problem"] or "the product was not right"))
                self.write(f"still{i + 1}.png", self.read(f"still{i + 1}.own.png"))

    def _in_room(self, n: int, loose: list[dict]) -> bytes:
        from PIL import Image, ImageChops, ImageFilter

        from . import workflows as wf
        open_ = lambda name, how: Image.open(self.path(name)).convert(how).resize(self.size, Image.LANCZOS)           # noqa: E731
        png = lambda im: (b := io.BytesIO(), im.save(b, "PNG"))[0].getvalue()                                         # noqa: E731
        still, room, (red, green, _) = open_(f"still{n + 1}.png", "RGB"), open_(f"room{n + 1}.png", "RGB"), open_(f"who{n + 1}.png", "RGB").split()
        (w, h), who = self.size, self.b["shots"][n].get("who") or []

        def grown(m, part: float):                       # hair and sleeves stand out over the dummy
            small = m.resize((w // 8, h // 8))
            for _ in range(max(1, round(part * w / 8))):
                small = small.filter(ImageFilter.MaxFilter(3))
            return small.resize((w, h)).filter(ImageFilter.GaussianBlur(4))
        with Image.open(io.BytesIO(self.run(wf.cutout_mask(self.c.upload(png(still), f"film-cut{n + 1}.png"))))) as im:
            cut = im.convert("L").resize(self.size)
        full = lambda m: sum(i * k for i, k in enumerate(m.convert("L").histogram()))                                 # noqa: E731
        # a thing is cut along its own edge; one the cutter took for background keeps its block and a little round it
        mask = things_mask = ImageChops.multiply(cut, grown(green, .04)) if full(ImageChops.multiply(cut, green)) > .5 * full(green) else grown(green, .012)
        if who:
            mask = ImageChops.lighter(things_mask, ImageChops.multiply(cut, grown(red, .15 if "close" in self.b["shots"][n]["size"] else .05)))
        laid = Image.composite(still, room, mask)
        self.write(f"laid{n + 1}.png", png(laid))
        # only what this camera sees: told of the kitchen with its window and two chairs, the model put them into every shot (12-24)
        things = dict.fromkeys(self._thing(x["thing"]) for x in self._view(n) if x["thing"] not in {t["thing"] for t in loose} and not re.search(r"wall|\bleg\b", x["thing"]))
        ask = ROOM.format(who=" and ".join([*(["the people" if len(who) > 1 else "the person"] if who else []), *("the " + t["thing"] for t in loose)]) or "what stands in front",
                          things="".join(", " + t for t in things), look=crew._s(crew.grade({**self.b, "camera": {**self.b["camera"], "palette": ""}})))
        whole = Image.open(io.BytesIO(self.run(wf.flux3([self.c.upload(png(laid), f"film-laid{n + 1}.png")], ask, w, h)))).convert("RGB").resize(self.size, Image.LANCZOS)
        # alone on grey: with its old table round it, a telephone turned the new table orange. What is small and far off stays as this picture has it
        alone = Image.composite(still, Image.new("RGB", self.size, (128, 128, 128)), things_mask)
        for names, (x0, y0, x1, y1) in self._heaps([t for t in loose if t["box"][3] - t["box"][1] >= .08]):
            side = int(min(w, h, max(192, (x1 - x0) * w * 1.6, (y1 - y0) * h * 1.6)))
            x, y = (int(min(max(0, m - side / 2), top - side)) for m, top in (((x0 + x1) / 2 * w, w), ((y0 + y1) / 2 * h, h)))
            box = (x, y, x + side, y + side)
            pair = [self.c.upload(png(im.crop(box).resize((1024, 1024), Image.LANCZOS)), f"film-put{k}.png") for k, im in enumerate((whole, alone))]
            whole = Image.open(io.BytesIO(self._put_back(whole, self.run(wf.flux3(pair, PUT.format(things=" and ".join("the " + t for t in names)), 1024, 1024)), box))).convert("RGB")
        out = png(self._tint(whole, laid))
        for k, p in enumerate(self.b.get("props") or []):
            if self.b.get("product") and self.has(f"ware-{k + 1}.png") and any(t["thing"] == p["thing"] for t in loose):
                out = self._product(n, out, k)
        return out

    @staticmethod
    def _tint(new, laid):
        """The light and detail of `new` in the colours of `laid`: the same table came out orange in one shot, and a cream wall blue in another."""
        import numpy as np
        from PIL import Image, ImageFilter
        small, grey = (max(1, new.width // 8), max(1, new.height // 8)), np.array([.3, .59, .11])

        def hue(im):
            x = np.asarray(im.resize(small, Image.BOX).filter(ImageFilter.GaussianBlur(3)), float) + 4
            return x / (x @ grey)[..., None]
        k = np.clip(hue(laid) / hue(new), .6, 1.7).astype("float32")
        k = np.stack([np.asarray(Image.fromarray(k[..., i]).resize(new.size, Image.BICUBIC)) for i in range(3)], -1)
        x = np.asarray(new, float)
        y = x * k
        y *= ((x @ grey + 1) / (y @ grey + 1))[..., None]
        return Image.fromarray(np.clip(np.rint(y), 0, 255).astype("uint8"))

    @staticmethod
    def _heaps(loose: list[dict]) -> list[tuple[list[str], list[float]]]:
        """Things that overlap in the picture go back in together."""
        heaps: list[tuple[list[str], list[float]]] = []
        for t in loose:
            names, a = [t["thing"]], list(t["box"])
            for other in [x for x in heaps if x[1][0] < a[2] and a[0] < x[1][2] and x[1][1] < a[3] and a[1] < x[1][3]]:
                heaps.remove(other)
                names, b = other[0] + names, other[1]
                a = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
            heaps.append((names, a))
        return heaps

    def _ware(self, n: int):
        """The real product as this shot has it, cut out of the still: (which prop, the cut-out), or None when it is not to be seen or too small to judge."""
        from PIL import Image
        k = 0 if self.b.get("product") and self.b.get("props") else None
        box = None if k is None else next((t["box"] for t in self._view(n) if t["thing"] == self.b["props"][k]["thing"] and t.get("box")), None)
        if not box:
            return None
        with Image.open(io.BytesIO(self.read(f"still{n + 1}.png"))) as im:
            (w, h), (x0, y0, x1, y1) = im.size, box
            if (x1 - x0) * w < 60 or (y1 - y0) * h < 60:
                return None
            mx, my, out = (x1 - x0) * .2, (y1 - y0) * .2, io.BytesIO()
            cut = im.convert("RGB").crop(tuple(round(v) for v in (max(0, x0 - mx) * w, max(0, y0 - my) * h, min(1, x1 + mx) * w, min(1, y1 + my) * h)))
            s = 768 / max(cut.size)
            cut.resize((round(cut.width * s), round(cut.height * s)), Image.LANCZOS).save(out, "PNG")
        return k, out.getvalue()

    def _wares(self, shots: list[int]) -> dict[int, tuple[int, dict]]:
        """The shots in which the product is not the one that is sold: {shot: (prop, what was said)}. The judge is loaded already."""
        from . import qa
        bad = {}
        for n in shots:
            if ware := self._ware(n):
                k, cut = ware
                p = self.b["props"][k]
                v = qa.ask([self.read(f"prop-{k + 1}.png"), cut], WARE.format(thing=p["thing"], look=p["look"].strip(" .")))
                if not v["ok"] and not v.get("unread"):
                    bad[n] = (k, v)
        return bad

    def _again(self, bad: dict[int, tuple[int, dict]]) -> None:
        """Only the product is drawn once more, not the shot, and it stays only when the judge finds nothing any more."""
        from . import qa
        if not bad:
            return
        old = {}
        for n, (k, v) in bad.items():
            self.say(f"Shot {n + 1} of {self.count}: the product, again")
            old[n] = self.read(f"still{n + 1}.png")
            self.write(f"still{n + 1}.png", self._product(n, old[n], k, " " + str(v.get("fix") or v["problem"]).strip()))
        self.c.stop()
        self._up = False
        still = self._wares(list(bad))
        qa.unload()
        with open(self.path("notes.jsonl"), "a", encoding="utf-8") as f:
            for n, (_, v) in bad.items():
                if n in still:
                    self.write(f"still{n + 1}.png", old[n])
                    self.say(f"Shot {n + 1}: the product still differs from its photo: {still[n][1]['problem'] or 'look at it'}")
                f.write(json.dumps({"shot": n + 1, "product": v["problem"], "mended": n not in still}, ensure_ascii=False) + "\n")

    def _faces(self, n: int) -> list[str]:
        """Who can be known by the face in this shot."""
        seen = self._seen(n)
        return [w for w in self.b["shots"][n]["who"] if seen.get(w, {}).get("sees", "back") != "back" and seen[w].get("in", True) and self.has(f"cast-{w}.png")]

    def _sides(self, n: int) -> str:
        """Who is seen from where, as the plan has it: a profile of a figure without a face was taken for its back."""
        seen = [f"{crew.called(self.b, p['who'])} {self._spot(n, p['who'])} is {facing(p['sees'])}" for p in self._seen(n).values() if p.get("in", True) and p.get("sees")]
        return f"In the plan {'; '.join(seen)}. " if seen and not self.b["shots"][n].get("hands") else ""

    def _question(self, n: int) -> tuple[list[bytes], str]:
        who = self._faces(n)[:2]
        return ([self.read(f"mock{n + 1}.png"), self.read(f"still{n + 1}.png"), *(self.read(f"cast-{w}.png") for w in who)],
                RIGHT.format(sides=self._sides(n), same=SAME.format(who=", ".join(f"{crew.called(self.b, w)} {self._spot(n, w)}" for w in who)) if who else ""))

    def _framed(self, n: int, fix: str = "") -> bytes:
        """The picture that keeps to the plan, with people made up from words."""
        from . import media
        from . import workflows as wf
        return self.run(wf.shaped(self.c.upload(self.read(f"depth{n + 1}.png"), f"film-depth{n + 1}.png"), self._shaped(n) + fix, *self.size, have=media.available_models(self.cfg),
                                  fine=self.c.upload(self.read(f"depth{n + 1}-fine.png"), f"film-depth{n + 1}-fine.png") if self.has(f"depth{n + 1}-fine.png") else ""))

    def _in_one_go(self) -> bool:
        """Whether the plan-keeping picture and the actor step are both there: then all shots go through the one, then all through the other, because
        changing the model on the card takes longer than drawing."""
        from . import media
        from . import workflows as wf
        return wf.flux3_ok(self.cfg) and not wf.missing(media.available_models(self.cfg), (wf.Z_LITE, wf.Z_FULL, *wf.FLUX3))

    def _props(self, n: int) -> list[int]:
        """Which of the things the story is about this shot sees."""
        seen = {t["thing"] for t in self._view(n)}
        return [k for k, p in enumerate(self.b.get("props") or []) if p["thing"] in seen and self.has(f"prop-{k + 1}.png")]

    def _chart(self, n: int, who: str) -> str:
        """The chart of somebody with the head turned as in this shot, or the whole figure when it is small in it; drawn when it is first needed."""
        from . import previz
        side, small = self._seen(n)[who]["sees"], (self._seen(n)[who].get("head") or .2) < SMALL
        if small:
            name = f"whole-{who}-{side.replace('three-quarter ', 'half-')}.png"
            if not self.has(name):
                self.c.start()
                self.write(name, previz.whole(self.cfg, self.c, self.read(f"cast-{who}.png"), side))
            return name
        if side == "front":
            return f"cast-{who}.png"
        name = f"side-{who}-{side.replace('three-quarter ', 'half-')}.png"
        if not self.has(name):
            self.c.start()
            self.write(name, previz.turned(self.cfg, self.c, self.read(f"cast-{who}.png"), side))
        return name

    def _cast(self, n: int, png: bytes) -> bytes:
        """Everybody whose face is seen becomes the person of their chart, clothes too, in ONE pass: a second pass over the first made the walls blotchy, and
        the chart of somebody seen from behind put his jacket on her (12-23). Somebody small in a wide shot is done in an enlarged cut-out of their own: over
        the whole picture they came back as a giant, as large as the face on the chart."""
        from PIL import Image
        who, things, seen = self._faces(n)[:3], self._props(n), self._seen(n)
        small = [w for w in who if (seen[w].get("head") or .2) < SMALL]
        large, left = [w for w in who if w not in small], [] if small else things
        if large and small:
            left = things
        if large or left:
            png = self._recast(n, png, large, left, self.size)
        for w in small:
            p, (fw, fh) = seen[w], self.size
            h = min(1.0, p["head"] * (5.5 if p.get("pose") == "sit" else 8.2))
            x, y = min(max(0.0, p["x"] - h / 2), 1 - h), min(max(0.0, p["y"] - p["head"] * 1.3), 1 - h)
            box = tuple(round(v) for v in (x * fw, y * fh, (x + h) * fw, (y + h) * fh))
            with Image.open(io.BytesIO(png)) as im:
                whole = im.convert("RGB").resize(self.size, Image.LANCZOS)
            size = (self.size[0] * 7 // 160 * 16, self.size[1] * 7 // 160 * 16)
            cut = io.BytesIO()
            whole.crop(box).resize(size, Image.LANCZOS).save(cut, "PNG")
            near = [] if left else [k for k in things if x + h * .15 < next((t.get("x", -1) for t in self._view(n) if t["thing"] == self.b["props"][k]["thing"]), -1) < x + h * .85]
            things = [k for k in things if k not in near]
            others = [o for o, q in seen.items() if o != w and x < q.get("x", -1) < x + h]
            png = self._put_back(whole, self._recast(n, cut.getvalue(), [w], near, size, others, (x, h)), box)
        for k in self._props(n):
            png = self._product(n, png, k)
        return png

    def _product(self, n: int, png: bytes, k: int, fix: str = "") -> bytes:
        """A real product once more, large, in a cut-out of its own, from its photo. In the pass with the actors a bear of a hundred small roses got twenty big
        ones and a nose; here it is the one that is sold (3 of 3 shots, 12-23)."""
        from PIL import Image

        from . import workflows as wf
        p = self.b["props"][k]
        at = next((t["box"] for t in self._view(n) if t["thing"] == p["thing"] and t.get("box")), None)
        if not at:
            return png
        with Image.open(io.BytesIO(png)) as im:
            whole = im.convert("RGB").resize(self.size, Image.LANCZOS)
        (w, h), (x0, y0, x1, y1) = self.size, at
        side = int(min(w, h, max(96, (x1 - x0) * w * 1.7, (y1 - y0) * h * 1.7)))
        x, y = (int(min(max(0, m - side / 2), top - side)) for m, top in (((x0 + x1) / 2 * w, w), ((y0 + y1) / 2 * h, h)))
        box, cut = (x, y, x + side, y + side), io.BytesIO()
        whole.crop(box).resize((1024, 1024), Image.LANCZOS).save(cut, "PNG")
        names = [self.c.upload(cut.getvalue(), "film-product.png"), self.c.upload(self.read(f"ware-{k + 1}.png" if self.has(f"ware-{k + 1}.png") else f"prop-{k + 1}.png"), f"film-prop-{k + 1}.png")]
        return self._put_back(whole, self.run(wf.flux3(names, PRODUCT.format(thing=p["thing"], look=p["look"].strip(" .")) + fix, 1024, 1024)), box)

    def _recast(self, n: int, png: bytes, who: list[str], things: list[int], size: tuple[int, int], others: list[str] | None = None,
                part: tuple[float, float] = (0.0, 1.0)) -> bytes:
        """One pass of the actor step over a picture, or over a cut-out of it. `others`: who else is in it; not said, everybody in the shot. `part`: where the
        cut-out begins and how wide it is, as shares of the picture."""
        from . import workflows as wf
        cut, seen = others is not None, self._seen(n)
        others = [w for w in self._who(n) if w not in who] if others is None else others
        each = [f"{crew._s(crew.called(self.b, w) + ('' if cut else ' ' + self._spot(n, w)))[:-1]}, {facing(seen[w]['sees'])}, becomes the person from image {i}: the same face, bone "
                f"structure, skin, hair colour and hairstyle, wearing exactly what that person wears, nothing over it and nothing on the head ({crew.plain(crew.person(self.b, w)['look']).strip(' .')})."
                for i, w in enumerate(who, 2)]
        if others:
            each.append("Everybody else is not touched.")
        for i, k in enumerate(things, 2 + len(who)):
            p = self.b["props"][k]
            t = next(t for t in self._view(n) if t["thing"] == p["thing"])
            x = (t.get("x", {"left": .2, "right": .8}.get(t["side"], .5)) - part[0]) / part[1]
            each.append(f"The {p['thing']}, which is {'on the left' if x < .38 else 'on the right' if x > .62 else 'in the middle'} of image 1, becomes exactly the object from image {i}: the same shape, parts, material and colours ({p['look'].strip(' .')}), at the place, size and angle "
                        "it has in image 1. There is only one of it in the picture; every other thing stays what it is.")
        pictures = [*(self._chart(n, w) for w in who), *(f"prop-{k + 1}.png" for k in things)]
        up = [self.c.upload(png, "film-framed.png"), *(self.c.upload(self.read(x), f"film-{x}") for x in pictures)]
        for _ in range(3):
            made = self.run(wf.flux3(up, CAST.format(each=" ".join(each)), *size))
            if not copied(png, made):
                break
        return made

    @staticmethod
    def _put_back(whole, made: bytes, box: tuple[int, int, int, int]) -> bytes:
        """A cut-out set into its picture again: in the light its edge has there, with a soft seam."""
        from PIL import Image, ImageDraw, ImageFilter, ImageStat
        w, h = box[2] - box[0], box[3] - box[1]
        with Image.open(io.BytesIO(made)) as im:
            new = im.convert("RGB").resize((w, h), Image.LANCZOS)
        old, edge = whole.crop(box), Image.new("L", (w, h), 255)
        ImageDraw.Draw(edge).rectangle([w * .08, h * .08, w * .92, h * .92], fill=0)
        gain = [min(1.2, max(.83, (a + 4) / (b + 4))) for a, b in zip(ImageStat.Stat(old, edge).mean, ImageStat.Stat(new, edge).mean, strict=True)]
        new = Image.merge("RGB", [c.point([min(255, round(v * g)) for v in range(256)]) for c, g in zip(new.split(), gain, strict=True)])
        soft = max(2, min(w, h) // 30)                   # no seam where the cut-out ends with the picture
        inner = [soft * 2 if box[0] > 0 else -w, soft * 2 if box[1] > 0 else -h, w - soft * 2 if box[2] < whole.width else 2 * w, h - soft * 2 if box[3] < whole.height else 2 * h]
        mask = Image.new("L", (3 * w, 3 * h), 0)
        ImageDraw.Draw(mask).rectangle([w + inner[0], h + inner[1], w + inner[2], h + inner[3]], fill=255)
        whole = whole.copy()
        whole.paste(new, box[:2], mask.filter(ImageFilter.GaussianBlur(soft)).crop((w, h, 2 * w, 2 * h)))
        out = io.BytesIO()
        whole.save(out, "PNG")
        return out.getvalue()

    def _actors(self, n: int, png: bytes) -> bytes:
        """Every face drawn again, large, from the close-up on its chart. Over the whole picture the chart only tints what the words made up, so each shot
        had another redhead; cut out and enlarged, the head is the picture, and the editor makes it that actor's (5 of 5, in wide shots too)."""
        from PIL import Image, ImageDraw, ImageFilter, ImageStat

        from . import workflows as wf
        if not self._faces(n):
            return png
        im = Image.open(io.BytesIO(png)).convert("RGB")
        w, h = im.size

        def raw(x) -> bytes:
            out = io.BytesIO()
            x.save(out, "PNG")
            return out.getvalue()
        for who in self._faces(n):
            p, chart = self._seen(n)[who], Image.open(io.BytesIO(self.read(f"cast-{who}.png"))).convert("RGB")
            face = chart.crop((0, 0, round(chart.width * .44), chart.height)).resize((896, 1144), Image.LANCZOS)
            head = (p.get("head") or .2) * h
            side = int(min(h, w, max(96, head * CUT)))      # any closer and the editor stages the person anew: a larger head, other shoulders
            x, y = (int(min(max(0, v), top)) for v, top in ((p["x"] * w - side / 2, w - side), (p["y"] * h - side * .46, h - side)))
            crop = im.crop((x, y, x + side, y + side)).resize((1024, 1024), Image.LANCZOS)
            made = self.run(wf.scene(self.cfg, self.c.upload(raw(crop), "film-head.png"), ACTOR, 1024, 1024, extra=[self.c.upload(raw(face), "film-face.png")]))      # the quick editor: the full one turns the head
            new = Image.open(io.BytesIO(made)).convert("RGB").resize((side, side), Image.LANCZOS)
            # only the head goes back, in the light that was there: the edit may shift the colours a little
            old, cx, cy = im.crop((x, y, x + side, y + side)), p["x"] * w - x, p["y"] * h - y
            ring = Image.new("L", (side, side), 0)
            ImageDraw.Draw(ring).ellipse([cx - head * 1.5, cy - head * 1.5, cx + head * 1.5, cy + head * 1.5], fill=255)
            ImageDraw.Draw(ring).ellipse([cx - head * .95, cy - head, cx + head * .95, cy + head * .95], fill=0)
            a, b = ImageStat.Stat(old, ring).mean, ImageStat.Stat(new, ring).mean
            gain = [min(1.25, max(.8, (m + 4) / (k + 4))) for m, k in zip(a, b, strict=True)]
            new = Image.merge("RGB", [c.point([min(255, int(v * g)) for v in range(256)]) for c, g in zip(new.split(), gain, strict=True)])
            new = self._same_light(old, new, cx, cy, head)
            mask = Image.new("L", (side, side), 0)
            ImageDraw.Draw(mask).polygon(seam(old, new, cx, cy, head), fill=255)
            im.paste(new, (x, y), mask.filter(ImageFilter.GaussianBlur(max(1.0, head * .012))))
        return raw(im)

    @staticmethod
    def _same_light(old, new, cx: float, cy: float, head: float):
        """The edit without its own idea of the light: around the head it takes on the old picture's colours, or a dark patch stands on the wall."""
        import numpy as np
        from PIL import Image, ImageDraw
        around, r = Image.new("L", old.size, 255), max(2, int(head * .3))
        ImageDraw.Draw(around).ellipse([cx - head * .75, cy - head * .95, cx + head * .75, cy + head * .85], fill=0)
        w = np.asarray(around, np.float32)[..., None] / 255
        a, b = np.asarray(old, np.float32), np.asarray(new, np.float32)

        def blur(v):                                     # three box blurs, about a Gaussian; Pillow blurs no fractions
            for axis in (0, 1) * 3:
                pad = [(r + 1, r) if k == axis else (0, 0) for k in range(3)]
                c = np.cumsum(np.pad(v, pad, mode="edge"), axis, dtype=np.float64)
                n = v.shape[axis]
                v = (np.take(c, range(2 * r + 1, 2 * r + 1 + n), axis) - np.take(c, range(n), axis)) / (2 * r + 1)
            return v
        return Image.fromarray(np.clip(b + blur((a - b) * w) / np.maximum(blur(w), .05), 0, 255).astype(np.uint8))

    def _likest(self, n: int, pictures: list[bytes]) -> int:
        """Which draft is most clearly the actor of the chart. A woman of 62 came back ten years younger in two of three close-ups (12-23)."""
        from . import qa
        from .media import see
        try:
            said = see(qa.VLM, LIKE.format(n=len(pictures)), [self.read(f"cast-{self._faces(n)[0]}.png"), *pictures], side=1024)
            return max(0, min(len(pictures), int(re.findall(r'"best":\s*"?(\d+)', said)[-1])) - 1)
        except Exception:                                # noqa: BLE001 - no answer: the first draft is as good as any
            return 0

    def _best(self, n: int) -> int:
        """The number of the take a director would keep."""
        from . import qa
        from .media import see
        takes = [k for k in range(1, TAKES + 1) if self.has(f"take{n + 1}-{k}.png")]
        if len(takes) < 2:
            return takes[0]
        try:
            said = see(qa.VLM, BEST.format(n=len(takes)), [self.read(f"mock{n + 1}.png"), *(self.read(f"take{n + 1}-{k}.png") for k in takes)], side=1024)
            return takes[max(0, min(len(takes) - 1, int(re.findall(r'"best":\s*"?(\d+)', said)[-1]) - 1))]
        except Exception:                                # noqa: BLE001 - no answer: the first take had the plainest instructions
            return takes[0]

    def touch(self, n: int, note: str) -> None:
        """One still changed in the owner's words, everything else kept. The one before stays as still<n>.before.png."""
        from . import workflows as wf
        from .hardlines import check
        check(note)
        self.say(f"Shot {n + 1}: {note[:60]}")
        old, (w, h) = self.read(f"still{n + 1}.png"), self.size
        made = self.run(wf.scene(self.cfg, self.c.upload(old, "film-touch.png"), f"{crew._s(note)} Keep everything else in image 1 exactly as it is: the same "
                                 "people, faces, clothes, place, light, camera angle and framing.", w * 7 // 10, h * 7 // 10, steps=FINE))
        self.write(f"still{n + 1}.before.png", old)
        self.write(f"still{n + 1}.png", made)
        for f in (f"shot{n + 1}.mp4", "film.mp4", "film-nomusic.mp4"):       # filmed from the old still
            if self.has(f):
                os.remove(self.path(f))

    def _first(self, n: int) -> bytes:
        if n in self.cuts():
            return self.read(f"still{n + 1}.png")
        return self._ff("-sseof", "-0.2", "-i", self.path(f"shot{n}.mp4"), "-update", "1", "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")

    def _guide(self, n: int, first: bytes) -> dict:
        """The moving set for the video model to paint over, wearing the finished still: the picture is thrown onto the blocks from the first camera, and then
        the plan's camera moves through it. The film gets the plan's camera, places and timing with its own colours and faces, and the video model mends what
        the still could not see. (Over the plain blocks it takes on their colours at 0.95 and loses their camera at 0.975.) Only for a still that sits on its
        mock-up."""
        if n not in self.cuts() or n not in self.placed() or self.b["shots"][n].get("line"):
            return {}                                    # over a moving guide nobody speaks: one line became silence, the other new words; without it both were said right (12-23)
        from . import media
        from . import workflows as wf
        cut = []
        if self.b["shots"][n].get("who") and wf.CUTTER in media.available_models(self.cfg):
            self.write(f"cut{n + 1}.png", self.run(wf.cutout_mask(self.c.upload(first, "film-frame.png"))))
            cut = ["--cut", f"{n + 1}={self.path(f'cut{n + 1}.png')}"]
        p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("set.json"), self.folder, "--size", "{}x{}".format(*self.size), "--clothe",
                            f"{n + 1}={self.path(f'first{n + 1}.png')}", *cut], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=600)
        if p.returncode or not self.has(f"guide{n + 1}.mp4"):
            return {}                                    # the film is still made, with the camera only told
        return {"follow": self.c.upload(self.read(f"guide{n + 1}.mp4"), "film-guide.mp4"), "hold": 1.0, "freedom": 0.95}

    def placed(self) -> list[int]:
        """The shots whose still the check found in place."""
        try:
            with open(self.path("placed.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _place(self, n: int, ok: bool) -> None:
        keep = sorted({*self.placed(), n} if ok else {*self.placed()} - {n})
        with open(self.path("placed.json"), "w", encoding="utf-8") as f:
            json.dump(keep, f)

    def _ff(self, *args: str) -> bytes:
        p = subprocess.run([self.ffmpeg, "-v", "error", "-y", *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=1800, cwd=self.folder)
        if p.returncode:
            raise RuntimeError(f"ffmpeg failed: {p.stderr.decode(errors='replace').strip()[-300:]}")
        return p.stdout

    def _lips(self, n: int) -> dict | None:
        """How well the lips fit the words the video model spoke itself (SyncNet), and whether these are the words of the script ("words", 0 to 1, and what was
        "said"); None where nobody speaks or neither can be measured."""
        from . import hear, lipsync
        s, out = self.b["shots"][n], {}
        if not s.get("line"):
            return None
        try:
            self._ff("-i", self.path(f"shot{n + 1}.mp4"), "-vn", "-ac", "1", "-ar", "16000", self.path(f"voice{n + 1}.wav"))
        except RuntimeError:
            return None
        with contextlib.suppress(RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            if hear.available(self.cfg):
                out["said"] = hear.heard(self.cfg, self.path(f"voice{n + 1}.wav"))
                out["words"] = round(hear.match(str(s["line"]), out["said"]), 2)
        with contextlib.suppress(RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            if lipsync.available(self.cfg) and any(p["sees"] != "back" and p.get("in", True) for p in self._seen(n).values()):
                out |= lipsync.score(self.cfg, self.ffmpeg, self.path(f"shot{n + 1}.mp4"), self.path(f"voice{n + 1}.wav"))
        return out or None

    @staticmethod
    def _spoken(v: dict) -> tuple:
        """What makes one spoken take better than another: the right words, lips in sync, how sure that is."""
        from . import hear, lipsync
        return v.get("words", 1) >= hear.ENOUGH, "conf" not in v or lipsync.good(v), v.get("words", 1) >= .5, v.get("conf", 0)

    def _take(self, n: int, first: bytes, guide: dict, fix: str = "", seed: int | None = None) -> dict:
        """One take: from its first frame, along the plan, with the faces of the cast and the empty place in view where the model for that is installed."""
        from . import media
        from . import workflows as wf
        have, line = media.available_models(self.cfg), self.b["shots"][n].get("line")
        who, seconds = [w for w in self.b["shots"][n]["who"] if self.has(f"cast-{w}.png")][:4], self.b["shots"][n]["seconds"]
        if line:                                         # somebody speaks: from the still alone, held fully. With references the shot jumps to them, over a guide nobody talks (12-23)
            guide = {**guide, "hold": 1.0}
        known = self._known(n, guide)
        words = crew.motion(self.b, n) + fix
        if known:
            seconds += WARM / 24
            if "follow" in guide:                        # the guide waits as long in its first picture
                self._ff("-i", self.path(f"guide{n + 1}.mp4"), "-vf", f"tpad=start_mode=clone:start={WARM}", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", self.path("waiting.mp4"))
                guide = {**guide, "follow": self.c.upload(self.read("waiting.mp4"), "film-guide.mp4")}
            things = self._props(n)[:4 - len(who)]
            words = " ".join([*(f"Image {i}: {crew._s(x)}" for i, x in enumerate([*(crew.person(self.b, w)["look"] for w in who), *(self.b["props"][k]["look"] for k in things)], 1)),
                              *([f"Image {len(who) + len(things) + 1}: Scene, the empty place, {crew._s(self.b['place'].get('look'))}"] if self.has("place.png") else []), words])
        g = wf.ltx(self.cfg, self.c.upload(first, "film-frame.png"), words, seconds, *self.size, **guide, **({} if seed is None else {"seed": seed}))
        if not known:
            return g if line else wf.ltx_fine(g, have)
        return wf.ltx_cast(g, [*(self.c.upload(self._face(w), f"film-face-{w}.png") for w in who), *(self.c.upload(self.read(f"prop-{k + 1}.png"), f"film-prop-{k + 1}.png") for k in things)],
                           self.c.upload(self.read("place.png"), "film-place.png") if self.has("place.png") else "")

    def _known(self, n: int, guide: dict) -> bool:
        """Whether a shot is filmed with its cast, its things and its place in view. Only over a guide that holds it: without one a seated man melted in the
        first frame and stood up as the figure on his sheet (12-24). Such a shot is filmed from its still alone."""
        from . import media
        from . import workflows as wf
        s = self.b["shots"][n]
        return bool(wf.LTX_CAST in media.available_models(self.cfg) and media.has_nodes(self.cfg, "ComfyUI-LTX2.5-MSR") and not s.get("line") and not s.get("hands") and "last" not in guide and "follow" in guide
                    and (any(self.has(f"cast-{w}.png") for w in s["who"]) or self._props(n)))

    def _film(self, n: int, first: bytes, guide: dict, fix: str = "") -> None:
        """One take, written as the shot. With references in view the colours swell in the first half second, a red flash on a face (12-23): that much more
        is filmed, and cut off."""
        name, made = f"shot{n + 1}.mp4", self.run(self._take(n, first, guide, fix))
        if not self._known(n, guide):
            self.write(name, made)
            return
        self.write("warm.mp4", made)
        self._ff("-i", self.path("warm.mp4"), "-vf", f"trim=start_frame={WARM},setpts=PTS-STARTPTS", "-af", f"atrim=start={WARM / 24:.4f},asetpts=PTS-STARTPTS", "-c:v", "libx264", "-crf", "12",
                 "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", self.path(name))

    def _say_it(self, n: int, first: bytes, guide: dict, fix: str = "") -> None:
        """A spoken line up to SPEAK times; the take with the right words and the surest lips stays. How well it speaks is luck of the draw, and a line is short."""
        best = None
        for _ in range(SPEAK):
            self._film(n, first, guide, fix)
            v = self._lips(n)
            if not v:                                    # nothing here that can measure it: one take
                return
            if best is None or self._spoken(v) > self._spoken(best[0]):
                best = (v, self.read(f"shot{n + 1}.mp4"))
            if self._spoken(v)[0] and v.get("conf", 0) >= SURE:
                break
        self.write(f"shot{n + 1}.mp4", best[1])
        self._measured[n] = best[0]

    def _face(self, who: str) -> bytes:
        """The close-up on somebody's chart."""
        from PIL import Image
        out = io.BytesIO()
        with Image.open(io.BytesIO(self.read(f"cast-{who}.png"))) as im:
            im.convert("RGB").crop((0, 0, round(im.width * .44), im.height)).save(out, "PNG")
        return out.getvalue()

    def _moments(self, n: int, take: str = "") -> bytes:
        """Twelve moments of a take on one sheet. A clip is a frame or two shorter than asked, and the empty last tile was taken for a picture gone black."""
        step = self.b["shots"][n]["seconds"] / 12
        return self._ff("-i", self.path(f"shot{n + 1}{take}.mp4"), "-vf", f"tpad=stop_mode=clone:stop_duration=1,fps={1 / step:.4f},scale={'270:-2' if self.tall else '480:-2'},tile={'6x2' if self.tall else '4x3'}",
                        "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")

    def _first_was_better(self, n: int) -> bool:
        """Whether the refused take was still the better one: a second take is another roll of the dice, not a repair."""
        from . import qa
        from .media import see
        s = self.b["shots"][n]
        try:
            said = see(qa.VLM, TWO.format(want=s["action"], face=f" The face: {s['face']}." if s.get("face") else "", first=self.notes.get(n, "")),
                       [self.read(f"first{n + 1}.png"), self._moments(n, ".refused"), self._moments(n)], side=1280)
            return re.findall(r'"better":\s*"?([AB])', said)[-1] == "A"
        except Exception:                                # noqa: BLE001 - no answer: the first take was refused for a reason
            return False

    def shoot(self) -> str:
        """Film what is missing, watch it, film the bad takes once more, cut."""
        from . import qa
        self.notes, fixes, lips = {}, {}, {}
        self.narrate()
        for take in range(TAKES):
            new = []
            for i in range(self.count):
                if self.has(f"shot{i + 1}.mp4"):
                    continue
                self.say(f"Shot {i + 1} of {self.count}: filming" + (", again" if take else ""))
                first = self._first(i)
                self.write(f"first{i + 1}.png", first)
                guide = self._guide(i, first)
                (self._say_it if self.b["shots"][i].get("line") and not take else self._film)(i, first, guide, fixes.get(i, ""))
                new.append(i)
            if not new:
                break
            said = {i: v for i in new if (v := self._measured.pop(i, None) or self._lips(i))}
            if take:                                     # filming again costs minutes: once. Of two spoken takes the one with the better lips stays
                self.say("Choosing between the takes")
                self.c.stop()
                self._up = False
                for i in new:
                    if not self.has(f"shot{i + 1}.refused.mp4"):
                        continue
                    first = i in said and self._spoken(lips[i]) >= self._spoken(said[i]) if i in lips else self._first_was_better(i)
                    if first:
                        for a, b in (("", ".second"), (".refused", "")):
                            os.replace(self.path(f"shot{i + 1}{a}.mp4"), self.path(f"shot{i + 1}{b}.mp4"))
                qa.unload()
                break
            lips = said
            self.say("Watching the takes")
            self.c.stop()                                # the judge needs the memory
            self._up = False
            bad = {}
            for i in new:
                step = self.b["shots"][i]["seconds"] / 12
                v = qa.ask([self.read(f"first{i + 1}.png"), self._moments(i)], DAILIES.format(n=12, step=step, want=self.b["shots"][i]["action"]))
                if v["ok"] and i in lips and not self._spoken(lips[i])[0]:
                    v = {"ok": False, "problem": f"says {lips[i]['said'] or 'nothing'!r} instead of the line"}
                elif v["ok"] and i in lips and not self._spoken(lips[i])[1]:
                    v = {"ok": False, "problem": "the lips do not fit the words"}
                if not v["ok"]:
                    bad[i] = v
            qa.unload()
            if not bad:
                break
            for i, v in bad.items():
                self.notes[i], fixes[i] = v["problem"], (" " + v["fix"] if v.get("fix") else "")
                for k in range(i, self.count):           # what goes on from a bad take goes with it
                    if k > i and k in self.cuts():
                        break
                    if self.has(f"shot{k + 1}.mp4"):
                        os.replace(self.path(f"shot{k + 1}.mp4"), self.path(f"shot{k + 1}.refused.mp4"))
        self.score()
        self.say("Mixing the sound and cutting")
        self.cut()
        with contextlib.suppress(RuntimeError, ImportError, ValueError, OSError):
            for i in self.out_of_place():
                self.notes[i] = "the voice does not lie on its picture in the finished film"
        return self.path("film.mp4")

    def score(self) -> None:
        """Music for the whole length, when the brief asks for some and no known song is going to be added later."""
        from . import beat
        from . import workflows as wf
        tags = str(self.b.get("music") or "").strip()
        if tags and (self.b.get("score") or {}).get("mode", "own") == "own" and not self.has("music.mp3"):
            self.say("Playing the music")
            with contextlib.suppress(RuntimeError):      # no music model here: the film has its room sound
                self.write("music.mp3", self.run(wf.music(self.cfg, tags + ", instrumental, no vocals", int(sum(x["seconds"] for x in self.b["shots"])) + 6, beat.said(tags))))

    def narrate(self) -> None:
        """The narrator's lines in one recording, so it is one voice in one mood; voice.json says where each line lies in it."""
        from . import ads
        lines = {i: s["say"] for i, s in enumerate(self.b["shots"]) if s.get("say")}
        with contextlib.suppress(OSError, ValueError):
            if self.has("voice.wav") and json.loads(self.read("voice.json"))["lines"] == list(lines.values()):
                return
        if not lines:
            return
        self.say("Recording the narrator")
        if self._up:
            self.c.stop()                                # the voice needs the memory
            self._up = False
        spans = ads.speak(ads.setup(self.cfg), list(lines.values()), self.path("voice.wav"), str(self.b.get("narrator") or "Miles"))
        self.write("voice.json", json.dumps({"lines": list(lines.values()), "shots": list(lines), "spans": spans}).encode())

    def _told(self, starts: list[float]) -> list[tuple[float, float, float, str]]:
        """Where every line of the narrator goes in the film: (second in the film, its start and end in the recording, the words). A line that is longer than its shot
        runs on over the cut, and the next one waits for it."""
        try:
            v = json.loads(self.read("voice.json"))
        except (OSError, ValueError):
            return []
        out, free = [], 0.0
        for i, (a, b), words in zip(v["shots"], v["spans"], v["lines"], strict=True):
            at = max(starts[i] + (.3 if i == 0 else .15), free)
            out.append((at, a, b, words))
            free = at + b - a + .25
        return out

    def _captions(self, told: list[tuple[float, float, float, str]]) -> bool:
        """What the narrator says, a few words at a time under the picture: most people meet a film without its sound."""
        w, h = self.size
        rows, when = [], lambda t: f"{int(t // 3600)}:{int(t // 60 % 60):02}:{t % 60:05.2f}"
        for n, (at, a, b, words) in enumerate(told):
            after = min((x[0] for x in told[n + 1:]), default=1e9)       # two captions at once stand on two lines, and the new one jumps
            parts = [[]]
            for word in words.split():
                parts[-1].append(word)
                if len(parts[-1]) >= 5 or word[-1] in ",.;:!?" and len(parts[-1]) > 1:
                    parts.append([])
            parts = [" ".join(p) for p in parts if p]
            letters, t = sum(len(p) + 3 for p in parts), at
            for k, p in enumerate(parts):
                end = t + (b - a) * (len(p) + 3) / letters
                rows.append(f"Dialogue: 0,{when(t)},{when(max(t + .1, min(after, end + .35)) if k + 1 == len(parts) else end)},s,{{\\fad(70,70)\\blur3}}{re.sub(r'[{}]', '', p)}")
                t = end
        if not rows:
            return False
        head = ("[Script Info]\nPlayResX: {w}\nPlayResY: {h}\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,"
                "MarginL,MarginR,MarginV\nStyle: s,Georgia,{size},&H00FFFFFF,&H30000000,&H00000000,0,1,{edge},0,2,90,90,{up}\n[Events]\nFormat: Layer,Start,End,Style,Text\n")
        self.write("words.ass", (head.format(w=w, h=h, size=round(min(w, h) * .068), edge=round(min(w, h) * .005, 1), up=round(h * (.22 if self.tall else .08))) + "\n".join(rows) + "\n").encode())
        return True

    # ── the edit ─────────────────────────────────────────────────────────────
    def _sound(self, name: str, want: str) -> tuple[str, float, float] | None:
        """(file, its loudness, the second of its loudest moment) from the sound maker, or None when it has nothing like it."""
        from . import sfx
        exe = sfx.program(self.cfg)
        if not exe:
            return None
        try:
            if not self.has(name + ".json"):
                data, said = sfx.make(exe, self.ffmpeg, want)
                self.write(name, data)
                with open(self.path(name + ".json"), "w", encoding="utf-8") as f:
                    json.dump(said, f)
            with open(self.path(name + ".json"), encoding="utf-8") as f:
                said = json.load(f)
        except (ValueError, subprocess.TimeoutExpired):
            return None
        loud, peak = re.search(r"(-\d+(?:\.\d+)?) LUFS", said), None if "loop" in said else re.search(r"peak at ([\d.]+) s", said)       # a crackle has no moment it is about
        return None if "guess" in said else (self.path(name), float(loud[1]) if loud else -18.0, float(peak[1]) if peak else 0.0)

    def cut(self) -> None:
        """The film, and when it has music also the film without it: a known song may only be added inside the app it is posted in, from that
        app's own library. Finished like a film (harness/finish.py); if that fails, the cut as it came from the video model is still a film."""
        from . import finish
        music, look = self.has("music.mp3"), None
        if self.b.get("finish", True):
            clips = [self.path(f"shot{i + 1}.mp4") for i in range(self.count)]
            try:
                look = finish.prepare(self.ffmpeg, self.folder, self.b, clips, self.beats([length(self.ffmpeg, c) for c in clips])[0], self.size)
            except Exception as e:                       # noqa: BLE001 - whatever it is, the film matters more than its grade
                print(f"film: not graded: {e}", file=sys.stderr)
        try:
            self._cut("film.mp4", music, look)
        except RuntimeError as e:
            if not look:
                raise
            print(f"film: not graded: {e}", file=sys.stderr)
            self._cut("film.mp4", music)
        if music:
            self._cut("film-nomusic.mp4", False, same="film.mp4")
        with contextlib.suppress(OSError):
            os.remove(self.path("grain.raw"))
        for name in ("film.mp4", "film-nomusic.mp4") if music else ("film.mp4",):
            try:
                finish.master(self.ffmpeg, self.path(name), music and name == "film.mp4" or any(s.get("line") or s.get("say") for s in self.b["shots"]))
            except Exception as e:                       # noqa: BLE001 - too quiet is better than no film
                print(f"film: loudness left as it was: {e}", file=sys.stderr)

    def out_of_place(self, name: str = "film.mp4") -> list[int]:
        """The shots whose voice does not lie on its picture in the finished film. The takes were in sync and the film was not (12-23): so the film is measured."""
        import numpy as np
        heard = lambda f: np.frombuffer(self._ff("-i", self.path(f), "-vn", "-af", "highpass=f=200,lowpass=f=3500", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"), np.int16).astype(float)      # noqa: E731
        wrong, played = [], self.beats([length(self.ffmpeg, self.path(f"shot{i + 1}.mp4")) for i in range(self.count)])[0]
        whole = heard(name)
        for i, s in enumerate(self.b["shots"]):
            if not s.get("line"):
                continue
            take = heard(f"shot{i + 1}.mp4")[:int(played[i] * 8000)]
            n = 1 << int(np.ceil(np.log2(len(whole) + len(take))))
            x = np.fft.rfft(whole, n) * np.conj(np.fft.rfft(take, n))
            at = int(np.argmax(np.fft.irfft(x / (np.abs(x) + 1e-9 * np.abs(x).max() + 1e-12), n)[:len(whole)])) / 8000
            if abs(at - sum(played[:i])) > .02:
                wrong.append(i)
        return wrong

    def _speaks_to_the_end(self, n: int) -> bool:
        """Whether the last half second of a spoken shot still has the voice in it."""
        if not self.b["shots"][n].get("line"):
            return False
        said = subprocess.run([self.ffmpeg, "-hide_banner", "-sseof", "-0.5", "-i", self.path(f"shot{n + 1}.mp4"), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=60).stderr
        m = re.search(r"max_volume: (-?[\d.]+) dB", said)
        return not m or float(m[1]) > -32

    def beats(self, lengths: list[float]) -> tuple[list[float], float]:
        """How long each shot plays, in whole frames, and where in the music the film starts. Between two frames the picture waits and the sound does not:
        after three cuts a voice was 74 ms ahead of its lips."""
        played, first = self._beats(lengths)
        return [max(1, int(x * 24 + 1e-6)) / 24 for x in played], first

    def _beats(self, lengths: list[float]) -> tuple[list[float], float]:
        """(how long each shot plays, where in the music the film starts), so that every cut lands on a beat: of our own music, or of
        the known song whose tempo the owner gave. Without a tempo the shots play as they are."""
        from . import beat
        score = self.b.get("score") or {}
        try:
            if self.has("music.mp3"):
                bpm, first = beat.listen(self.ffmpeg, self.path("music.mp3"), beat.said(self.b.get("music") or ""))
            elif score.get("mode") == "song" and score.get("bpm"):
                bpm, first = float(score["bpm"]), 0.0
            else:
                return lengths, 0.0
        except (ImportError, ValueError, OSError, subprocess.SubprocessError):
            return lengths, 0.0
        return beat.grid(lengths, bpm, [self._speaks_to_the_end(i) for i in range(len(lengths))]), first

    def enters(self) -> int:
        """The shot the music comes in with (0 is the first)."""
        n = str(self.b["score"].get("from") if isinstance(self.b.get("score"), dict) else "")
        return int(n) - 1 if n.isdecimal() and 1 <= int(n) <= self.count else 0

    def _cut(self, name: str, music: bool, look: tuple[list[str], str] | None = None, same: str = "") -> None:
        """The shots in a row over one bed of sound that never stops. The video model makes up a new noise for every shot, and
        the jumps between them are what sounds broken: its sound is kept only where somebody speaks. `look`: the filters of each shot and of the whole
        film. `same`: a film that already has this picture, and only the sound is made again."""
        from . import mix
        shots, n, at, starts = self.b["shots"], self.count, 0.0, []
        filmed = [length(self.ffmpeg, self.path(f"shot{i + 1}.mp4")) for i in range(n)]
        played, first = self.beats(filmed)
        for seconds in played:
            starts.append(at)
            at += seconds
        inputs, graph, tracks = [x for i in range(n) for x in ("-i", self.path(f"shot{i + 1}.mp4"))], [], []
        said, told = [i for i, s in enumerate(shots) if s.get("line")], self._told(starts)
        try:
            with open(self.path("view.json"), encoding="utf-8") as f:
                view = json.load(f)
        except (OSError, ValueError):
            view = []

        def feed(args: list[str]) -> str:
            inputs.extend(args)
            return f"[{len([x for x in inputs if x == '-i']) - 1}:a]"

        def track(args: list[str], how: str) -> None:
            graph.append(f"{feed(args)}aresample=48000,aformat=channel_layouts=stereo,{how}[t{len(tracks)}]")
            tracks.append(f"[t{len(tracks)}]")

        def even(file: str, how: str, goal: float) -> str:
            with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
                return mix.level(self.ffmpeg, self.path(file), how, goal)
            return f"{how},loudnorm=I={goal}:TP=-3:LRA=7,aresample=48000"
        late = starts[self.enters()]                     # the music may come in with a later shot: when the radio starts to play
        alone = min([starts[i] for i in said] + [t[0] for t in told] + [late if music else at])                                        # until then the place has the film to itself
        for k, want in enumerate(crew.bed(self.b)):
            if s := self._sound(f"bed{k + 1}.wav", want):
                opens = f",{mix.ride([(1.5, 1.5), (1.0, 1.0)], [0.0, alone], 1.5)}" if 0 < alone < at else ""
                track(["-stream_loop", "-1", "-t", f"{at:.3f}", "-i", s[0]], f"volume={BED - 3 * k - s[1]:.1f}dB,lowpass=f=9000{opens},afade=t=in:d=0.4,afade=t=out:st={max(0, at - 0.8):.3f}:d=0.8")
        wet, song = [], ""                               # what the walls answer to, and how loud
        if music:
            box = mix.source(self.b, self.enters())
            how = even("music.mp3", f"aresample=48000,aformat=channel_layouts=stereo,atrim={first:.3f}:{first + at - late:.3f},asetpts=PTS-STARTPTS,{mix.RADIO if box else mix.SCORE}",
                       MUSIC - 2 * bool(box) if said or told else MUSIC + 2)
            # a set that warms up comes out of its crackle; a score begins with its first note
            graph.append(f"{feed(['-i', self.path('music.mp3')])}{how},afade=t=in:d={1.4 if box else .3},afade=t=out:st={max(0, at - late - 1.2):.3f}:d=1.2:curve=hsin,adelay={late * 1000:.0f}:all=1,{HOLD}[song]")
            song = "[song]"
            if box:
                graph.append(f"[song]asplit[box][w{len(wet)}];[box]{mix.ride([mix.sides(*mix.place(self.b, view, i, box)) for i in range(n)], starts)}[placed]")
                wet.append(-11)
                song = "[placed]"
        for i, shot in enumerate(shots):
            for k, x in enumerate(shot.get("sounds") or []):
                # by the length the shot plays, not the planned one: cut to the beat, a late sound landed in the next shot
                if x["at"] < played[i] - .15 and (s := self._sound(f"foley{i + 1}-{k + 1}.wav", x["what"])):
                    gain = FOLEY - s[1]
                    with contextlib.suppress(OSError, RuntimeError, subprocess.SubprocessError):
                        gain = min(gain, KNOCK - mix.loudest(self.ffmpeg, s[0]))
                    lead, tail = max(0.0, starts[i] + x["at"] - min(s[2], 1.0)), .4 if s[2] else 1.2          # a steady sound does not stop with the picture
                    things = [t for t in self.b.get("set") or [] if t["thing"] == shot.get("focus")] + (shot.get("marks") or [])
                    left, right = mix.sides(*mix.place(self.b, view, i, things[0])) if things else (1, 1)
                    graph.append(f"{feed(['-i', s[0]])}aresample=48000,aformat=channel_layouts=stereo,atrim=0:{played[i] + tail - x['at'] + min(s[2], 1.0):.3f},volume={gain:.1f}dB,highpass=f=70,lowpass=f=8500,"
                                        f"pan=stereo|c0={left:.3f}*c0|c1={right:.3f}*c1,afade=t=in:d={.02 if s[2] else .15},"
                                        f"areverse,afade=t=in:d={tail - .1 if tail > 1 else .15},areverse,adelay={lead * 1000:.0f}:all=1,{HOLD},asplit[f{len(wet)}][w{len(wet)}]")
                    tracks.append(f"[f{len(wet)}]")
                    wet.append(-10)
        made, voices, talks = bool(tracks or song), [], []        # without a sound maker the model's own sound stays, evened out and quiet
        if not crew.bed(self.b) or not any(self.has(f"bed{k + 1}.wav") for k in range(3)):
            from .ads import ROOM_TONE  # a room is never silent: without a bed of its own, faint air under the cuts
            track(["-f", "lavfi", "-t", f"{at:.3f}", "-i", ROOM_TONE], "anull")
        for i, shot in enumerate(shots):
            if shot.get("line") or not made:
                # an L-cut where the shot was filmed longer than it plays: its sound goes on a moment under the next picture, unless somebody speaks there
                on = 0.0 if i + 1 == n or shots[i + 1].get("line") else min(.4, max(0.0, filmed[i] - played[i]))
                how = "highpass=f=90,lowpass=f=7000"
                if shot.get("line"):
                    talk = 0.0, played[i]
                    with contextlib.suppress(OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                        how, talk = mix.voice(self.ffmpeg, self.path(f"shot{i + 1}.mp4"))
                    talks.append((starts[i] + talk[0], starts[i] + min(talk[1], played[i])))
                how = even(f"shot{i + 1}.mp4", f"aresample=48000,aformat=channel_layouts=stereo,atrim=0:{played[i] + on:.3f},{how}", VOICE if shot.get("line") else -30)
                graph.append(f"[{i}:a]{how},afade=t=in:d=0.06,areverse,afade=t=in:d={max(.12, on):.2f},areverse,adelay={starts[i] * 1000 + (EARLY if 'loudnorm' in how else 0):.0f}:all=1,{HOLD}[v{i}a]")
                if shot.get("line"):
                    away = next((p.get("away", 1.5) for w, p in self._seen(i).items() if w == shot.get("speaker")), 1.5)
                    graph.append(f"[v{i}a]asplit[v{i}b][w{len(wet)}]")
                    wet.append(max(-17.0, min(-9.0, -17 + 10 * math.log10(max(away, 1)))))
                    voices.append(f"[v{i}b]")
                else:
                    tracks.append(f"[v{i}a]")
        if told:
            how = even("voice.wav", "aresample=48000,aformat=channel_layouts=stereo,highpass=f=70", VOICE)
            for k, (t, a, b, _) in enumerate(told):
                a = max(0.0, a - .03)
                graph.append(f"{feed(['-i', self.path('voice.wav')])}{how},atrim={a:.3f}:{b + .12:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st={b - a:.3f}:d=0.12,adelay={t * 1000:.0f}:all=1,{HOLD}[n{k}]")
                voices.append(f"[n{k}]")
                talks.append((t, t + b - a))
        if song and talks:
            # a hand on the fader: down before the first word, slowly back after the last, and lower still where the words are
            graph.append(f"{song}asplit[full][lower];[full]{mix.fader(talks, False)}[out];[lower]{mix.CARVED},{mix.fader(talks, True)}[in];[out][in]amix=inputs=2:normalize=0[ducked]")
            song = "[ducked]"
        tracks += voices + ([song] if song else [])
        if wet:
            if mix.room(self.b, self.path("room.wav")):
                graph += [f"[w{k}]volume={db:.1f}dB[s{k}]" for k, db in enumerate(wet)]
                graph.append("".join(f"[s{k}]" for k in range(len(wet))) + f"amix=inputs={len(wet)}:normalize=0:duration=longest[send];{feed(['-i', self.path('room.wav')])}anull[walls];"
                             "[send][walls]afir=dry=1:wet=1:gtype=none:irnorm=-1[room]")
                tracks.append("[room]")
            else:
                graph += [f"[w{k}]anullsink" for k in range(len(wet))]
        words = False
        if not same:
            graph += [f"[{i}:v]setsar=1,fps=24,tpad=stop_mode=clone:stop_duration=1,trim=0:{played[i]:.3f},setpts=PTS-STARTPTS,{look[0][i] if look else 'format=yuv420p'}[p{i}]" for i in range(n)]
            graph.append("".join(f"[p{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[{'cut];' + look[1] if look else 'v]'}")
            if words := bool(told) and self.b.get("captions", True) and self._captions(told):
                graph.append("[v]ass=words.ass[seen]")
        graph.append("".join(tracks) + f"amix=inputs={len(tracks)}:normalize=0:duration=longest,alimiter=limit=0.9:level=0:latency=1,apad,atrim=0:{at:.3f}[a]")
        picture = ["-map", f"{len([x for x in inputs if x == '-i'])}:v", "-c:v", "copy"] if same else ["-map", "[seen]" if words else "[v]", "-c:v", "libx264", *(("-crf", "19", "-preset", "medium") if look else ("-crf", "17", "-preset", "slow"))]
        inputs += ["-i", self.path(same)] if same else []
        self._ff(*inputs, "-filter_complex", ";".join(graph), "-map", "[a]", *picture,
                 "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", self.path(name))

    def title(self) -> str:
        return re.sub(r"\s+", " ", str(self.b.get("title") or "film"))[:60]


def length(ffmpeg: str, clip: str) -> float:
    from . import previz
    return previz.probe(ffmpeg, clip)[2]
