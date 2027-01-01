"""A real product inside a film: the story needs it, the picture shows the thing itself.

A product is a folder <home>/products/<name>/ with photo.png (the thing alone on a plain ground) and product.json:
{"thing": "rose bear", "look": "what it is, exactly", "size": [w, h, d] in metres, "gift": "who gives or uses it, and why",
"behind": "what is seen from behind, without the parts of the front", "filmed": "for the video model: only what is there, never what is not (else it draws it)",
"parts": [[x, y, z, rx, ry, rz], ...]}, the rounded lumps of its shape in shares of its size (x and z from the middle, y from the ground); without them it is a box.
back.png beside it is a real photo from behind. sheet.png is made from them: see sheet().
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil

# Where STORY's rules come from (read 2026-12-24, as reported by the authors and their universities): Tellis, MacInnis, Tirunillai & Zhang 2019: drama, surprise, warmth, animals and babies are shared, a brand
# shown early, long or again and again is not, one shown late is. Akpinar & Berger 2017: a feeling with the product inside the story is shared AND lifts the brand; a feeling without it is only shared.
# Teixeira, Wedel & Pieters 2010: short looks at a brand lose fewer viewers than one long one. All of it is about ads of minutes on television and YouTube, not about reels: posting decides.
from . import crew

STORY = """
The film has a real product in it: the {thing} ({look}). {gift}
It is a film first. Somebody who doesn't care about the product watches it to the end for the story, and remembers the {thing} because the story cannot happen without it.
- The {thing} is what the turn is about: hidden, given, found, misunderstood, kept or left behind. Take it out and there is no story.
- Early on it is a riddle and no product: somebody does something odd with it, and the viewer asks why. Only the turn answers, and the answer is the very reason people give such a thing.
- The feeling is warm, surprised or laughing, never sad at the end. An animal or a child who wants something is watched longer than a person who explains something.
- Between the first look and the turn it is seen in glimpses, two seconds at most. Its one long, clear, beautiful look comes with the turn or right after it.
- One person, one want, one thing the viewer notices before that person does. The ending is a fact that changes what the beginning meant, shown on a face.
- Nobody praises it, explains it, says its name twice, looks into the camera with it or tells anybody to buy. No price, no claim about what it can do.
- It stands or sits on something in the picture, unchanged, never open, broken or worn; people look at it, reach for it, touch it. It never moves by itself unless the client asked for that.
- It is seen whole and close in at least one shot, in the best light of the film, and it is in the picture at the end.
- "set" has one block with exactly the name "{thing}", {w} wide, {h} high, {d} deep, standing on a piece of furniture (its y is the height of that furniture).
- "props" has it as its first entry, with the same name."""


def folder(home: str, name: str) -> str:
    return os.path.join(home, "products", re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-") or "-")


def listed(home: str) -> list[str]:
    try:
        return sorted(n for n in os.listdir(os.path.join(home, "products")) if load(home, n))
    except OSError:
        return []


def load(home: str, name: str) -> dict | None:
    d = folder(home, name)
    try:
        with open(os.path.join(d, "product.json"), encoding="utf-8") as f:
            p = json.load(f)
        w, h, deep = (min(3.0, max(.02, float(x))) for x in p["size"])
        if not os.path.isfile(os.path.join(d, "photo.png")):
            return None
        return {"name": os.path.basename(d), "thing": str(p["thing"])[:40], "look": str(p["look"])[:400], "filmed": str(p.get("filmed") or "")[:400], "gift": str(p.get("gift") or "")[:300], "behind": str(p.get("behind") or "")[:400], "size": [w, h, deep], "parts": crew._parts(p.get("parts"))}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def asked(p: dict) -> str:
    """What the film crew is told about it."""
    w, h, d = p["size"]
    return STORY.format(thing=p["thing"], look=p["look"].strip(" ."), gift=p["gift"], w=w, h=h, d=d)


def measure(h: float) -> str:
    """A height a picture model can see: next to something on every person."""
    like = next((x for top, x in ((.12, "as tall as a finger is long"), (.2, "as tall as a hand is long"), (.32, "as tall as a person's head"), (.5, "as tall as a forearm is long")) if h < top), "")
    return f"{round(h * 100)} cm tall" + (f", {like}" if like else "")


def found(chart, place, picture) -> tuple[float, float, float, float] | None:
    """Where the product is in a picture (left, top, right, bottom, 0 to 1), by its own colour and without asking a model: () when it is not there. The three pictures
    are PIL images. None: its colour can't tell, because it has several, or because the empty place has it too."""
    import numpy as np

    def hsv(im, size):
        a = np.asarray(im.convert("RGB").resize(size).convert("HSV")).astype(int)
        return a[..., 0] * 360 / 255, a[..., 1], a[..., 2]
    h, s, v = hsv(chart, (400, 400))
    strong = (s > 140) & (v > 30)
    n = np.histogram(h[strong], 36, (0, 360))[0]
    near = n + np.roll(n, 1) + np.roll(n, -1)
    if strong.mean() < .02 or near.max() < .8 * n.sum():
        return None
    pure, bright = np.percentile(s[strong], 10) * .9, np.percentile(v[strong], 10) * .7             # brown floorboards have the hue of red roses
    hue, size = int(near.argmax()) * 10 + 5, (144, 256) if picture.height > picture.width else (256, 144)

    def of_it(im):
        h, s, v = hsv(im, size)
        return (s > pure) & (v > bright) & (np.abs((h - hue + 180) % 360 - 180) < 16)
    if of_it(place).mean() > .02:
        return None
    left, best = of_it(picture), []
    while left.any():                                         # the largest piece in one
        y, x = (int(v[0]) for v in np.nonzero(left))
        todo, piece, left[y, x] = [(y, x)], [], False
        while todo:
            y, x = todo.pop()
            piece.append((y, x))
            for p, q in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= p < size[1] and 0 <= q < size[0] and left[p, q]:
                    left[p, q] = False
                    todo.append((p, q))
        best = max(best, piece, key=len)
    if len(best) < 40:
        return ()
    ys, xs = [p[0] for p in best], [p[1] for p in best]
    return min(xs) / size[0], min(ys) / size[1], (max(xs) + 1) / size[0], (max(ys) + 1) / size[1]


def overlap(chart, place, picture, box: list[float]) -> float | None:
    """How well the product stands where the 3D plan put it, 0 to 1: `box` is its place there. One good take had .81, fifteen refused by eye .44 or less (12-27)."""
    a = found(chart, place, picture)
    if not a:
        return a if a is None else 0.0
    both = max(0, min(a[2], box[2]) - max(a[0], box[0])) * max(0, min(a[3], box[3]) - max(a[1], box[1]))
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (box[2] - box[0]) * (box[3] - box[1]) - both)


def true_size(b: dict, thing: str) -> dict:
    """"The bear sits large on the chair" meant large in the picture; the video model made it fill the armchair, and small again in the next shot (12-27)."""
    big = re.compile(rf"(\b{re.escape(thing.split()[-1])}\b(?:[ ,]+(?:still|sits|stays|stands|lies|is|remains|there))*)[ ,]+(?:very )?(?:large|big|huge)\b(?: in (?:the )?(?:frame|picture))?", re.I)
    for s in b["shots"]:
        s.update({k: big.sub(r"\1", v) for k, v in s.items() if isinstance(v, str)})
    if b.get("constant"):
        b["constant"] = [big.sub(r"\1", x) if isinstance(x, str) else x for x in b["constant"]]
    return b


def bind(b: dict, p: dict) -> dict:
    """The plan with the product as it really is: its own size and look, first among the props. ValueError when the crew left it out."""
    block = next((x for x in b["set"] if x["thing"].lower() == p["thing"].lower()), None) or next((x for x in b["set"] if p["thing"].lower() in x["thing"].lower()), None)
    if not block:
        raise ValueError(f"the {p['thing']} is not in the set")
    old = block["thing"]
    for x in [x for x in b["set"] if x["thing"] == old]:      # one block for every place it stands in
        x["thing"], (x["w"], x["h"], x["d"]) = p["thing"], p["size"]
        if p["parts"]:
            x["parts"] = p["parts"]
    others = [x for x in b.get("props") or [] if x["thing"] not in (old, p["thing"])]
    b["props"], b["product"] = [{"thing": p["thing"], "look": p["look"], **({"filmed": p["filmed"]} if p.get("filmed") else {})}, *others][:2], p["name"]
    for s in b["shots"]:
        if s.get("focus") == old:
            s["focus"] = p["thing"]
    return true_size(b, p["thing"])


BACK = ("The camera has walked round to the other side: a photograph of the BACK of the {thing} from image 1, which now faces away from the camera, towards the wall. Its front is not visible any more, nor anything that is only on the front. "
        "What is seen: {behind}. The same size, outline, material and colours as in image 1, on a plain light grey ground in the same light. One object, whole, nothing else, no writing. An unretouched product photograph.")
TRIES = 3


def same_side(a, b) -> bool:
    """The "back" that is the front once more: the light and dark parts lie in the same places (the bear came back with its bow on, 12-24)."""
    from PIL import ImageOps
    x, y = ([v - 128 for v in ImageOps.equalize(im.convert("L").resize((24, 24))).tobytes()] for im in (a, b))
    return sum(p * q for p, q in zip(x, y, strict=True)) > .55 * (sum(p * p for p in x) * sum(q * q for q in y)) ** .5


def lay_out(front, mask, back=None, back_mask=None, size=(1536, 864)) -> bytes:
    """A product's sheet, laid out like a character's: on one flat grey, left a close-up of its surface, in the middle the whole thing from the front, right from behind.
    Close-up and front are the pixels of the real photo, nothing is drawn. All are PIL pictures."""
    from PIL import Image

    from .previz import GREY
    w, h = size
    page = Image.new("RGB", size, GREY)

    def cut(im, m):
        im, m = im.convert("RGB"), m.convert("L").resize(im.size)
        box = m.point(lambda v: 255 if v > 128 else 0).getbbox() or (0, 0, *im.size)
        return Image.composite(im, Image.new("RGB", im.size, GREY), m).crop(box)
    whole, left = cut(front, mask), round(w * .44)
    part = min(whole.width / left, whole.height / h) * .72                                 # near enough to see what it is made of, far enough to see what it is
    x, y = (whole.width - left * part) / 2, (whole.height - h * part) * .45
    page.paste(whole.resize((left, h), Image.LANCZOS, (x, y, x + left * part, y + h * part)), (0, 0))
    for i, im in enumerate((whole, cut(back, back_mask) if back else None)):
        if im:
            room = round(w * .28)
            s = min(room * .94 / im.width, h * .94 / im.height)
            im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
            page.paste(im, (left + room * i + (room - im.width) // 2, (h - im.height) // 2))
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue()


def sheet(home: str, name: str, run, upload) -> str:
    """Makes sheet.png in the product's folder when there is none, or the photos are newer. `run`: a graph's picture as bytes; `upload`: bytes and a name to an uploaded name.
    A back nobody photographed is drawn, and kept as back.guess.png so that it is never taken for a photo."""
    from PIL import Image

    from . import workflows as wf
    d, p = folder(home, name), load(home, name)
    if not p:
        raise ValueError(f"no product {name}")
    at = lambda n: os.path.join(d, n)                                                                       # noqa: E731
    real, to = [at(n) for n in ("photo.png", "back.png") if os.path.isfile(at(n))], at("sheet.png")
    if os.path.isfile(to) and os.path.getmtime(to) >= max(map(os.path.getmtime, real)):
        return to

    def got(path):
        with open(path, "rb") as f:
            return f.read()
    front = got(real[0])
    guess, one = at("back.guess.png"), lambda x: Image.open(io.BytesIO(x))                                    # noqa: E731
    if len(real) < 2 and not os.path.isfile(guess):
        for _ in range(TRIES):
            made = run(wf.flux3([upload(front, "product-front.png")], BACK.format(thing=p["thing"], behind=p["behind"].strip(" .") or "the same surface going on over its back"), 1024, 1024))
            if not same_side(one(front), one(made)):
                with open(guess, "wb") as f:
                    f.write(made)
                break
    back = real[1] if len(real) > 1 else guess if os.path.isfile(guess) else ""                            # no back is better than a wrong one
    pictures = [front, *([got(back)] if back else [])]
    masks = [run(wf.cutout_mask(upload(x, f"product-{i}.png"))) for i, x in enumerate(pictures)]
    page = lay_out(*(one(x) for pair in zip(pictures, masks, strict=True) for x in pair))      # before the file is opened: an empty sheet counted as made
    with open(to, "wb") as out:
        out.write(page)
    return to


def put(home: str, b: dict, to: str) -> bool:
    """Its own photo where the film would draw one: every shot is then made from the real thing. Its sheet, once there is one, goes along
    for the close-up pass: with the sheet the bear was right in 3 of 3 shots, with the photo in 2 (12-24)."""
    p = load(home, b.get("product") or "") if b.get("product") else None
    k = next((i for i, x in enumerate(b.get("props") or []) if p and x["thing"] == p["thing"]), None)
    if k is None:
        return False
    from PIL import Image
    im = Image.open(os.path.join(folder(home, p["name"]), "photo.png")).convert("RGB")
    im.thumbnail((1024, 1024))
    im.save(os.path.join(to, f"prop-{k + 1}.png"))
    drawn = os.path.join(folder(home, p["name"]), "sheet.png")
    if os.path.isfile(drawn):
        shutil.copyfile(drawn, os.path.join(to, f"ware-{k + 1}.png"))
    return True
