"""From a brief to a film, in the order a studio works. Everything runs on this computer.

1. The set in 3D: plain figures and blocks say where everybody stands and how the camera goes, because picture models ignore words like "overhead".
   Geometry checks it: jumps, bodies in furniture or in the floor, heads out of the picture (mockup.html, crew.check).
2. The pieces, each a picture of its own: a chart of every character (the face large, front, back), a chart of the product, the empty place and its corners.
3. The video model puts a shot together from the pieces along the moving 3D plan (_pieces). A still is drawn first only where that cannot work:
   somebody speaks, hands fill the picture, or no take was right.
4. A line somebody says is recorded first; the lips are made for the recording and the head is filmed large for clean teeth (_voiced, spoken.py).
5. The narrator, the music, sounds, captions and the cut (narrate, score, cut).
A local model that sees watches the charts, stills and takes; a recogniser reads the words back; SyncNet measures the lips.

Each step leaves its result in the film's folder and is skipped when that is there: a restart loses nothing, and one piece can be made again without the
others. The shapes stay plain on purpose: drawn over detailed bodies the same shots came out worse (12-23, 12 pairs).

  brief.json  mock1.mp4  cast-<id>.png  prop-1.png  place.png  line1.wav  shot1.mp4  voice.wav  music.mp3  film.mp4
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

from . import crew

WIDE, TALL = (1920, 1088), (1088, 1920)
KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin_skills", "code-video", "scripts")
FIGURES = ("yellow", "blue", "red", "green")            # the dummies in mockup.html, in the order of the cast
PAINTS = {"yellow": "#f2c21a", "blue": "#2f66d8", "red": "#d43c34", "green": "#2f9e57", "purple": "#8a5fb5", "orange": "#e8822a", "pink": "#e58fb0", "brown": "#7a5236", "teal": "#1f8f8a", "grey": "#5b6068"}
SHADES = {"gray": "grey", "lilac": "purple", "violet": "purple", "lavender": "purple", "navy": "blue", "denim": "blue", "burgundy": "red", "maroon": "red", "turquoise": "teal", "olive": "green"}
WORN = r"\b(%s)(?:[ -][\w-]+){0,3}?[ -](?:t-shirt|shirt|jacket|cardigan|coat|jumper|sweater|dress|hoodie|blouse|top|suit|raincoat|overalls)\b"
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
# What a take is held to: only what could not happen in front of a camera. Held to the plan, all seven good first takes of a film were refused, for a cat's ears and who
# sat on which side (12-26). Exam of 12-27, 19 takes marked by eye: WHOLE catches 7 of 9 bad ones, IMPOSSIBLE one more, and both leave all 10 good ones alone.
WHOLE = """Three pictures out of one short film shot: its beginning, middle and end. In it there may only be: {want}.
Look at one body after the other, from head to foot. First write the list, one line for every person, animal, figure and doll you see anywhere in each picture, also small ones at the edge and in the background: what kind of HEAD it has, what BODY the head sits on, the colours of its clothes (both sleeves), how big it is beside the others.
Then compare your list with who may be there, and answer yes or no with a few words:
1. Is somebody there twice, or is there a body nobody named?
2. Does a head sit on the wrong body (an animal's or a bear's head on a person), or is a head a smooth coloured ball, a hood without a face, a dummy?
3. Is somebody in bright plain yellow, green or red from head to foot, or do two sleeves have different colours?
4. Is a person, an animal or the bear see-through, melted into another one, or much too small or too large?
5. Does the bear, if it is there, have eyes, a nose or a mouth?
6. Does something float in the air that nothing holds?
Not faults: something from the list that is not in view (unless it must be there), where somebody stands, which way they look, the pose, the ears, the light, blur.
End with one line of JSON: {{"slop": true or false, "what": "the fault, or empty"}}"""
IMPOSSIBLE = """Image 1 shows twelve moments of one short film shot, left to right, top to bottom. You know nothing about the story, and it does not matter: strange but possible things are fine, so are odd framing, an unusual pose, blur in fast movement and small changes of light.
You look for one thing only: what could not happen in front of a real camera. First take stock, in a few words each:
- Every person and animal: whose head is on whose body? Count heads, arms, legs, tails. Is anybody there twice, or a different size than people are?
- Hands, paws and faces from moment to moment: does one turn into something else, melt into another body, grow, vanish?
- Clothes and things: does anything change colour or shape, float, appear from nowhere, let you see through it? Is somebody a plain coloured dummy?
- The room: does it dissolve into another one?
Then decide: "slop" only when a viewer would notice it at normal speed and think "that is AI". End with one line of JSON: {"slop": true or false, "what": "the impossible thing and the moment, or empty"}"""
LEAST_BAD = ("Three takes of the same film shot. Image 1 is a sheet of twelve moments of take 1, image 2 of take 2, image 3 of take 3, each left to right, top to bottom.\nThe shot should show: {want}.\n"
        "Which take goes into the film? Judge like a strict director, in this order: nothing appears, vanishes, melts or doubles; everybody is a whole, normal person or animal, once; faces and hands are right; "
        "the action happens; it looks like real footage.\nFirst write one short line about the worst fault of each take, then end with one line of JSON: "
        '{{"best": 1, 2 or 3}}')            # exam of 12-27: right for 4 of 5 shots whose best take a person had chosen, in every order (chance: 1 of 3)
PIECED = ((.909375, 77), (.909375, 78), (.725, 5))        # until which step the 3D plan holds the video model, and the seed. Held longer, people sit stiffer (12-27)
CLOSER = ("The FIRST image is a still from a film, the SECOND the reference sheet of its actor. Check by looking, not by guessing: Is it the same person: face shape, eyes, nose, mouth, "
          "hair colour, beard, age, and the same clothes? Is there exactly one person? Is a real place seen behind the person? The empty grey of the sheet there is a fault. Are face, eyes, teeth and any hand right? Does it look like a photograph and not like plastic? Is there no writing?\n"
          'End with one line of JSON: {"ok": true or false, "problem": "the worst fault, or empty", "fix": "what must be seen instead, in one positive sentence, or empty"}')
RAW = "A raw unretouched phone video frame, vertical, everything in focus, plain natural light, normal colours, no filter. Skin with pores."
MASTER = ("The FIRST image is a photograph, the SECOND the chart of its actor, the THIRD the product in it. Check by looking, not by guessing: Is it the same person in the same clothes, once, with a whole body and normal hands? "
          "Is the {thing} the same product, whole, once, touched by nobody? {tall}Are the person and it side by side in a real place?\n"
          'End with one line of JSON: {{"ok": true or false, "problem": "the worst fault, or empty"}}')
MOMENT = ("The FIRST picture is the master, the SECOND a new moment of the same film; it may be closer. The second must show this: {see}\nCheck by looking, not by guessing, one after the other: What do head, eyes, arms and body do "
          "in the second picture, and is that what the text says? Is it the place and the time of day the text says? Is it the same person in the same clothes? {thing} Are face, hands and limbs right, nothing twice, nothing cut in two?\n"
          'End with one line of JSON: {{"ok": true or false, "problem": "the worst fault, or empty", "fix": "what must be seen instead, as one positive sentence about pose, place and light, or empty"}}')
NEAREST = ("The FIRST picture is the master, the next {n} are tries at a new moment of the same film, numbered 1 to {n}. The moment: {see}\nWhich try would a director keep? First: normal people and hands, {thing}. "
           'Then: it shows the moment. Then: how real it looks.\nEnd with one line of JSON: {{"best": the number}}')
SEEDS = (23, 42, 7, 11)                                  # none of them 5: with the seed of the picture it is given, the editor makes that picture again, whatever the words say (12-28)
WARE = ("The FIRST picture is the real product. The SECOND is the same product cut out of one frame of a film: other light, another angle, a little blur and larger or fewer details are all right.\n"
        "Go over the product in the second picture from the top to the bottom, part by part. Say for each part what covers it and in which colour. "
        "It is a fault when a part is made of something the product does not have: bare skin, a face, a mouth, eyes, a hand, another thing growing out of it, a part twice or missing.\n"
        'End with one line of JSON: {"ok": true or false, "problem": "which part and what is on it, or empty", "fix": "what must be seen there instead, in one short sentence, or empty"}')
CHARTS = 3               # tries at a character sheet
CHART = ("This is the reference sheet of one character for a film, on plain grey. Everything later is drawn from it, so one mistake here is in every shot. The character: {look}\n"
         "Check each point by looking, not by guessing:\n"
         "1. Left: one large close-up of the face, from the front, eyes open, nothing of the head cut off at the sides.\n"
         "2. Middle: the whole body from the front down to the feet, WITHOUT a head. Any chin, beard, mouth, ear, hat or face left on it is a mistake.\n"
         "3. Right: the whole body from BEHIND, with the back of the head. A face, buttons, a zip or an open coat on this side is a mistake.\n"
         "4. Both bodies wear the same clothes, colours and shoes, the ones in the description, and belong to the same character as the face.\n"
         "5. Two arms, two hands, two legs, two feet each; when the description names no shoes, any shoes and bare feet are both right; nothing doubled, melted, floating or missing. Exactly one face on the whole sheet: a second face or a scrap of skin beside a body is a mistake.\n"
         "6. The skin of the face is healthy and even, one natural tone: bright red, purple, yellow or green patches are a mistake.\n"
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
CHEST = .19                                             # a head under this share is no medium close-up, whatever the plan calls it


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
        # The outside shots come after all the depth clips. Only a successful run leaves its view.
        if self.has("view.json") and all(self.has(f"{x}{i + 1}.mp4") for i in range(self.count) for x in ("mock", "depth")):
            return
        self.say("Building the set in 3D")
        self._apart_first()
        with open(self.path("set.json"), "w", encoding="utf-8") as f:
            json.dump({**self.b, "cast": self._painted()}, f)
        p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("set.json"), self.folder, "--size", "{}x{}".format(*self.size)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=900)
        if p.returncode:
            raise RuntimeError("the 3D mock-up failed: " + p.stderr.strip()[-300:])
        said = p.stdout.strip().splitlines()[-1]
        views = json.loads(said)
        self.write("view.json", said.encode())
        for n, seen in enumerate(views, 1):
            for wrong in seen.get("motion") or []:       # every frame was looked at: what is wrong here is wrong in the finished film
                self.say(f"Shot {n}, movement: {wrong}")
            if seen.get("gone") and "close-up" not in self.b["shots"][n - 1]["size"]:
                self.say(f"Shot {n}: the {seen['gone'][0]} is outside the picture. Move the camera in the 3D plan if it should be seen")

    def _apart_first(self) -> None:
        """Nobody inside a chair before anything is drawn: the video model films what the plan shows. Moved out as far as it goes; what is left stops the film."""
        def look() -> list[dict]:
            os.makedirs(self.path("apart"), exist_ok=True)
            with open(self.path("apart/set.json"), "w", encoding="utf-8") as f:
                json.dump(self.b, f)
            p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("apart/set.json"), self.path("apart"), "--still", "--size", "272x480" if self.tall else "480x272"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
            if p.returncode:
                raise RuntimeError("the 3D mock-up failed: " + p.stderr.strip()[-300:])
            return json.loads(p.stdout.strip().splitlines()[-1])
        planned, first, seats = json.dumps(self.b), [], None
        for way in range(2):                                     # what works stays as it is; where it can't work out, once more with every sitter tied to a chair (12-30)
            if way:
                self.b = json.loads(planned)
                seats = crew.chairs(self.b)
            left = crew.apart(self.b, look(), seats=seats)
            first = first or left
            for turn in range(8):
                if not left:
                    break
                left = crew.apart(self.b, look(), things=turn > 2, seats=seats)
            if not left:
                break
        if first:
            self.begin(self.folder, self.b, self.tall)
            self.say("Moved apart in the plan: " + "; ".join(first))
        if left:
            raise RuntimeError("the 3D plan still has bodies inside things: " + "; ".join(left))

    def replan(self, brief: dict) -> None:
        """The owner moved something in the 3D plan. What was drawn from the old one goes; its first frames stay aside until settle() has compared them."""
        old, self.b = self.b, brief
        for f in os.listdir(self.folder):
            if (m := re.fullmatch(r"mock(\d+)\.png", f)) and not self.has(f"was{m[1]}.png"):
                os.replace(self.path(f), self.path(f"was{m[1]}.png"))
            elif re.fullmatch(r"(mock|depth|outside|guide)\d+(-fine)?\.\w+|(plan|set|film|film-nomusic)\.mp4|view\.json", f):
                os.remove(self.path(f))
        if old["set"] != brief["set"]:                   # its other corners too: those shots were filmed in the room as it stood before
            for f in [f for f in os.listdir(self.folder) if re.fullmatch(r"place(-\d+)?\.png", f)]:
                os.replace(self.path(f), self.path(f[:-4] + ".before.png"))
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
                if self.has(f"still{i + 1}.own.png"):    # left here it said "has the common room already", and the new picture kept a room of its own
                    os.replace(self.path(f"still{i + 1}.own.png"), self.path(f"still{i + 1}.own.before.png"))
            os.remove(self.path(f"was{i + 1}.png"))

    def plan(self) -> None:
        """The whole film in blocks, to watch before anything is drawn: through the film camera, and from outside with the camera in the picture."""
        for kind, to in (("mock", "plan.mp4"), ("outside", "set.mp4")):
            if not self.has(to) and self.has(f"{kind}1.mp4"):
                self._row(kind, to)

    def _row(self, kind: str, to: str) -> None:
        clips = [x for i in range(self.count) for x in ("-i", self.path(f"{kind}{i + 1}.mp4"))]
        part = self.path("part-" + to)
        try:
            self._ff(*clips, "-filter_complex", "".join(f"[{i}:v]" for i in range(self.count)) + f"concat=n={self.count}:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-crf", "20",
                     "-pix_fmt", "yuv420p", "-movflags", "+faststart", part)
            os.replace(part, self.path(to))
        finally:
            with contextlib.suppress(OSError):
                os.remove(part)

    def cast(self) -> None:
        from . import previz
        seen = {w for s in self.b["shots"] for w in s["who"]}
        m, new, fix = crew.MEDIA[self.b["medium"]], [p for p in self.b["cast"] if p["id"] in seen and not self.has(f"cast-{p['id']}.png")], {}
        for take in range(CHARTS):
            for p in new:
                self.say(f"Casting {p['id']}" + (", again" if take else ""))
                self.write(f"cast-{p['id']}.png", previz.character_sheet(self.cfg, self.c, (p["look"] if self.real else f"{p['look']}, {m['format'].lower()}") + fix.get(p["id"], ""),
                                                                         self.real, m["stock"], **({"heads": p["heads"]} if p.get("heads") else {})))
            new = self._charts(new, fix)
            if not new:
                break
            self.say(f"The sheet of {new[0]['id']} has a mistake: {fix[new[0]['id']].strip()}")
        for p in new:                                    # an hour of filming from a wrong chart is a wrong film
            os.replace(self.path(f"cast-{p['id']}.png"), self.path(f"cast-{p['id']}.refused.png"))
        if new:
            raise RuntimeError(f"no good character sheet of {new[0]['id']} in {CHARTS} tries: {fix[new[0]['id']].strip(' .')}")
        for k, p in enumerate(self.b.get("props") or []):
            if not self.has(f"prop-{k + 1}.png"):
                self.say(f"Drawing the {p['thing']}")
                self.write(f"prop-{k + 1}.png", previz.prop_sheet(self.cfg, self.c, p["look"]))

    def _charts(self, new: list[dict], fix: dict[str, str]) -> list[dict]:
        """Whose sheet has to be drawn again, and in `fix` what to change. Every try is looked at, also the last."""
        from . import qa
        if not new:
            return []
        fix.clear()
        self.say("Checking the character sheets")
        self.c.stop()                                    # the judge needs the memory
        self._up = False
        for p in new:
            v = qa.ask([self.read(f"cast-{p['id']}.png")], CHART.format(look=p["look"]))
            if not v["ok"] and not v.get("unread"):
                fix[p["id"]] = ". " + str(v.get("fix") or v["problem"]).strip()
        qa.unload()
        for w in fix:
            if not self.has(f"cast-{w}.before.png"):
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
        """The colour of somebody's dummy, by name: the one the plan on the disk was drawn with."""
        k = [c["id"] for c in self.b["cast"]].index(who)
        with contextlib.suppress(OSError, ValueError, LookupError, TypeError):
            return json.loads(self.read("set.json"))["cast"][k]["paint"][0]
        return FIGURES[k % 4]

    def _painted(self) -> list[dict]:
        """The cast, each dummy in the colour of its own clothes. A colour of the plan gets through into the film: a yellow dummy gave a boy in yellow, a red one next
        to a red bear a woman dressed as the bear (12-26). In its own colour that does no harm. Never the colour of the product, nor one twice."""
        names, taken, own = "|".join(PAINTS), {c for x in self.b.get("props") or [] for c in re.findall(rf"\b({'|'.join(PAINTS)})\b", f"{x.get('thing', '')} {x.get('look', '')}".lower())}, {}
        for c in self.b["cast"]:
            worn = next((x for x in re.findall(WORN % names, re.sub(r"\w+", lambda m: SHADES.get(m[0], m[0]), str(c.get("look") or "").lower())) if x not in taken), None)
            if worn:
                own[c["id"]] = worn
                taken.add(worn)
        for c in self.b["cast"]:
            if c["id"] not in own:
                own[c["id"]] = next((x for x in (*FIGURES, *PAINTS) if x not in taken), "blue")
                taken.add(own[c["id"]])
        return [{**c, "paint": [own[c["id"]], PAINTS[own[c["id"]]]]} for c in self.b["cast"]]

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
        if self.has("place.png"):
            return
        self.say("Drawing the place")
        self.write("place.png", self._empty())

    def _empty(self, n: int | None = None) -> bytes:
        """The set without people, drawn as a photograph: all of it, or what the camera of shot n sees."""
        from . import workflows as wf
        os.makedirs(self.path("empty"), exist_ok=True)
        b, shot = (self.b, self.b["shots"][0]) if n is None else (self._at(n), self.b["shots"][n])
        if n is not None and shot.get("elsewhere") and self.real and wf.flux3_ok(self.cfg):
            # the 3D set is the main room: drawn from it, a front garden became half that room and half a hedge, and the neighbour waved from inside the flat (12-29)
            return self.run(wf.flux3([], f"A real unretouched photograph, vertical, eye level, medium distance, nobody in it: {crew._s(b['place'].get('look'))} {crew._s(b['place'].get('when'))} {crew._s(crew.grade(self.b))} "
                                     "Open ground in the middle where a person could stand. No text.", *self.size, seed=5))
        # without the things the story is about: a bear on this sheet came back in every shot, orange and as large as a child (12-26)
        about = {p["thing"] for p in self.b.get("props") or []}
        room = [x for x in b["set"] if x["thing"] not in about]
        if n is None:           # a television that faces the sofa stands with its back to this camera: it was drawn as a blank panel over half the picture, five times of five, and without it never (12-30)
            room = [x for x in room if not (re.search(r"\b(television|tv|screen|monitor)\b", x["thing"], re.I) and x.get("z", 0) > .6)]
        whole = {"size": "wide shot", "angle": "eye level", "move": "static", "camera": None, "lens": None}
        if n is not None:
            whole, room = {"move": "static"}, [{k: v for k, v in x.items() if k != "only"} for x in room if not x.get("only") or n + 1 in x["only"]]
        with open(self.path("empty/set.json"), "w", encoding="utf-8") as f:
            json.dump({**b, "set": room, "shots": [{**shot, "who": [], "marks": [], **whole}]}, f)
        p = subprocess.run([sys.executable, os.path.join(KIT, "mockup.py"), self.path("empty/set.json"), self.path("empty"), "--still", "--size", "{}x{}".format(*self.size)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
        if p.returncode:
            raise RuntimeError("the empty set failed: " + p.stderr.strip()[-300:])
        things = ", ".join(dict.fromkeys(self._thing(x["thing"]) for x in room if x["thing"] and not x.get("only")))
        if n is not None and self.real and wf.flux3_ok(self.cfg) and not shot.get("elsewhere") and self.has("place.png"):
            # every corner drawn by itself was another kitchen, six in one film; with the first picture beside the plan it was one (12-26)
            return self.run(wf.flux3(
                [self.c.upload(self.read("empty/mock1.png"), "film-corner.png"), self.c.upload(self.read("place.png"), "film-master.png")],
                f"Turn the 3D mock-up in image 1 into a real photograph. Keep its exact camera, perspective and the place and size of every shape. The shapes are {things}: give each its real "
                f"form and material. {crew._s(b['place'].get('look'))} It is another corner of the same place as in image 2: the same walls, the same materials, the same light. "
                f"{crew.light(self.b)} {crew._s(crew.grade(self.b))} One real unretouched photograph of an empty room, every surface plain and unprinted.", *self.size, seed=5))      # FLUX 3 has no negatives: what is there is said
        if self._in_one_go():                            # by the model that draws the stills, so it is the same room in the same light
            from . import media
            m, fine = crew.MEDIA[self.b["medium"]], "empty/depth1-fine.png"
            return self.run(wf.shaped(
                self.c.upload(self.read("empty/depth1.png"), "film-empty.png"), f"{m['format']}, wide shot of an empty place, nobody is there. {crew.scene_look(b)} In it: {things}. "
                f"{ROOF if any(self._ceiling(n) for n in range(self.count)) else ''} {crew.light(self.b)} {crew._s(crew.grade(self.b))} No text.", *self.size, have=media.available_models(self.cfg),
                fine=self.c.upload(self.read(fine), "film-empty-fine.png") if self.has(fine) else ""))
        return self.run(wf.scene(
            self.cfg, self.c.upload(self.read("empty/mock1.png"), "film-empty.png"),
            f"Turn the 3D mock-up in image 1 into a real {crew.MEDIA[self.b['medium']]['format'].lower()} of an empty place without people. Keep its exact camera angle, perspective "
            f"and the place, size and colour of every shape. The shapes are {things}: give each its real form and material. {crew.scene_look(b)} Nobody is in the picture. No text.",
            self.size[0] * 7 // 10, self.size[1] * 7 // 10))

    def _at(self, n: int) -> dict:
        """The brief as shot n sees it: with the words of its own corner of the place ("where") and of its own time of day ("when"), where the shot names one."""
        where, when = self._own(n)
        # one light for a whole film said "window light in the morning shots, floor lamp in the night shots" to every shot (12-28)
        return {**self.b, "place": {**self.b["place"], **({"look": where} if where else {}), **({"when": when, "light": when} if when else {})}} if where or when else self.b

    def _own(self, n: int) -> tuple[str, str]:
        where, when = (str(self.b["shots"][n].get(k) or "").strip() for k in ("where", "when"))
        return where, "" if when == str(self.b["place"].get("when") or "").strip() else when

    def _scene(self, n: int) -> str:
        """The scene picture of shot n. The video model rebuilds the scene picture it is given: with the landing alone, a shot inside the lift and one at a
        door both became the landing again (12-26). So a shot that sees another corner, or the place at another time, has its own picture."""
        own = self._own(n)
        name = next((f"place-{i + 1}.png" for i in range(self.count) if any(own) and self._own(i) == own), "place.png")
        return name if self.has(name) else "place.png"

    def corners(self) -> None:
        """A scene picture for every other corner the shots name, seen by the camera of the first shot there. Drawn out of the 3D set, with the first scene
        picture beside it: asked for another side of that picture alone, the editor gave the same view again (12-26). The same corner at another time of
        day is the first picture with other light: the same room."""
        from . import workflows as wf
        seen = set()
        for i in range(self.count):
            own, name = self._own(i), f"place-{i + 1}.png"
            if any(own) and own not in seen and not self.has(name) and self.has("place.png"):
                self.say("Drawing another corner of the place" if own[0] else "Drawing the place in another light")
                self.write(name, self._empty(i) if own[0] or not wf.flux3_ok(self.cfg) else self.run(wf.flux3(
                    [self.c.upload(self.read("place.png"), "film-master.png")], f"Relight the photograph in image 1: {crew._s(own[1])} Every wall, piece of furniture and thing keeps its place, "
                    "shape, material and colour, and the camera stays where it is. One real unretouched photograph.", *self.size, seed=5)))
            seen.add(own)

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
        todo, drew = self._closer(self._pieces(self._mastered(todo))), bool(todo)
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
            for i, v in said.items():
                self._note(i, take + 1, **v)
        for i in todo:                                   # none was right: the best of them, not the last
            best = self._best(i)
            self.write(f"still{i + 1}.png", self.read(f"take{i + 1}-{best}.png"))
        qa.unload()
        if drew:                                         # pictures repaired by hand came back repainted: a bear with the ears of a cat (12-28)
            self._one_room(notes)
        return notes

    def _apart(self, n: int) -> bool:
        """Whether the video model puts this shot together itself: out of the charts, the empty place and the moving plan, without a still. In the A/B of 12-26
        it kept the faces, the product and the light that a still put together first had lost. Close-ups too, since the plan's figures wear the colours of
        their actors and the whole chart is sent (before that they stayed plastic dolls). Not where somebody speaks: over a moving plan nobody does."""
        from . import media
        from . import workflows as wf
        s = self.b["shots"][n]
        return bool(self.real and self.b.get("pieces", True) and n in self.cuts() and not s.get("line") and not s.get("hands") and self.has("place.png")
                    and self.has(f"depth{n + 1}.mp4") and all(self.has(f"cast-{w}.png") for w in self._who(n)) and len(self._who(n)) + len(self._props(n)) < 5
                    and {wf.LTX_CAST, wf.LTX_PLAN} <= set(media.available_models(self.cfg)) and all(media.has_nodes(self.cfg, x) for x in ("ComfyUI-LTX2.5-MSR", "ComfyUI-LTXVideo")))

    def _key(self, n: int) -> str:
        """What the video model is told about its pieces: which picture is who, in one line each, where everybody is, and what happens. The 3D plan is not
        mentioned: it sees it. Whoever is named is tied to a picture at once, or one gets the looks of the other."""
        who, things, at = self._who(n), self._props(n), self._at(n)
        names = [*(crew.called(self.b, w) for w in who), *(f"the {self.b['props'][k]['thing']}" for k in things)]
        looks = [*(crew.tag(crew.person(self.b, w)["look"]) for w in who),
                 *(self.b["props"][k].get("filmed") or crew.tag(re.sub(r",? *\b(?:no|without(?: any)?) [\w ]+(?:, [\w ]+)*? (?:or|and) \w+", "", self.b["props"][k]["look"])) for k in things)]      # what a video model is told is not there, it draws (12-27)
        said = crew.placed(at, n, [self.b["props"][k]["thing"] for k in things])
        for i, name in enumerate(names, 1):
            said, there = re.subn(rf"\b{re.escape(name)}\b", rf"\g<0> from Image {i}", said, count=1, flags=re.I)
            said += "" if there else f" {crew._s(name + f' from Image {i} is in the picture')}"
        # LTX-2.5's own guide: the shot first, one light told once. It was told three times, with notes in brackets and what it is not (12-27)
        light = " ".join(x for x in (crew.light(at) or crew._s(at["place"].get("when")), crew._s(crew.grade(at))) if x)
        light = re.sub(r"\s*\([^)]*\)|,\s*(?:no|not|without)\b[^,.;]*|,[^,.;]*\bshots?\b[^,.;]*", "", light)
        # the video model draws what it is told it hears: "rain on the glass door" rained inside the flower shop, on the same shot and seed the counter stayed dry without it (12-30)
        hum = [x for x in crew.bed(at) if not re.search(r"\b(?:rain|wet|drip|storm|thunder|snow|hail|puddle)", x, re.I)]
        shot = self.b["shots"][n]
        # "Medium close-up" over a plan that stands him further back was filmed as both: the same man twice, 2 of 2; called what the plan shows, once, 0 of 2 on the same seeds (12-30)
        seen = self._seen(n)
        head = max((seen.get(w, {}).get("head") or 0 for w in who), default=0)
        size = "medium shot" if shot.get("size") == "medium close-up" and 0 < head < CHEST else shot.get("size")
        shot = crew._s(", ".join(x for x in (size, shot.get("angle")) if x))
        return " ".join([*(f"Image {i}: {crew._s(name)[:-1]}. {crew._s(x)}" for i, (name, x) in enumerate(zip(names, looks, strict=True), 1)),
                         f"Image {len(names) + 1}: the empty place{'' if names else ', ' + str(at['place'].get('look') or '')}.", f"{crew.MEDIA[self.b['medium']].get('moving', 'A real live-action film')} in the place of Image {len(names) + 1}.", shot, crew._s(said),
                         *(f"The {self.b['props'][k]['thing']} stays there the whole time, still, its front turned to the camera{re.sub('.* as tall as', ', no bigger than', self._tall(k, '{}'))}." for k in things),      # "in full view, 25 cm tall" made it stand up on the floor (12-27)
                         crew.once(crew.motion(self.b, n), [self.b["props"][k]["thing"] for k in things]).replace(", the same picture coming to life", "").replace("Everything that is not named stays still and unchanged.", "").strip(),
                         f"{crew._s(names[0] + ' is alone')[:-1]}, nobody else is around." if len(who) == 1 else "Nobody else is around." if who else "Nobody is in the picture.", "Real skin with pores, natural small movements." if who else "", light,
                         crew._s("The sound: " + ", ".join(hum)) if hum else "The sound: a quiet room."])      # the sixth thing LTX's guide asks for; without it the model invented a sound of its own (12-28)

    def _note(self, n: int, take: int, **what) -> None:
        """What was said of a take, with its date: `tally` counts them, so a change to the studio shows in its next films."""
        with open(self.path("notes.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "shot": n + 1, "take": take, **what}, ensure_ascii=False) + "\n")

    def _tall(self, k: int, text: str) -> str:
        """The real height of a product, for whoever films or judges it. '' for a thing whose size nobody measured."""
        from . import placement
        thing = self.b["props"][k]["thing"]
        h = next((x["h"] for x in self.b["set"] if x["thing"] == thing), 0) if self.b.get("product") else 0
        return text.format(placement.measure(h)) if h else ""

    def _mastered(self, todo: list[int]) -> list[int]:
        """The stills of a phone film out of one picture: the person beside the product in the place, and every shot a change of that picture. The same face, room, light
        and product size in all of them, where shots put together one by one differed (Grandpa went from 5 to 8 of 10 with it, The Guard kept its bear, 12-28).
        Back come the shots that need another way: two people, hands, a selfie."""
        from . import qa
        from . import workflows as wf
        shots = [i for i in todo if self.b["shots"][i].get("see") and len(self._who(i)) == 1 and not self.b["shots"][i].get("hands") and self.b["shots"][i]["move"] != "selfie"]
        if not (shots and self.real and self.b["medium"] == "phone" and self.b.get("props") and wf.flux3_ok(self.cfg)):
            return todo
        for w in dict.fromkeys(self._who(i)[0] for i in shots):
            mine = [i for i in shots if self._who(i)[0] == w]
            if not self.has(f"cast-{w}.png") or not self._master(w, mine):
                continue
            fixes, tries, near, thing = {}, {i: [] for i in mine}, self._near(w, mine), self.b["props"][0]["thing"]
            for seed in SEEDS:
                left = [i for i in mine if not self.has(f"still{i + 1}.png")]
                if not left:
                    break
                for i in left:
                    self.say(f"Shot {i + 1} of {self.count}: out of the master picture" + (", again" if tries[i] else ""))
                    if tries[i]:                         # refused once: the person stood as in the master, whatever the words said (The Fridge Apology, 12-29)
                        images = [self._face(w), *([self._photo(0)] if self._shows(i) else [])]
                        text = self._anew(i, w)
                    else:
                        images, text = [near(i), self._face(w)], self._moment(i)
                    tries[i].append(self.run(wf.flux3([self.c.upload(x, f"film-{'anew' if tries[i] else 'near'}{i + 1}-{k}.png") for k, x in enumerate(images)], fixes.get(i, "") + text, *self.size, seed=seed)))
                self.say("Checking the pictures")
                self.c.stop()
                self._up = False
                for i in left:
                    v = qa.ask([self.read(f"master-{w}.png"), tries[i][-1]], MOMENT.format(see=self.b["shots"][i]["see"], thing=f"Is the {thing} whole, the same, and as large beside the person as in the master?"
                               if self._shows(i) else f"Is there no {thing}?"))
                    self._note(i, len(tries[i]), master=True, **v)
                    if v["ok"]:
                        self.write(f"still{i + 1}.png", tries[i][-1])
                    else:
                        fixes[i] = f"Take care: {v['fix']} " if v.get("fix") else ""
            for i in mine:
                if not self.has(f"still{i + 1}.png"):    # a strict judge refused good ones over a gap of two fingers: the best of them
                    self.write(f"still{i + 1}.png", tries[i][self._number(NEAREST.format(n=len(tries[i]), see=self.b["shots"][i]["see"], thing=f"the {thing} whole and as large beside the person as in the master" if self._shows(i) else f"no {thing} in the picture"), [self.read(f"master-{w}.png"), *tries[i]])])
            qa.unload()
        return [i for i in todo if not self.has(f"still{i + 1}.png")]

    def _shows(self, i: int) -> bool:
        return bool(re.search(rf"\b{re.escape(self.b['props'][0]['thing'].split()[-1])}\b", self.b["shots"][i]["see"], re.I))

    def _number(self, ask: str, pictures: list[bytes]) -> int:
        """Which of the pictures after the first the judge names, counted from 0; the last when it names none."""
        from . import qa
        from .media import see
        try:
            return max(0, min(len(pictures) - 1, int(re.findall(r'"best":\s*"?(\d+)', see(qa.VLM, ask, pictures, side=1024))[-1])) - 1)
        except Exception:                                # noqa: BLE001 - no answer: the last try had the judge's own corrections in it
            return len(pictures) - 2

    def _master(self, w: str, shots: list[int]) -> bool:
        """The master picture of somebody: with the product, in the place, as the first shot that shows both tells it. False when no try was right."""
        from . import qa
        from . import workflows as wf
        name, p = f"master-{w}.png", self.b["props"][0]
        first = next((i for i in shots if self._shows(i) and not self._away(i)), None)
        if self.has(name) or first is None:
            return self.has(name)
        look, place = crew.person(self.b, w)["look"].strip(" ."), self.b["place"]
        text = (f"{self.b['shots'][first]['see']} The person is exactly the one of image 1: {look}. The {p['thing']} is the one of image 2: {p['look'].strip(' .')}. {self._tall(0, 'It is {}. ')}"
                f"It stands free on its own, whole in the picture, its front to us, touched by nobody. The place: {crew._s(place.get('look'))} {crew.light(self.b)} {RAW}")
        for seed in (5, 6, 8):
            self.say(f"The master picture of {crew.called(self.b, w)}")
            png = self.run(wf.flux3([self.c.upload(self._face(w), f"film-face-{w}.png"), self.c.upload(self._photo(0), "film-ware.png")], text, *self.size, seed=seed))
            self.c.stop()
            self._up = False
            v = qa.ask([png, self.read(f"cast-{w}.png"), self._photo(0)], MASTER.format(thing=p["thing"], tall=self._tall(0, "It is {}: is it about that large beside the person? ")))
            qa.unload()
            self._note(first, seed, master=w, **v)
            if v["ok"]:
                self.write(name, png)
                return True
        return False

    def _away(self, i: int) -> bool:
        return bool(self.b["shots"][i].get("elsewhere")) or "elsewhere" in (self.b["shots"][i].get("see") or "").lower()

    def _near(self, w: str, shots: list[int]):
        """The master cut to the framing of a shot, before anything is drawn: told "close-up", the editor drew a bare wall behind the face, and the window was gone (12-28)."""
        import numpy as np
        from PIL import Image

        from . import media, phone_edit
        from . import workflows as wf
        whole, box = self.read(f"master-{w}.png"), None
        near = {i for i in shots if "close" in self.b["shots"][i]["size"] and not self._shows(i)}
        if near and wf.CUTTER in media.available_models(self.cfg):
            with Image.open(io.BytesIO(self.run(wf.cutout_mask(self.c.upload(whole, "film-master.png"))))) as m:
                box = phone_edit.outline(phone_edit.head(np.asarray(m.convert("L").resize((108, 192))) > 128))

        def cut(i: int) -> bytes:
            size = self.b["shots"][i]["size"]
            if not box or i not in near:
                return whole
            k = min(1.0, max(.3, (box[3] - box[1]) / (.2 if "medium" in size else .32)))
            x, y, out = min(max(0, (box[0] + box[2] - k) / 2), 1 - k), min(max(0, box[1] - .16 * k), 1 - k), io.BytesIO()
            with Image.open(io.BytesIO(whole)) as im:
                W, H = im.size
                im.convert("RGB").crop((round(x * W), round(y * H), round((x + k) * W), round((y + k) * H))).resize((W, H), Image.LANCZOS).save(out, "PNG")
            return out.getvalue()
        return cut

    def _anew(self, i: int, w: str) -> str:
        """Shot i without the master: with that picture in front of it the editor kept the man where he stood in 18 of 18 tries; from his chart, the product's own photo and
        the place in words he stood where the shot has him in 4 of 4, the same man with the same bear (12-29)."""
        where, told, what = self.b["shots"][i]["see"].partition(": ")
        at = self._at(i)["place"]
        return (f"A photograph: {what if told else where} The person is the one of image 1: {crew.person(self.b, w)['look'].strip(' .')}. "
                + (f"The {self.b['props'][0]['thing']} is the one of image 2, exactly. " if self._shows(i) else "")
                + f"The place: {crew._s(at.get('look'))} {crew._s(at.get('when'))} {RAW}")

    def _moment(self, i: int) -> str:
        """What changes in the master for shot i, and what stays."""
        where, told, what = self.b["shots"][i]["see"].partition(": ")
        where, what = (where, what) if told else (str(self.b["shots"][i].get("where") or "") or ("the one this tells of" if self._away(i) else "the same place"), where)
        thing = self.b["props"][0]["thing"]
        if self._away(i):                                # the two stay as they sit, so the size is right: drawn anew, a bear of 40 cm filled an armchair (12-28)
            where = re.sub(r"\belsewhere,? *", "", where)
            return (f"Replace the whole place in image 1. The new place: {where}, real and lived in. Nothing of the old place is left. "
                    + (f"The person and the {thing} keep exactly the size they have to each other in image 1, side by side. {what} The {thing} is small and leaves much of its seat free." if self._shows(i) else f"{what} No {thing} is there.")
                    + f" Exactly the face of image 2. {RAW}")
        return (f"Change image 1. Now it is: {where}. Change the pose and the face: {what} This change must be plain to see. The framing and everything behind the person stay as in image 1. Exactly the face of image 2, the clothes"
                + (f" and the {thing} of image 1." if self._shows(i) else f" of image 1, without the {thing}.") + f" {RAW}")

    def _pieces(self, todo: list[int]) -> list[int]:
        """Films the shots of `todo` the video model can put together itself; their first frame becomes their still. Back come the shots that still need a
        still drawn: the others."""
        from . import media, qa
        from . import workflows as wf
        shots = [i for i in todo if self._apart(i)]
        if shots:
            self.corners()
        for take, (until, seed) in enumerate(PIECED):
            left = [i for i in shots if not self.has(f"still{i + 1}.png")]
            if not left:
                break
            for i in left:
                self.say(f"Shot {i + 1} of {self.count}: filming from its pieces" + (", again" if take else ""))
                media.unload_llms()                      # one that slipped in between two turns stayed beside the 40 GB of the video model, and the PC ran out of memory (12-27)
                w, h = (1152, 2048) if self.tall else (2048, 1152)                       # what ltx_plan can halve twice
                g = wf.ltx(self.cfg, self.c.upload(self.read(f"mock{i + 1}.png"), f"film-mock{i + 1}.png"), self._key(i), self.b["shots"][i]["seconds"], w, h, hold=0.0, seed=seed)
                refs = [*(self.c.upload(self._page(f"cast-{w}.png"), f"film-page-{w}.png") for w in self._who(i)),
                        *(self.c.upload(self._page(f"{'ware' if self.has(f'ware-{k + 1}.png') else 'prop'}-{k + 1}.png"), f"film-page-prop-{k + 1}.png") for k in self._props(i))]
                place = self.c.upload(self.read(self._scene(i)), "film-place.png")
                g = wf.ltx_plan(wf.ltx_cast(g, refs or [place], place), self.c.upload(self.read(f"depth{i + 1}.mp4"), f"film-depth{i + 1}.mp4"), until)      # an empty room: the place is its only piece
                self.write("large.mp4", self.run(g))
                self._ff("-i", self.path("large.mp4"), "-vf", "scale={0}:{1}:force_original_aspect_ratio=increase:flags=lanczos,crop={0}:{1},setsar=1".format(*self.size), "-c:v", "libx264", "-crf", "12",
                         "-pix_fmt", "yuv420p", "-c:a", "copy", self.path(f"shot{i + 1}.pieces.mp4"))
            self.say("Watching the takes")
            self.c.stop()
            self._up = False
            for i in left:
                first = self._ff("-i", self.path(f"shot{i + 1}.pieces.mp4"), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")
                self.write(f"still{i + 1}.png", first)
                v = self._slop(i, ".pieces")
                if not take:                                                  # for the owner to look at: what the first try was worth
                    os.makedirs(self.path("first-takes"), exist_ok=True)
                    shutil.copyfile(self.path(f"shot{i + 1}.pieces.mp4"), self.path(f"first-takes/shot{i + 1}{'' if v['ok'] else '-refused'}.mp4"))
                if v["ok"]:
                    os.replace(self.path(f"shot{i + 1}.pieces.mp4"), self.path(f"shot{i + 1}.mp4"))
                else:
                    os.remove(self.path(f"still{i + 1}.png"))      # another take, not another word: the checker's advice was filmed too, a "white block" lay on the floor (12-26)
                    os.replace(self.path(f"shot{i + 1}.pieces.mp4"), self.path(f"shot{i + 1}.pieces{take + 1}.mp4"))
                self._note(i, take + 1, pieces=True, **v)
            if take + 1 == len(PIECED):
                wrong = [i for i in left if not self.has(f"still{i + 1}.png") and self._least_bad(i)]
                qa.unload()
                for i in wrong:
                    self.say(f"Shot {i + 1} of {self.count}: the {self.b['props'][0]['thing']} is put into the best take from its photo")
                    self.write(f"still{i + 1}.png", self._product(i, self.read(f"still{i + 1}.png"), 0))
                if wrong:                                              # the painter keeps what it finds: knobs on the soles came back until somebody named them (12-28)
                    self.c.stop()
                    self._up = False
                    self._again(self._wares(wrong))
            qa.unload()
        return [i for i in todo if not self.has(f"still{i + 1}.png")]

    def _slop(self, i: int, take: str) -> dict:
        """Whether something in a take is impossible: three large pictures against the list of who belongs there, then twelve small moments."""
        from . import qa
        from .media import see
        s, clip = self.b["shots"][i], self.path(f"shot{i + 1}{take}.mp4")
        want = "; ".join([*(f"one {re.sub(r'^(an?|one) ', '', str(crew.person(self.b, w).get('look', '')).strip(' .'))}" for w in self._who(i)),
                          *(f"one {self.b['props'][k]['thing']} ({self.b['props'][k]['look'].strip(' .')})" for k in self._props(i))]) or "nobody"
        if cut := re.search(rb"pts_time:([\d.]+)", self._ff("-i", clip, "-vf", "select='gt(scene,0.3)',metadata=print:file=-", "-f", "null", "-")):
            return {"ok": False, "problem": f"it cuts to another picture at {float(cut[1]):.1f} s"}
        found = self._astray(i, clip) if take == ".pieces" else None
        if found is not None and found < .5:
            return {"ok": False, "problem": f"the {self.b['props'][0]['thing']} is not where the plan has it, or not that large"}
        if (wrong := self._up_close(i, clip)) and not wrong["ok"]:
            return wrong
        for k in self._props(i):
            want += f". The {self.b['props'][k]['thing']} must be there: missing from all three pictures it is a fault like the others"
            want += "" if k == 0 and found is not None else self._tall(k, ". It is {}: sitting beside a person its whole body, from feet to ears, is about that tall. Compare the two heights; more than twice as tall as it should be is a fault, unless it is much nearer to the camera")
        for o in crew.extras(self._at(i), i, [self.b["props"][k]["thing"] for k in self._props(i)]):
            want += f". A real {o['thing']} must be there too: missing, or turned into something else, is a fault like the others"
        big = [self._ff("-ss", f"{length(self.ffmpeg, clip) * k:.2f}", "-i", clip, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-") for k in (.08, .5, .9)]
        for ask, pictures, side in ((WHOLE.format(want=f"{want}. Also right is whatever this names: {crew.start(self.b, i)}"), big, 1024), (IMPOSSIBLE, [self._moments(i, take)], 1280)):
            said = see(qa.VLM, ask, pictures, side=side, max_tokens=1600)
            if re.findall(r'"slop":\s*(true|false)', said)[-1:] == ["true"]:
                return {"ok": False, "problem": (re.findall(r'"what":\s*"([^"]*)', said) or [s["action"]])[-1]}
        return {"ok": True, "problem": ""}

    def _up_close(self, i: int, clip: str) -> dict | None:
        """The product large beside its photo. In the whole picture nobody noticed that the bear had two small mouths of skin on its soles (12-28)."""
        from . import qa
        if not self.has("view.json") or 0 not in self._props(i):
            return None
        ware = self._ware(i, self._ff("-ss", f"{length(self.ffmpeg, clip) * .3:.2f}", "-i", clip, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"))
        return ware and qa.ask([self._photo(ware[0]), ware[1]], WARE)

    def _astray(self, i: int, clip: str) -> float | None:
        """Measured, not judged: how well the product in the first picture covers its place in the 3D plan. None where that can't be measured: then the model is asked
        about its size. Asked as well, it refused a bear that had the right one (12-27)."""
        from PIL import Image

        from . import placement
        if not self.b.get("product") or 0 not in self._props(i) or not self.has("view.json") or not self.has("ware-1.png"):
            return None
        with open(self.path("view.json"), encoding="utf-8") as f:
            box = next((x["box"] for x in json.load(f)[i]["view"]["things"] if x["thing"] == self.b["props"][0]["thing"] and x.get("box")), None)
        ware, place = (Image.open(io.BytesIO(x)) for x in (self.read("ware-1.png"), self.read(self._scene(i))))
        shown = lambda k: Image.open(io.BytesIO(self._ff("-ss", f"{length(self.ffmpeg, clip) * k:.2f}", "-i", clip, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")))  # noqa: E731
        if not box:                                                # hidden behind the desk in the plan, so nobody measured, and a pink bear with a face sat there instead of the red one (12-30)
            return 0.0 if all(placement.found(ware, place, shown(k)) == () for k in (0, .5, .9)) else None
        return placement.overlap(ware, place, shown(0), box)

    def _least_bad(self, i: int) -> bool:
        """Every take was refused: the best of them goes in, side by side they are easier to judge than alone. The review before posting still sees the whole film.
        True: only its first picture does, and the product in that has to be painted anew."""
        from . import qa
        from .media import see
        said = see(qa.VLM, LEAST_BAD.format(want=self.b["shots"][i]["action"]), [self._moments(i, f".pieces{k + 1}") for k in range(len(PIECED))], side=1024)
        best = re.findall(r'"best":\s*"?([123])', said)
        if not best:
            return False
        take = self.path(f"shot{i + 1}.pieces{best[-1]}.mp4")
        self.write(f"still{i + 1}.png", self._ff("-i", take, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"))
        if (v := self._up_close(i, take)) and not v["ok"]:       # filmed from this picture alone, with the product put right in it: alone and large, a bear without a face got a nose in 3 of 3 takes (12-28)
            self._note(i, int(best[-1]), pieces=True, ok=False, chosen="repaint", problem=v["problem"])
            return True
        shutil.copyfile(take, self.path(f"shot{i + 1}.mp4"))
        self.say(f"Shot {i + 1} of {self.count}: no take was right, take {best[-1]} is the best of them")
        self._note(i, int(best[-1]), pieces=True, ok=False, chosen=said[:600])
        return False

    def _closer(self, todo: list[int]) -> list[int]:
        """The close shots of somebody, photographed again out of a shot that is filmed: the same person in the same room and light. Back come the shots
        that still need a still drawn."""
        from . import qa
        from . import workflows as wf
        first = lambda i: self.read(f"still{i + 1}.png") if not self.has(f"shot{i + 1}.mp4") else self._ff("-i", self.path(f"shot{i + 1}.mp4"), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")      # noqa: E731
        masters = [i for i in range(self.count) if (self.has(f"shot{i + 1}.mp4") or i not in todo and self.has(f"still{i + 1}.png")) and self._who(i) and "close" not in self.b["shots"][i]["size"]]
        rooms = {i: next((k for k in masters if self._away(k) == self._away(i)), None) for i in todo}      # a train is no room for a face at home
        near = [i for i in todo if rooms[i] is not None and len(self._who(i)) == 1 and ("close" in self.b["shots"][i]["size"] or self.b["shots"][i].get("line")) and not self.b["shots"][i].get("hands")]
        if not near or not wf.flux3_ok(self.cfg):
            return todo
        fixes = {}
        for take in range(2):
            left = [i for i in near if not self.has(f"still{i + 1}.png")]
            for i in left:
                s, w = self.b["shots"][i], self._who(i)[0]
                self.say(f"Shot {i + 1} of {self.count}: the close-up" + (", again" if take else ""))
                scene = self._scene(i) if not self._props(i) and self.has(self._scene(i)) else ""      # with the product in it, the filmed shot is the room: it holds the product
                room = self.c.upload(self.read(scene) if scene else first(rooms[i]), "film-master.png")
                him, who, phone = crew.called(self.b, w), crew._s(crew.person(self.b, w)["look"]), self.b["medium"] == "phone"
                # the empty place first and somebody put into it: asked for "a new camera position" the editor kept the grey of the chart as the wall behind him (12-28)
                text = " ".join(x for x in (
                    f"Raw iPhone selfie taken inside the room of image 1: {him} of image 2 holds the phone at arm's length, the arm reaching toward the camera at the lower edge, seen from the chest up." if s["move"] == "selfie" else
                    f"Put {him} of image 2 into the room of image 1: a {s['size']}, close to the camera, in the middle of the picture.",
                    f"Exactly that face, hair and those clothes. {who}", crew._s(crew.nameless(self.b, s.get("face") or "")), "Alone in the picture.",
                    f"The room of image 1 is clearly seen around and behind. The light of that room falls on the face. {crew.light(self.b)}",
                    "Skin with pores, " + ("everything in focus from front to back." if phone or s["move"] == "selfie" else "fine grain, one real film frame, the background softly out of focus.")) if x) if scene else " ".join(x for x in (
                    f"A new camera position in the place of image 1: a {s['size']} of {crew.called(self.b, w)} of image 2, exactly that face, hair and those clothes: {crew._s(crew.person(self.b, w)['look'])}",
                    crew._s(crew.start(self.b, i)), crew._s(crew.nameless(self.b, s.get("face") or "")), "Nobody else is in the picture.",
                    "The same room, the same light and the same film look as image 1, the background out of focus. One real unretouched film frame, visible skin pores, fine grain. No text.") if x)
                self.write(f"still{i + 1}.png", self.run(wf.flux3([room, self.c.upload(self.read(f"cast-{w}.png"), f"film-chart-{w}.png")], text + fixes.get(i, ""), *self.size, seed=7 + 14 * take)))      # never the 5 of the rooms: with the seed a picture was made with, the editor makes that picture again (12-28)
            self.say("Checking the close-ups")
            self.c.stop()
            self._up = False
            for i in left:
                v = qa.ask([self.read(f"still{i + 1}.png"), self.read(f"cast-{self._who(i)[0]}.png")], CLOSER)
                self._note(i, take + 1, closer=True, **v)
                if not v["ok"]:
                    os.replace(self.path(f"still{i + 1}.png"), self.path(f"still{i + 1}.closer{take + 1}.png"))
                    fixes[i] = " " + v["fix"] if v.get("fix") else ""
            qa.unload()
        return [i for i in todo if not self.has(f"still{i + 1}.png")]

    def _after_warm(self, made: bytes, name: str) -> None:
        self.write("warm.mp4", made)
        self._ff("-i", self.path("warm.mp4"), "-vf", f"trim=start_frame={WARM},setpts=PTS-STARTPTS", "-af", f"atrim=start={WARM / 24:.4f},asetpts=PTS-STARTPTS", "-c:v", "libx264", "-crf", "12",
                 "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", self.path(name))

    def _one_room(self, notes: dict[int, str]) -> None:
        """One room in every shot of a filmed-looking film. Drawn shot by shot the same words gave a dark table and then a red one. The widest good still is
        thrown onto the 3D set and seen by every other camera; the actors are cut out of their own stills and laid over it, one pass makes a photograph of
        that, and what stands on the table goes back in after it. A shot the check likes less this way keeps the still it had."""
        from . import qa
        if any(self.has(f"shot{i + 1}.mp4") for i in self.cuts()) or any(self.has(f"master-{c['id']}.png") for c in self.b["cast"]):      # filmed from its pieces, or out of one picture: one place is in every shot already
            return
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

    def _photo(self, k: int) -> bytes:
        return self.read(f"{'ware' if self.has(f'ware-{k + 1}.png') else 'prop'}-{k + 1}.png")

    def _ware(self, n: int, png: bytes):
        """The real product as this shot has it, cut out of its picture: (which prop, the cut-out), or None when it is not to be seen or too small to judge."""
        from PIL import Image
        k = 0 if self.b.get("product") and self.b.get("props") else None
        box = None if k is None else next((t["box"] for t in self._view(n) if t["thing"] == self.b["props"][k]["thing"] and t.get("box")), None)
        if not box:
            return None
        with Image.open(io.BytesIO(png)) as im:
            (w, h), (x0, y0, x1, y1) = im.size, box
            if (x1 - x0) * w < 60 or (y1 - y0) * h < 60:
                return None
            mx, my, out = (x1 - x0) * .2, (y1 - y0) * .2, io.BytesIO()
            cut = im.convert("RGB").crop(tuple(round(v) for v in (max(0, x0 - mx) * w, max(0, y0 - my) * h, min(1, x1 + mx) * w, min(1, y1 + my) * h)))
            s = 1000 / max(cut.size)
            cut.resize((round(cut.width * s), round(cut.height * s)), Image.LANCZOS).save(out, "PNG")
        return k, out.getvalue()

    def _wares(self, shots: list[int]) -> dict[int, tuple[int, dict]]:
        """The shots in which the product is not the one that is sold: {shot: (prop, what was said)}. The judge is loaded already."""
        from . import qa
        bad = {}
        for n in shots:
            if ware := self._ware(n, self.read(f"still{n + 1}.png")):
                k, cut = ware
                v = qa.ask([self._photo(k), cut], WARE)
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
        for n, (_, v) in bad.items():
            if n in still:
                self.write(f"still{n + 1}.png", old[n])
                self.say(f"Shot {n + 1}: the product still differs from its photo: {still[n][1]['problem'] or 'look at it'}")
            self._note(n, 0, product=v["problem"], mended=n not in still)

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
            h = min(1.0, p["head"] * (5.5 if p.get("pose") in ("sit", "floor") else 8.2))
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
        end = next((i for i in self.cuts() if i > n), self.count)            # the shots that go on from this one started in the old picture too
        for f in (*(f"shot{i + 1}.mp4" for i in range(n, end)), "film.mp4", "film-nomusic.mp4"):       # filmed from the old still
            if self.has(f):
                os.remove(self.path(f))

    def _first(self, n: int) -> bytes:
        if n in self.cuts():
            return self.read(f"still{n + 1}.png")
        # reversed, the last frame comes first: without it this was the frame 0.13 s before the end, and the film hopped back at the join (12-31)
        return self._ff("-sseof", "-0.2", "-i", self.path(f"shot{n}.mp4"), "-vf", "reverse", "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-")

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
                              *([f"Image {len(who) + len(things) + 1}: Scene, the empty place, {crew._s(self._at(n)['place'].get('look'))}"] if self.has("place.png") else []), words])
        g = wf.ltx(self.cfg, self.c.upload(first, "film-frame.png"), words, seconds, *self.size, **guide, **({} if seed is None else {"seed": seed}))
        if not known:
            return g if line else wf.ltx_fine(g, have)
        return wf.ltx_cast(g, [*(self.c.upload(self._face(w), f"film-face-{w}.png") for w in who), *(self.c.upload(self.read(f"prop-{k + 1}.png"), f"film-prop-{k + 1}.png") for k in things)],
                           self.c.upload(self.read(self._scene(n)), "film-place.png") if self.has("place.png") else "")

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
        self._after_warm(made, name)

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

    def _record(self) -> None:
        """Every line somebody says in the picture, spoken by the recorded voice before anything is filmed: both don't fit into the memory together."""
        from . import caramel, hear, lipsync, media
        new = [i for i, s in enumerate(self.b["shots"]) if s.get("line") and s.get("speaker") and not self.has(f"line{i + 1}.wav") and not self.has(f"shot{i + 1}.mp4")]
        if not (new and self.real and hear.available(self.cfg) and lipsync.available(self.cfg) and caramel.there()):
            return
        self.say("Recording what they say")
        if self._up:
            self.c.stop()
            self._up = False
        media.unload_llms()
        for i in new:
            s = self.b["shots"][i]
            os.makedirs(self.path(f"line{i + 1}"), exist_ok=True)
            who = re.search(r"\b(?:(wom[ae]n|girl|lady|mother|grandmother|wife|she|her)|man|boy|father|grandfather|husband|he|his)\b", crew.person(self.b, s["speaker"])["look"], re.I)
            who = "male" if who and not who[1] else "female"
            with contextlib.suppress(RuntimeError, OSError, subprocess.SubprocessError):      # then the video model speaks it itself, as before
                caramel.speak(self.cfg, self.ffmpeg, [" ".join(str(s["line"]).split())], self.path(f"line{i + 1}/line.wav"), who, say=self.say)
                os.replace(self.path(f"line{i + 1}/line.wav"), self.path(f"line{i + 1}.wav"))

    def _voiced(self, n: int, first: bytes, guide: dict, fix: str = "") -> None:
        """A spoken shot with the recorded voice: see spoken.py. The take of the video model's own voice gives the room and the moment, and stays when this one is worse."""
        from . import lipsync, spoken
        name = f"shot{n + 1}.mp4"
        self._film(n, first, guide, fix)
        own = self._lips(n)
        with contextlib.suppress(IndexError, ValueError):                                     # nobody spoke in it: nothing to lay the voice on
            voice, sound = spoken.lay(spoken.pcm(self.ffmpeg, self.path(name)), spoken.pcm(self.ffmpeg, self.path(f"line{n + 1}.wav")))
            os.replace(self.path(name), self.path(f"shot{n + 1}.own.mp4"))
            spoken.save(self.ffmpeg, self.path("sound.wav"), sound)
            spoken.save(self.ffmpeg, self.path("alone.wav"), voice)
            held = {"audio": self.c.upload(self.read("sound.wav"), "film-line.wav")}
            # None: the head fills the picture already, or is no single face. In a hand-held picture it never fitted back in (5 of 5, 12-28): there the best lips of three whole takes win
            box = None if self.b["shots"][n]["move"] in ("selfie", "handheld", "pov") else lipsync.portrait(self.cfg, first)[1]
            made = lambda seed, png, to: (self.write(to, self.run(self._take(n, png, held, fix, seed))), lipsync.score(self.cfg, self.ffmpeg, self.path(to), self.path("alone.wav")))[1]     # noqa: E731
            near = max(((made(s, spoken.large(first, box, self.size) if box else first, f"near{s}.mp4"), s) for s in spoken.SEEDS), key=lambda x: x[0].get("conf", 0))
            picture, lips = f"near{near[1]}.mp4", near[0]
            if box:
                far = made(near[1], first, "far.mp4")
                seam = spoken.back(self.ffmpeg, self.path(picture), self.path("far.mp4"), box, self.size, self.path("laid.mp4"))
                self.say(f"The large head differs by {seam:.0f} at its edge" + ("" if seam <= spoken.APART else ": the shot stays as it was filmed"))
                picture, lips = ("laid.mp4", lips) if seam <= spoken.APART else ("far.mp4", far)
            spoken.save(self.ffmpeg, self.path("sound.wav"), spoken.moved(sound, lips.get("offset", 0) if abs(lips.get("offset", 0)) <= lipsync.MAX_SHIFT else 0))
            self._ff("-i", self.path(picture), "-i", self.path("sound.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", self.path(name))
        if not self.has(name):
            os.replace(self.path(f"shot{n + 1}.own.mp4"), self.path(name))
        now = self._lips(n)
        if own and now and self._spoken(now)[0] < self._spoken(own)[0]:                       # the words went wrong
            os.replace(self.path(f"shot{n + 1}.own.mp4"), self.path(name))
            now = own
        self._measured[n] = self._on_the_lips(n, now)

    def _on_the_lips(self, n: int, now: dict | None) -> dict | None:
        """The sound of a finished take moved onto its lips, and measured again. Moved once by the number of the voice alone, a last line still came .2 s late (12-28)."""
        from . import lipsync, spoken
        late = (now or {}).get("offset", 0)
        if not 2 <= abs(late) <= lipsync.MAX_SHIFT:
            return now
        name, was = self.path(f"shot{n + 1}.mp4"), self.path(f"shot{n + 1}.late.mp4")
        spoken.save(self.ffmpeg, self.path("sound.wav"), spoken.moved(spoken.pcm(self.ffmpeg, name), late))
        self._ff("-i", name, "-i", self.path("sound.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", was)
        os.replace(name, name + ".keep")
        os.replace(was, name)
        new = self._lips(n)
        if new and abs(new.get("offset", 99)) < abs(late) and new.get("words", 1) >= now.get("words", 1) - .05:
            os.remove(name + ".keep")
            return new
        os.replace(name + ".keep", name)
        return now

    def _face(self, who: str) -> bytes:
        """The close-up on somebody's chart."""
        from PIL import Image
        out = io.BytesIO()
        with Image.open(io.BytesIO(self.read(f"cast-{who}.png"))) as im:
            im.convert("RGB").crop((0, 0, round(im.width * .44), im.height)).save(out, "PNG")
        return out.getvalue()

    def _page(self, name: str) -> bytes:
        """A whole chart, close-up, front and back, for the video model: laid out upright when the film is, or it becomes a thin strip in the middle of its frame."""
        from PIL import Image
        W, H = self.size
        with Image.open(io.BytesIO(self.read(name))) as im:
            im = im.convert("RGB")
        if im.width < im.height * 1.3 or W >= H:
            return self.read(name)
        page, top, out = Image.new("RGB", (W, H), im.getpixel((im.width - 2, 2))), round(H * .56), io.BytesIO()
        for part, (y, h) in ((im.crop((0, 0, round(im.width * .44), im.height)), (0, top)), (im.crop((round(im.width * .44), 0, im.width, im.height)), (top, H - top))):
            k = min(W / part.width, h / part.height)
            part = part.resize((round(part.width * k), round(part.height * k)), Image.LANCZOS)
            page.paste(part, ((W - part.width) // 2, y + (h - part.height) // 2))
        page.save(out, "PNG")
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
        from . import qa, spoken
        self.notes, fixes, lips = {}, {}, {}
        self.narrate()
        self._record()
        for take in range(TAKES):
            new = []
            for i in range(self.count):
                if self.has(f"shot{i + 1}.mp4"):
                    continue
                self.say(f"Shot {i + 1} of {self.count}: filming" + (", again" if take else ""))
                first = self._first(i)
                self.write(f"first{i + 1}.png", first)
                guide = self._guide(i, first)
                (self._voiced if self.has(f"line{i + 1}.wav") else self._say_it if self.b["shots"][i].get("line") and not take else self._film)(i, first, guide, fixes.get(i, ""))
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
                    # the lips only decide when they fail in one of the two: the score likes a mouth wide open, and it kept a shout over a deadpan line (12-28)
                    fit = [v.get("words", 1) >= .9 and v.get("conf", 9) >= spoken.MEETS for v in (lips.get(i, {}), said.get(i, {}))]
                    first = self._first_was_better(i) if all(fit) else i in said and self._spoken(lips.get(i, {})) >= self._spoken(said[i])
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
                elif v["ok"] and i in lips and not self._spoken(lips[i])[1] and not (self.has(f"line{i + 1}.wav") and lips[i].get("conf", 0) >= spoken.FITS):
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
                need, longest = sum(x["seconds"] for x in self.b["shots"]) + 3, -1.0
                for _ in range(3):                       # one piece ended after 7 s and another began 3 s later: a hole in the middle of a quiet film (12-30)
                    song = self.run(wf.music(self.cfg, tags + ", instrumental, no vocals", int(need) + 9, beat.said(tags)))
                    self.write("song.mp3", song)
                    if (plays := self._plays("song.mp3")) > longest:
                        longest = plays
                        self.write("music.mp3", song)
                    if plays >= need:
                        break
                os.remove(self.path("song.mp3"))

    def _plays(self, name: str) -> float:
        """How many seconds a song goes on before it is silent for the first time."""
        # silence is laid behind it, so a song without a hole ends in one too
        heard = self._ff("-i", self.path(name), "-af", "apad=pad_dur=1,silencedetect=n=-50dB:d=0.7,ametadata=print:file=-", "-f", "null", "-").decode(errors="replace")
        return float(re.search(r"silence_start=([\d.]+)", heard)[1])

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
        who = str(self.b.get("narrator") or "Miles")
        if who.lower().startswith("caramel"):            # "Caramel female", "Caramel male"
            from . import caramel
            spans = caramel.speak(self.cfg, self.ffmpeg, list(lines.values()), self.path("voice.wav"), "male" if who.lower().split()[-1] == "male" else "female", say=self.say)
        else:
            spans = ads.speak(ads.setup(self.cfg), list(lines.values()), self.path("voice.wav"), who)
        self.write("voice.json", json.dumps({"lines": list(lines.values()), "shots": list(lines), "spans": spans}).encode())

    def _told(self, starts: list[float]) -> list[tuple[float, float, float, str]]:
        """Where every line of the narrator goes in the film: (second in the film, its start and end in the recording, the words). A line that is longer than its shot
        runs on over the cut, and the next one waits for it. Never over somebody who speaks in the picture: it waits until they have finished."""
        try:
            v = json.loads(self.read("voice.json"))
        except (OSError, ValueError):
            return []
        out, free, lips = [], 0.0, self._in_picture(starts)
        for i, (a, b), words in zip(v["shots"], v["spans"], v["lines"], strict=True):
            at = max(starts[i] + (.3 if i == 0 else .15), free)
            for t, _, d, _ in lips:
                if at < t + d and at + b - a > t:
                    at = t + d + .25
            out.append((at, a, b, words))
            free = at + b - a + .25
        return out

    def _in_picture(self, starts: list[float]) -> list[tuple[float, float, float, str]]:
        """What is said in the picture, in the form of _told: measured in the takes, where the voice is louder than a fifth of its loudest moment."""
        import numpy as np
        out = []
        for i, s in enumerate(self.b["shots"]):
            if not s.get("line") or not self.has(f"shot{i + 1}.mp4"):
                continue
            x = np.frombuffer(self._ff("-i", self.path(f"shot{i + 1}.mp4"), "-vn", "-af", "highpass=f=200,lowpass=f=3500", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"), np.int16).astype(float)
            e = np.array([np.sqrt(np.mean(x[k:k + 400] ** 2)) for k in range(0, len(x), 400)])
            if len(e) and e.max() > 50:
                on = np.flatnonzero(e > e.max() / 5) * .05
                out.append((starts[i] + float(on[0]), 0.0, float(on[-1] - on[0]) + .1, " ".join(str(s["line"]).split())))
        return out

    def _captions(self, told: list[tuple[float, float, float, str]]) -> bool:
        """What is said, a few words at a time under the picture: most people meet a film without its sound."""
        w, h = self.size
        rows, when = [], lambda t: f"{int(t // 3600)}:{int(t // 60 % 60):02}:{t % 60:05.2f}"
        for n, (at, a, b, words) in enumerate(told):
            after = min((x[0] for x in told[n + 1:]), default=1e9)       # two captions at once stand on two lines, and the new one jumps
            said, parts = [[]], []
            for word in words.split():
                said[-1].append(word)
                if word[-1] in ",.;:!?" and len(said[-1]) > 1:
                    said.append([])
            for p in said:                               # up to five words, shared out evenly: "in the" and then "lift." alone looks broken off
                rows_of = -(-len(p) // 5)
                parts += [" ".join(p[len(p) * i // rows_of:len(p) * (i + 1) // rows_of]) for i in range(rows_of)]
            letters, t = sum(len(p) + 3 for p in parts), at
            lasts = max(b - a, min(after - at, len(words.split()) / 3.5))       # quick words stay to be read, in the silence behind them (12-27)
            for k, p in enumerate(parts):
                end = t + lasts * (len(p) + 3) / letters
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
        played = beat.grid(lengths, bpm, [self._speaks_to_the_end(i) for i in range(len(lengths))])
        if self._fits(played):
            return played, first
        # The words lead: on the beat a line ran on into the next shot and the last one was cut off (12-26). Every shot plays whole, and the beat falls
        # on the cut to the last one.
        return lengths, first + -sum(int(x * 24 + 1e-6) / 24 for x in lengths[:-1]) % (60 / bpm)

    def _fits(self, played: list[float]) -> bool:
        """Whether every line of the narrator ends with its own shot, or in the first third of a second after it."""
        ends = [sum(played[:i + 1]) for i in range(len(played))]
        told = self._told([0.0, *ends[:-1]])
        on = json.loads(self.read("voice.json"))["shots"] if told else []
        return all(at + b - a <= ends[i] + .35 * (i + 1 < len(ends)) for i, (at, a, b, _) in zip(on, told, strict=True))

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
            if words := bool(told or said) and self.b.get("captions", True) and self._captions(sorted([*told, *self._in_picture(starts)])):
                graph.append("[v]ass=words.ass[seen]")
        graph.append("".join(tracks) + f"amix=inputs={len(tracks)}:normalize=0:duration=longest,alimiter=limit=0.9:level=0:latency=1,apad,atrim=0:{at:.3f}[a]")
        picture = ["-map", f"{len([x for x in inputs if x == '-i'])}:v", "-c:v", "copy"] if same else ["-map", "[seen]" if words else "[v]", "-c:v", "libx264", *(("-crf", "19", "-preset", "medium") if look else ("-crf", "17", "-preset", "slow"))]
        inputs += ["-i", self.path(same)] if same else []
        self._ff(*inputs, "-filter_complex", ";".join(graph), "-map", "[a]", *picture,
                 "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", self.path(name))

    def title(self) -> str:
        return re.sub(r"\s+", " ", str(self.b.get("title") or "film"))[:60]


def tally(notes: list[dict]) -> dict:
    """How well the studio filmed: {"shots", "first" (right at the first take), "takes", "why" (what was wrong, newest first),
    "look" (shots that went in although every take was refused: the ones to look at first)}. Undated notes are older than
    the count and stay out."""
    takes = [x for x in notes if x.get("at") and x.get("take") and "ok" in x and "chosen" not in x and not x.get("closer")]
    first = [x for x in takes if x["take"] == 1]
    return {"shots": len(first), "first": sum(bool(x["ok"]) for x in first), "takes": len(takes),
            "why": [f"{x['at'][5:10]} shot {x['shot']}: {x.get('problem') or '?'}" for x in reversed(takes) if not x["ok"]],
            "look": [f"shot {x['shot']}, take {x['take']}" for x in notes if x.get("at") and x.get("chosen") not in (None, "repaint")]}


def length(ffmpeg: str, clip: str) -> float:
    from . import previz
    return previz.probe(ffmpeg, clip)[2]


if __name__ == "__main__":                       # python -m harness.film RUN...: is the studio getting better?
    for run in sys.argv[1:]:
        with open(os.path.join(run, "notes.jsonl"), encoding="utf-8") as f:
            t = tally([json.loads(x) for x in f if x.strip()])
        print(f"{run}: {t['first']} of {t['shots']} shots right at the first take, {t['takes']} takes", *(f"look at {x}: no take was right" for x in t["look"]), *t["why"][:8], sep="\n  ")
