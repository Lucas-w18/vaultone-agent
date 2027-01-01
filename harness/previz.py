"""Film from a 3D scene: the blocks decide the camera, the places and the timing, the image model decides the look,
and the video model paints over the 3D clip's own movement.

  1. The clip's first frame becomes a film still (Qwen-Image-Edit), with up to two pictures of who or what must be in it.
  2. The clip takes on that still's colours. Without this its grey comes through in the film.
  3. LTX starts from the still and from the noised clip (workflows.ltx, follow=).

Tried and dropped: giving LTX only the first and last still. When the camera travels far it dissolves from one to the other.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile

FPS, MOST = 24, 10.0

STILL = ("Turn the 3D blockout in image 1 into a real film still. Keep its exact camera angle, framing, perspective and "
         "horizon, and the place and size of every object. {people}{look} Real materials, real people with natural skin and "
         "faces. No text.")
# told only who is in the scene, the image model left the block figures standing and put people beside them (0 of 6 right)
SWAP = "Replace the {figure} with {becomes}, in exactly the same spot, at the same size, facing the same way. "
COUNT = "Exactly {n} in the picture, nobody else; no mannequin or block figure is left. "
REFS = " The people or things in {which} must look exactly like they do there."


PLACED = ("The FIRST image is a 3D blockout of a film shot, made of simple shapes. The SECOND is a film still made from it.\n"
          "1. In the first image, list every human figure from left to right: its colours, where it stands as a "
          "percentage of the picture's width, its height as a percentage of the picture's height, and whether the "
          "edge of the picture cuts it off. Look at the edges too.\n"
          "2. Do the same for the people in the second image.\n"
          "3. Compare: the same number of people, in the same order from left to right, each within 8 percent of its "
          "place and about the same size?\n"
          "4. Are the camera height and angle the same, and are the largest objects (walls, doors, posts, furniture) in "
          "the same places?\n"
          "Ignore light, colour, material, clothes, small details and things added in the far background.\n"
          'End with one line of JSON: {"ok": true or false, "problem": "who or what is in the wrong place, or empty", "fix": '
          '"where it belongs, in one positive sentence, or empty"}')
STILLS, ROUNDS = 3, 2


def probe(ffmpeg: str, clip: str) -> tuple[int, int, float]:
    """Width, height and seconds of a clip."""
    tool = os.path.join(os.path.dirname(ffmpeg), os.path.basename(ffmpeg).replace("ffmpeg", "ffprobe"))
    p = subprocess.run([tool, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                        "-of", "json", clip], capture_output=True, text=True, timeout=60)
    try:
        d = json.loads(p.stdout)
        return d["streams"][0]["width"], d["streams"][0]["height"], float(d["format"]["duration"])
    except (ValueError, LookupError) as e:
        raise ValueError(f"{os.path.basename(clip)} is not a video that opens") from e


def size(w: int, h: int) -> tuple[int, int]:
    return (1920, 1088) if w > h else (1088, 1920) if h > w else (1280, 1280)


def frame(ffmpeg: str, clip: str) -> bytes:
    p = subprocess.run([ffmpeg, "-v", "error", "-i", clip, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"],
                       capture_output=True, timeout=60)
    if not p.stdout:
        raise ValueError("the 3D clip has no first frame")
    return p.stdout


def tint(ffmpeg: str, clip: str, still: bytes, out: str, w: int, h: int, frames: int) -> None:
    """The clip in the still's colours: each channel gets the still's middle and spread, measured on the first frame."""
    from PIL import Image, ImageStat
    n = w * h * 3
    stats = lambda im: ImageStat.Stat(im.convert("YCbCr").resize((w // 4, h // 4)))        # noqa: E731
    target = stats(Image.open(io.BytesIO(still)))
    read = subprocess.Popen([ffmpeg, "-v", "error", "-i", clip, "-vf", f"fps={FPS},scale={w}:{h}",
                             "-frames:v", str(frames), "-f", "rawvideo", "-pix_fmt",
                             "rgb24", "-"], stdout=subprocess.PIPE)
    write = table = None
    try:
        write = subprocess.Popen([ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS),
                                  "-i", "-", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
        while len(raw := read.stdout.read(n)) == n:
            im = Image.frombytes("RGB", (w, h), raw)
            if table is None:
                now, table = stats(im), []
                for m, sd, tm, tsd in zip(now.mean, now.stddev, target.mean, target.stddev, strict=True):
                    gain = min(2.2, max(0.4, tsd / max(sd, 1e-3)))
                    table += [int(min(255, max(0, (v - m) * gain + tm))) for v in range(256)]
            write.stdin.write(im.convert("YCbCr").point(table).convert("RGB").tobytes())
    finally:
        read.stdout.close()
        read.wait()
        if write is not None:
            try:
                write.stdin.close()
            finally:
                write.wait()
    if table is None or read.returncode or write.returncode:
        raise RuntimeError("the 3D clip could not be read")


def _still(c, cfg: dict, blocks: bytes, prompt: str, w: int, h: int, refs: list[str], workspace: str) -> bytes:
    """A still that agrees with the blockout. One with a person in another place makes the film dissolve on its way
    back to the clip, so a wrong still stops here, before the expensive step."""
    from . import media, qa
    from . import workflows as wf
    fix = ""
    for _ in range(ROUNDS):
        first = c.upload(blocks, "previz-first.png")
        made = [c.fetch(c.run(wf.scene(cfg, first, prompt + fix, w, h, extra=refs))[0]) for _ in range(STILLS)]
        c.stop()                              # the judge needs the memory
        said = None
        for png in made:
            v = qa.ask([blocks, png], PLACED)
            if v["ok"]:
                break
            said = v
        qa.unload()
        c.start()
        if v["ok"]:
            return png
        fix = f" {said['fix']}" if said.get("fix") else ""
    kept = [media.save(workspace, png, f"refused {i + 1}", ".png", {"tool": "film_from_3d", "refused": said["problem"], "prompt": prompt + fix})
            for i, png in enumerate(made)]
    raise ValueError(f"no still agreed with the 3D clip's first frame ({said['problem']}). Look at {', '.join(kept)}. Start the clip with every person "
                     "whole in the picture and apart from each other, or say in `people` where each one stands")


def _figure(im) -> tuple[int, int, int, int]:
    """The box around whoever stands on the plain background."""
    from PIL import Image, ImageChops, ImageFilter
    ground = Image.new("RGB", im.size, im.getpixel((3, 3)))
    diff = ImageChops.difference(im, ground).convert("L").filter(ImageFilter.MedianFilter(5)).point(lambda v: 255 if v > 38 else 0)
    return diff.getbbox() or (0, 0, *im.size)


GREY = (128, 128, 128)


def _collar(mask, heads: float = 7.5) -> int:
    """The row under the neck, where the shoulders or the collar begin. A cut at a fixed height left the chin or the beard of 3 people of 6 on the chart (12-23)."""
    solid = mask.point(lambda v: 255 if v > 128 else 0)
    x0, y0, x1, y1 = solid.getbbox() or (0, 0, *mask.size)
    tall, wide = y1 - y0, lambda y: (b[2] - b[0] if (b := solid.crop((0, y, mask.width, y + 1)).getbbox()) else 0)
    usual = (1.34 if heads > 5 else 1.14) / heads                                 # down to the collar: a beard hangs in front of the neck, the outline cannot tell
    rows = {y: wide(y) for y in range(y0 + int(tall * usual * .7), min(y1, y0 + int(tall * usual * 1.3)))}
    if not rows:
        return y0 + round(tall * usual)
    neck = min((y for y in rows if y < y0 + tall * usual * 1.25), key=rows.get, default=min(rows))
    out = next((y for y in rows if y > neck and rows[y] > 1.3 * rows[neck]), 0)       # hair down to the shoulders shows no neck
    return min(max(out, y0 + round(tall * usual)), y0 + round(tall * usual * 1.2)) if out else y0 + round(tall * usual * 1.2)      # no neck to be seen: a heavy man's chin stayed on at 1.08


def _no_head(im, mask, heads: float = 7.5) -> None:
    """The whole head off a full-body picture. Any face or hair left there is a second person for the model to average with the close-up."""
    from PIL import Image, ImageDraw, ImageFilter
    x0, y0, x1, y1 = mask.point(lambda v: 255 if v > 128 else 0).getbbox() or (0, 0, *im.size)
    neck = _collar(mask, heads)
    off = Image.new("L", im.size, 0)
    ImageDraw.Draw(off).rectangle([0, 0, im.width, neck], fill=255)
    im.paste(GREY, mask=off.filter(ImageFilter.GaussianBlur(max(1, (y1 - y0) * .002))))


def _shoulders(mask) -> int:
    """The row where the shoulders begin: much wider than the row halfway up to the top of the head. 0 when there is none in the picture."""
    small = mask.point(lambda v: 255 if v > 128 else 0).resize((100, 200))
    wide = [b[2] - b[0] if (b := small.crop((0, y, 100, y + 1)).getbbox()) else 0 for y in range(200)]
    top = next((y for y, w in enumerate(wide) if w > 8), 200)      # a hair that stands up is not the top of the head
    # and nobody's shoulders are nearer to the top of the head than the head is wide: a chart's face was a piece of forehead (12-27)
    tall = lambda y: (y - top) * mask.height / 200 > .9 * wide[(top + y) // 2] * mask.width / 100                       # noqa: E731
    return next((round(y * mask.height / 200) for y in range(top + 20, 200) if wide[y] > 1.6 * wide[(top + y) // 2] > 0 and tall(y)), 0)


def _close(head, mask, shape: float, heads: float = 7.5):
    """The face as a close-up on the chart's grey, whatever stood behind it: hair to collar, `shape` wide for its height."""
    from PIL import Image
    mask = mask.resize(head.size)
    head = Image.composite(head, Image.new("RGB", head.size, GREY), mask)
    x0, y0, x1, y1 = mask.point(lambda v: 255 if v > 128 else 0).getbbox() or (0, 0, *head.size)
    low = _shoulders(mask)
    if heads < 5:                                        # a puppet's shoulders are narrower than its head, which is about as high as wide
        rows = [b[2] - b[0] for y in range(y0, y0 + (y1 - y0) // 2, 4) if (b := mask.crop((0, y, head.width, y + 1)).point(lambda v: 255 if v > 128 else 0).getbbox())]
        low = round(y0 + max(rows, default=0) * 1.02)
    if not low or low - y0 > head.height * .75:
        return head
    h = (low - y0) * 1.32
    w, top = h * shape, y0 - (low - y0) * .1
    a = mask.crop((0, y0, head.width, (y0 + low) // 2)).point(lambda v: 255 if v > 128 else 0).getbbox()
    mid = (a[0] + a[2]) / 2 if a else (x0 + x1) / 2
    page = Image.new("RGB", (round(w), round(h)), GREY)
    page.paste(head, (round(w / 2 - mid), round(-top)))
    return page


def _one(mask):
    """Only the largest piece of a cut-out. A second, floating face beside the back view was on a chart, and every shot was filmed from it (12-27)."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    small = mask.resize((max(1, mask.width // 6), max(1, mask.height // 6))).point(lambda v: 255 if v > 100 else 0)
    pieces, n = small.load(), 0
    sizes = {}
    for y in range(small.height):
        for x in range(small.width):
            if pieces[x, y] == 255 and n < 254:
                n += 1
                ImageDraw.floodfill(small, (x, y), n)
                sizes[n] = small.histogram()[n]
    if len(sizes) < 2:
        return mask
    keep = max(sizes, key=sizes.get)
    body = small.point(lambda v: 255 if v == keep else 0).filter(ImageFilter.MaxFilter(3)).resize(mask.size, Image.NEAREST)
    return ImageChops.darker(mask, body)


def lay_out(face: bytes, front: bytes, back: bytes, size=(1536, 864), masks: tuple[bytes, ...] | None = None, heads: float = 7.5) -> bytes:
    """A character's chart in 16:9 on one flat grey, as the owner wants it: left the face in close-up, in the middle the whole body from the front with its head
    cropped off, right the whole body from behind. Only the close-up may show a face. `masks`: the cut-outs of the two bodies and of the face; without them
    the outline is guessed from the background."""
    from PIL import Image
    w, h = size
    page = Image.new("RGB", size, GREY)
    head = Image.open(io.BytesIO(face)).convert("RGB")
    if masks and len(masks) > 2:
        head = _close(head, Image.open(io.BytesIO(masks[2])).convert("L"), w * .44 / h, heads)
    s = max(w * 0.44 / head.width, h / head.height)
    head = head.resize((round(head.width * s), round(head.height * s)), Image.LANCZOS)
    x, y = (head.width - round(w * 0.44)) // 2, max(0, (head.height - h) // 4)
    page.paste(head.crop((x, y, x + round(w * 0.44), y + h)), (0, 0))
    for i, png in enumerate((front, back)):
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if masks:
            mask = _one(Image.open(io.BytesIO(masks[i])).convert("L").resize(im.size))
        else:
            mask = Image.new("L", im.size, 0)
            mask.paste(255, _figure(im))
        if not i:
            _no_head(im, mask, heads)
        if masks:
            im = Image.composite(im, Image.new("RGB", im.size, GREY), mask)
        x0, y0, x1, y1 = mask.point(lambda v: 255 if v > 128 else 0).getbbox() or (0, 0, *im.size)
        pw = round(w * 0.28)
        im = im.crop((x0, y0, x1, y1))
        s = min(pw * 0.94 / im.width, h * 0.96 / im.height)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
        page.paste(im, (round(w * (0.44 + 0.28 * i)) + (pw - im.width) // 2, (h - im.height) // 2))
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue()


def character_sheet(cfg: dict, c, look: str, real: bool = True, stock: str = "", face: bytes | None = None, heads: float = 7.5) -> bytes:
    """A character's reference: the face first, both bodies from that face. `c`: a running Comfy. `face`: a close-up that exists already."""
    from . import ads, crew
    from . import workflows as wf
    from .media import available_models
    p, have = crew.sheet_panels(look, real, stock), available_models(cfg)
    draw = lambda g: c.fetch(c.run(g)[0])                                                       # noqa: E731
    if real and ads.ideogram_ok(cfg) and not wf.missing(have, wf.IDEOGRAM):                     # the most real faces of four models, and every mark that was asked for (12-23)
        face = face or draw(wf.ideogram_scene(cfg, "", p["plain"], 896, 1152, magic=False))
        name = c.upload(face, "sheet-face.png")
        front = draw(wf.ideogram_scene(cfg, name, p["front"], 768, 1344, magic=False))
        # the back sees the front too, or it gets other shoes
        bodies = [front, draw(wf.ideogram_scene(cfg, name, p["back"] + " Exactly the clothes and shoes of image 2, which shows the same person from the front.", 768, 1344,
                                                extra=[c.upload(front, "sheet-front.png")], magic=False))]
    else:
        face = face or draw(wf.image(cfg, p["face"], "fast", 896, 1152))
        name = c.upload(face, "sheet-face.png")
        bodies = [draw(wf.scene(cfg, name, p[k], 768, 1344)) for k in ("front", "back")]
    cut = wf.CUTTER in have
    masks = tuple(c.fetch(c.run(wf.cutout_mask(c.upload(b, "sheet-body.png")))[0]) for b in (*bodies, face)) if cut else None
    return lay_out(face, *bodies, masks=masks, **({"heads": heads} if heads != 7.5 else {}))


def turned(cfg: dict, c, sheet: bytes, side: str) -> bytes:
    """The same chart with the head turned the way a shot needs it. From a chart with a front view only, every head came out facing the camera (12-23).
    `side`: which way the face looks in the picture, "left", "three-quarter right" and so on."""
    from PIL import Image

    from . import ads
    from . import workflows as wf
    from .media import available_models
    way, half = side.split()[-1], side.startswith("three")
    page = Image.open(io.BytesIO(sheet)).convert("RGB")
    w, h = round(page.width * .44), page.height
    face = io.BytesIO()
    page.crop((0, 0, w, h)).save(face, "PNG")
    ask = (f"The same person as in image 1, photographed again a second later in front of the same wall in the same light: the same face, age, skin, hair and clothes. Now "
           f"{'the head and shoulders are turned to the ' + way + ' in a three-quarter view, both eyes just visible' if half else 'the head is in full profile, only one eye visible'}: the "
           f"nose points to the {way} edge of the picture and the eyes look past the camera to the {way}. Neutral, relaxed. An unedited photograph with visible pores, one person, one picture.")
    draw = wf.ideogram_scene if ads.ideogram_ok(cfg) and not wf.missing(available_models(cfg), wf.IDEOGRAM) else wf.scene
    new = c.fetch(c.run(draw(cfg, c.upload(face.getvalue(), "sheet-face.png"), ask, 896, 1152, **({"magic": False} if draw is wf.ideogram_scene else {})))[0])
    head = Image.open(io.BytesIO(new)).convert("RGB")
    s = max(w / head.width, h / head.height)
    head = head.resize((round(head.width * s), round(head.height * s)), Image.LANCZOS)
    x, y = (head.width - w) // 2, max(0, (head.height - h) // 4)
    page.paste(head.crop((x, y, x + w, y + h)), (0, 0))
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue()


def whole(cfg: dict, c, sheet: bytes, side: str) -> bytes:
    """Somebody from head to shoes, turned as a wide shot needs them. For a small figure the chart is no use: its large face came back in the picture as
    large as it is there (12-23)."""
    from PIL import Image

    from . import ads, crew
    from . import workflows as wf
    from .media import available_models
    page, names = Image.open(io.BytesIO(sheet)).convert("RGB"), []
    for name, x0, x1 in (("face", 0, .44), ("clothes", .44, .72)):
        out = io.BytesIO()
        page.crop((round(page.width * x0), 0, round(page.width * x1), page.height)).save(out, "PNG")
        names.append(c.upload(out.getvalue(), f"sheet-{name}.png"))
    way = side.split()[-1]
    turn = ("facing the camera" if side == "front" else f"turned to the {way} in a three-quarter view, looking to the {way}" if side.startswith("three") else f"in full profile, looking to the {way}")
    ask = (f"A full body photograph of one person from head to shoes, standing upright, {turn}, arms relaxed, feet on the ground, space above the head and below the shoes, on {crew.GREY}. "
           "It is the person from image 1: the same face, age, skin and hair. They wear exactly the clothes and shoes from image 2. Soft even light. An unedited photograph.")
    ideogram = ads.ideogram_ok(cfg) and not wf.missing(available_models(cfg), wf.IDEOGRAM)
    return c.fetch(c.run((wf.ideogram_scene if ideogram else wf.scene)(cfg, names[0], ask, 768, 1344, extra=names[1:], **({"magic": False} if ideogram else {})))[0])


def prop_sheet(cfg: dict, c, look: str) -> bytes:
    """One thing the story is about, alone on grey, so it is the same thing in every shot."""
    from . import ads, crew
    from . import workflows as wf
    from .media import available_models
    ask = (f"A plain, unedited photograph of {look.strip(' .')}. The whole object alone, seen from the front and a little from the side and above, on {crew.GREY}, soft even light. True "
           "materials, small signs of use, sharp detail. Nobody, nothing else in the picture.")
    if ads.ideogram_ok(cfg) and not wf.missing(available_models(cfg), wf.IDEOGRAM):
        return c.fetch(c.run(wf.ideogram_scene(cfg, "", ask, 1152, 896, magic=False))[0])
    return c.fetch(c.run(wf.image(cfg, ask, "fast", 1152, 896))[0])


def cast(people: list[dict]) -> str:
    if not people:
        return ""
    return "".join(SWAP.format(figure=p["figure"].strip().removeprefix("the "), becomes=p["becomes"].strip().rstrip("."))
                   for p in people) + COUNT.format(n="1 person" if len(people) == 1 else f"{len(people)} people")


def film(cfg: dict, ffmpeg: str, workspace: str, clip: str, look: str, moves: str, people: list[dict] = (),
         refs: list[bytes] = (), comfy=None) -> tuple[str, str]:
    """(video, still), both under media/. `people`: {"figure": which one in the 3D clip, "becomes": who that is}."""
    from . import media
    from . import workflows as wf
    from .hardlines import check
    check(" ".join([look, moves, cast(people)]))
    w0, h0, seconds = probe(ffmpeg, clip)
    if not 1 <= seconds <= MOST + 0.1:
        raise ValueError(f"the 3D clip is {seconds:.1f} s; one shot is 1 to {MOST:.0f} s. Make one clip per shot")
    w, h = size(w0, h0)
    frames = (round(seconds * FPS) - 1) // 8 * 8 + 1          # the lengths LTX can make; picture and sound must agree
    c = comfy or media.Comfy(cfg)
    media.unload_llms()
    c.start()
    try:
        names = [c.upload(media.as_png(r), f"previz-ref{i}.png") for i, r in enumerate(list(refs)[:2])]
        which = " and ".join(f"image {i + 2}" for i in range(len(names)))
        prompt = STILL.format(people=cast(people), look=look.strip().rstrip(".") + ".") + (REFS.format(which=which) if which else "")
        still = _still(c, cfg, frame(ffmpeg, clip), prompt, w * 7 // 10, h * 7 // 10, names, workspace)
        with tempfile.TemporaryDirectory() as d:
            tinted = os.path.join(d, "previz-clip.mp4")
            tint(ffmpeg, clip, still, tinted, w // 2, h // 2, frames)
            with open(tinted, "rb") as f:
                follow = c.upload(f.read(), "previz-clip.mp4")
        g = wf.ltx(cfg, c.upload(still, "previz-still.png"), "One continuous film shot. " + moves,
                   (frames + 0.5) / FPS, w, h, follow=follow, hold=1.0)     # at 0.7 the first second ghosts
        video = c.fetch(c.run(g)[0])
    finally:
        c.free()
        media._stop_later()
    meta = {"tool": "film_from_3d", "look": look, "people": list(people), "clip": os.path.basename(clip)}
    return media.save(workspace, video, moves, ".mp4", meta), \
        media.save(workspace, still, "still " + moves, ".png", meta)
