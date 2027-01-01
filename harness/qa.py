"""A second pair of eyes on generated stills and clips.

Frontier ad tools get their quality as much from throwing bad takes away as
from their models. Here a local vision model (via Ollama) looks at
each scene still before it is animated and at frames of each finished clip,
and says what is wrong so the take can be redone with that in mind.

It is best-effort: no Ollama or no vision model means every take passes."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess

import httpx

from .media import EYES

VLM = os.environ.get("VAULTONE_QA_MODEL", EYES)   # any Ollama model that can see; 8B ones miss limbs

STILL = ("This is an AI-generated photo for a product ad. It should show: {scene}\n"
         "Inspect it the way a sharp-eyed viewer would:\n"
         "1. For each animal or person, list each visible leg, paw, arm and hand and say where it joins the body.\n"
         "2. Count them: a person has two arms and two legs, an animal its usual number of legs; each joins on "
         "its own side and bends the way a real joint bends; hands have five fingers. Is any limb, paw or hand "
         "extra, missing, on the wrong side, bent backwards, disconnected, floating, duplicated, growing out of "
         "clothing or an object, or in a physically impossible place?\n"
         "   Is any hand or arm reaching in from an edge of the picture without the person it belongs to? Only "
         "one hand of whoever holds the camera (a first-person shot) is allowed, and never next to a person "
         "who could be holding the thing instead.\n"
         "   Is it one single continuous scene? Panels, a grid, a collage, inset pictures, a reference-sheet "
         "layout or the same person or animal shown twice is a problem.\n"         "   Count the people and the animals the description names, then count them in the photo. Any extra one "
         "is a problem, above all a look-alike: two people with the same face, hair or clothes side by side.\n"
         "   Is each animal one animal, one breed and one coat pattern from nose to tail? A head of one breed or "
         "colour on a body of another (a yellow head, a black-and-tan body) is a problem.\n"
         "3. Is any face, body or the product distorted, merged or impossible? Any leftover text, logo, watermark, "
         "border or phone frame? Read every license plate, sign, label and screen: any made-up or garbled "
         "letters (a real plate or sign reads cleanly or is too far away to read)?\n"
         "4. List each object the person holds or touches and what it is attached to or resting on. Is any of "
         "them where it could not be in real life: a part of a car, house or furniture detached and lying loose, "
         "a second copy of a tool, a thing floating, half-drawn or fused into another?\n"
         "5. Check the buildings, cars and rooms as an architect and a mechanic would: is any window, door, "
         "panel, mirror, sign or screen floating, duplicated, hovering in front of or detached from its wall "
         "or car, set at an impossible angle, or bent? Do the car's doors, wheels, pillars and mirrors line up? "
         "Do lines that should be straight (roof edges, window frames, road markings) stay straight? Any "
         "repeated or melted texture in the background?\n"
         "{must}{bar}"
         'End with one line of JSON: {{"ok": true or false, "problem": "what is wrong and where, or empty", '
         '"fix": "if not ok: one instruction for the redraw saying what the picture must show instead, in '
         'positive words, without naming the mistake"}}')
CLIP = ("These are {n} frames, in order, from one AI-generated video clip for a product ad. It should show: "
        "{scene}\nCompare the frames:\n"
        "1. Count each person's arms and legs and each animal's legs in every frame. Do any appear, vanish, "
        "multiply, melt, swap sides or bend the wrong way from one frame to the next? Does a hand or arm "
        "reach in from an edge without its person (one hand of whoever holds the camera is fine, never next "
        "to a person who could be holding the thing)?\n"
        "2. Do bodies merge, faces warp, or the product change shape? Does a person, figure, face, drawing or "
        "object fade in, pop in or appear from nowhere that the scene does not describe, or vanish, walk out of "
        "existence or leave behind something they were holding? That is a fault in any "
        "style, animation included.\n"
        "3. In any single frame, is a limb in an impossible place, or an object where it could not be in real "
        "life (a car part detached and lying loose, a thing floating or half-drawn, objects fused together)?\n"
        "4. Do windows, doors, panels, mirrors or signs float, detach, duplicate, bend or slide across walls "
        "and cars between frames? Do straight edges wobble? Does the background melt or morph?\n"
        "5. Does any substance or effect appear that would not happen in real life: goo, slime or liquid oozing "
        "out of the product or a surface, liquid that pours or spreads wrongly, steam, smoke, sparks or glow "
        "from nowhere, a surface that melts or bubbles like wax?\n"
        "{must}{bar}Ordinary movement and camera motion are fine.\n"
        'End with one line of JSON: {{"ok": true or false, "problem": "what goes wrong and in which frames, '
        'or empty", "fix": "if not ok: one sentence for the next take saying how it must move instead, in '
        'positive words (weight, contact, what stays rigid), without naming the mistake"}}')


def verdict(text: str) -> dict:
    """The last JSON object in the model's answer. Anything unreadable passes, marked `unread`."""
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", text or ""))):
        try:
            v = json.loads(m.group(0))
        except ValueError:
            continue
        if isinstance(v, dict) and "ok" in v:
            problem = str(v.get("problem") or "").strip()
            out = {"ok": v["ok"] is not False, "problem": "" if problem.lower() in ("none", "n/a") else problem}
            return out | ({"fix": str(v["fix"]).strip()} if str(v.get("fix") or "").strip() else {})
    return {"ok": True, "problem": "", "unread": True}


def first_fault(*asks) -> dict:
    """Ask in turn and stop at the first fault. A pass stays marked `unread` if any answer on the way was."""
    v, unread = {"ok": True, "problem": ""}, False
    for ask_one in asks:
        v = ask_one()
        if not v["ok"]:
            return v
        unread = unread or bool(v.get("unread"))
    return v | ({"unread": True} if unread else {})


def unchecked(checks: list[dict]) -> list[dict]:
    """Takes that shipped on an answer nobody could read, as `unresolved` entries: a checker that can't be read
    once passed every clip for a day without a trace."""
    seen = {(c["shot"], c["of"]) for c in checks if c.get("unread")}
    return [{"shot": shot, "of": of, "problem": "not checked: the judge's answer could not be read"}
            for shot, of in sorted(seen)]


def ask(images: list[bytes], prompt: str, model: str = VLM, http: httpx.Client | None = None) -> dict:
    """One vision-model verdict: {"ok": bool, "problem": str}. Passes when there is
    no model to reach, so QA never blocks an ad; a server that is there and fails is marked `unread`. The model stays loaded
    for a batch; call unload() before ComfyUI needs the memory again. Runs on
    Ollama or llama.cpp, whichever ~/.vaultone/models.yaml names for the model."""
    from .media import see
    try:
        return verdict(see(model, prompt, images, side=1024, http=http))   # small background faults need pixels
    except httpx.ConnectError:
        return {"ok": True, "problem": ""}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        return {"ok": True, "problem": "", "unread": True}


# The selling point has to be on screen, not just free of glitches.
MUST = "6. Can a viewer clearly see this? {show} If not, that is a problem too.\n"


def _must(show: str) -> str:
    return MUST.format(show=show.strip()) if show and show.strip() else ""


# With the supplier's photo alongside: the ad must sell the product it shows.
SAME_PRODUCT = ("The FIRST image is the real product from the supplier; the ad photo is the LAST image.\n"
                "6. Is the product in the ad photo the same product: same shape, colour, proportions and parts? "
                "A similar but different-looking product is a problem. Is it used the way it is made to be used, "
                "by whoever it is made for (a dog's coat on the dog, not on a person)? And is the ad photo a new "
                "scene, not a near copy of the supplier photo's background and pose? Either is a problem. Judge "
                "its size by the real objects around it (a hand, a face, a car), not by how big it looks in the "
                "supplier's close-up: a hand-held tool that is hand-sized is right. It must be held, worn or resting on something, never "
                "floating beside someone or pasted over the scene like a sticker.\n")
KEPT = ("The first image is a supplier's product photo; the second is the same photo with text and badges "
        "removed. Is the product itself still clearly there in the second image, the same shape and colour? "
        "Ignore the removed text.\n"
        'End with one line of JSON: {"ok": true or false, "problem": "what is missing, or empty"}')


# what a shot is held to; prompting.LOOKS has one per look
from .prompting import LOOKS  # noqa: E402

REAL_STILL = LOOKS["ugc"]["qa"]
REAL_CLIP = "It must pass as real footage; nothing is excused as staging. "


# Asked on their own: inside the long checklist the judge passed two identical nurses side by side and a labrador
# head on a black-and-tan body, and flagged a finger instead, so the repair fixed the wrong thing.
BODIES = ("Look only at the people and animals in this photo (real bodies, not reflections, posters or screens).\n"
          "1. List each one in a few words: who, hair or coat colour, clothes.\n"
          "2. Do any two people look alike: the same clothes and the same hair colour or style? Count that as a "
          "copy of one person, even if their faces differ a little.\n"
          "3. For each animal: the colour of its head, and the colour of its back legs and tail. Is it one animal "
          "of one breed and coat from nose to tail, or a head of one kind on the body of another?\n"
          'End with one line of JSON: {"ok": true or false (false if 2 or 3 found a problem), '
          '"problem": "the look-alike or the mixed animal, or empty", "fix": "the photo as it should be, in one '
          'positive sentence (a look-alike: only one of them, the other gone), or empty"}')


def bodies(png: bytes, **kw) -> dict:
    """No look-alike copies of a person, no animal made of two."""
    return ask([png], BODIES, **kw)


# Asked on its own: the long checklist let the cut-out through pasted giant over a dashboard and a car (R, P).
PLACED = ("The FIRST image is a product; the SECOND is a photo that should show it in real use.\n"
          "1. Find the product in the photo. Is it held, worn or resting on something, touching it, or does it "
          "float or sit in front of the scene like a sticker?\n"
          "2. Is it the size it really is next to the hands, faces and cars around it?\n"
          "3. Do its light, shadows and focus match the rest of the photo, or does it look cut out and pasted "
          "in (sharp outline, studio lighting, no shadow)?\n"
          'End with one line of JSON: {"ok": true or false, "problem": "what is wrong, or empty", "fix": "if not '
          'ok: one positive sentence for how the product should sit in the photo"}')


def placed(product: bytes, png: bytes, **kw) -> dict:
    """The product is in the scene, held or resting, at its real size, in the scene's light."""
    return ask([product, png], PLACED, **kw)


def framed(png: bytes) -> dict:
    """A photo drawn inside blank bands (boxed in white like a product shot on a card) fails before any
    model is asked: the top AND bottom eighths of the frame are both dead flat pure white or black.
    Pixels, not a judgement (a plain sky is flat at one end only, and not paper white; paper white at either end is a cut-out on its card)."""
    from PIL import Image, ImageStat
    try:
        im = Image.open(io.BytesIO(png)).convert("L")
    except Exception:                            # not an image it can read: never blocks an ad
        return {"ok": True, "problem": ""}
    w, h = im.size
    bands = [ImageStat.Stat(b) for b in (im.crop((0, 0, w, h // 8)), im.crop((0, h - h // 8, w, h)))]
    if all(b.stddev[0] < 1 and not 12 <= b.mean[0] <= 245 for b in bands) or \
            any(b.stddev[0] < 1 and b.mean[0] > 250 for b in bands):    # paper white at one end: a pasted cut-out
            return {"ok": False, "problem": "The photo is boxed in a blank band of flat colour instead of filling the frame.",
                    "fix": "The photo fills the whole tall frame edge to edge, no borders or blank bands."}
    return {"ok": True, "problem": ""}


def still(png: bytes, scene: str, show: str = "", product: bytes | None = None, bar: str = REAL_STILL,
          scene_photo: bool = True, **kw) -> dict:
    v = framed(png) if scene_photo else {"ok": True}   # a product cut-out is meant to sit on white
    if not v["ok"]:
        return v
    prompt = STILL.format(scene=scene, must=_must(show) + (SAME_PRODUCT if product else ""), bar=bar)
    return first_fault(                          # the narrow questions first; their fix is the one that matters
        lambda: bodies(png, **kw),
        *([lambda: placed(product, png, **kw)] if product else []),
        lambda: ask([product, png] if product else [png], prompt, **kw))


DESCRIBE = ("This is a product photo. Start with how big it really is, what it is and who or what it is made for "
            "and how it is used, in one sentence (e.g. 'A palm-sized heated ice scraper held in one hand by car "
            "owners', 'A raincoat worn by a medium-sized dog'), then describe only the product itself so an illustrator who cannot "
            "see the photo could draw it exactly: which side the photo shows it from (from above, the front, the side) and "
            "how tall it is next to how wide and deep when it sits on a table, overall shape and proportions, every part and where it sits, colours, "
            "materials and finish, any visible markings. One paragraph, under 90 words, no marketing words, no "
            "background.")


def describe(png: bytes, model: str = VLM, http: httpx.Client | None = None) -> str:
    """The product in words, said once and put in every prompt (the product bible, like the character
    sheet): image models draw a 'similar' product from a photo alone. Empty when the model can't be reached."""
    from .media import see
    try:
        text = see(model, DESCRIBE, [png], side=1024, http=http).strip()
    except Exception:                    # never blocks an ad: no description is the old behaviour
        return ""
    return re.sub(r"\s+", " ", text)[:600]


SAME = ("The first image is the real product photo; the second is a reference sheet drawn of it from several "
        "sides. Is it the same product in every view: same shape, proportions, colours, materials and parts? "
        "Different lighting and background are fine; a missing or invented part, or a different shape, is not.\n"
        'End with one line of JSON: {"ok": true or false, "problem": "what differs, or empty"}')


ITEM = ("The first image is the real product from the supplier; the second is it cut out onto white. Is the "
        "product itself the same: same shape, proportions, colours, materials and parts? Judge only the product: "
        "an animal or person wearing it may be a different one, and lighting and background may differ.\n"
        'End with one line of JSON: {"ok": true or false, "problem": "what differs in the product, or empty"}')


# Asked on its own, like BODIES: inside the cut-out checklist the judge passed the gloves' supplier cat standing
# beside the mitt, and every scene drew a sticker cat
ALONE = ("This should be a catalogue photo of one product on a white background.\n"
         "1. List every separate thing in it: each animal, person, hand, object and graphic.\n"
         "2. Is there anything besides the product itself and, only if the product is worn, the one hand or body "
         "wearing it? Only a glove or mitt is worn on a hand: one hand and forearm inside it belong. Hands "
         "holding or carrying any other product are extra, and so is an animal or person standing next to the "
         "product without wearing it.\n"
         'End with one line of JSON: {"ok": true or false (false if 2 found anything extra), "problem": "what is '
         'extra, named plainly (a cat, a second glove, text), or empty", "fix": "if not ok: the photo as it should '
         'be, in one positive sentence"}')


def alone(png: bytes, **kw) -> dict:
    """Is the cut-out only the product (and its wearer)?"""
    return ask([png], ALONE, **kw)


def same_item(original: bytes, cut: bytes, **kw) -> dict:
    """Is the cut-out still the real product? Its wearer may change (O's good cut-out, one red dog in the exact
    coat, was failed for not being the supplier's yellow-and-tan dog, and the ad copied the supplier photo)."""
    return ask([original, cut], ITEM, **kw)


def same(original: bytes, sheet: bytes, **kw) -> dict:
    """Is the drawn product sheet still the real product? (It teaches every scene.)"""
    return ask([original, sheet], SAME, **kw)


def kept(original: bytes, cleaned: bytes, **kw) -> dict:
    """Did the text-removal pass keep the product? (It can erase a small one.)"""
    return ask([original, cleaned], KEPT, **kw)


def frames(ffmpeg: str, video: str, seconds: float, n: int = 6) -> list[bytes]:
    """n evenly spaced JPEG frames of a clip."""
    out = []
    for k in range(n):
        p = subprocess.run([ffmpeg, "-v", "error", "-ss", f"{seconds * (k + 0.5) / n:.2f}", "-i", video,
                            "-frames:v", "1", "-vf", "scale=-2:960", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
                           capture_output=True, timeout=60)
        if p.returncode == 0 and p.stdout:
            out.append(p.stdout)
    return out


# Stills were held to the supplier photo; a clip can still morph it mid-move, so clips are too.
CLIP_PRODUCT = ("The FIRST image is the real product from the supplier; the frames come after it. 7. Does the "
                "product keep that exact shape, size, colour and parts in every frame? A product that changes, "
                "bends, grows a part or turns into a similar-looking object is a problem.\n")


# Asked on its own, like BODIES: inside the long checklist the judge passed floating things, cars losing parts and
# ice spraying out of the scraper, which the user saw at once.
PHYSICS = ("These are {n} frames, in order, from one video clip. Look only at the objects, not the people.\n"
           "1. Name each vehicle and large object. Does each keep every part in every frame (wheels, mirrors, "
           "wipers, doors, windows, bonnet), in the same place, the same shape?\n"
           "2. Does anything float, hover or move without something holding, pushing or carrying it?\n"
           "3. Does anything come out of the product or a tool: spray, ice, snow, mist, particles, liquid, light? "
           "Frost or dirt it scrapes off may fall down off the surface; nothing streams out of the tool itself.\n"
           "4. Does anything appear, vanish, or pass through something solid?\n"
           'End with one line of JSON: {{"ok": true or false, "problem": "what goes wrong and in which frames, or '
           'empty", "fix": "if not ok: one positive sentence for the next take: what stays rigid and whole, what '
           'touches what, what falls"}}')


# Asked on its own: with the supplier photo inside the clip checklist every take failed (4 of 16 agreed with human
# labels), and without it a flat mitt could turn into a five-fingered glove unnoticed. Labelled clips:
# 13 of 14 agree, the same both times asked; generic wording without examples agreed on 10, and naming the
# product from its description passed everything
ONE_OBJECT = ("These are {n} frames, in order, from one short video. Look only at the product being shown or used.\n"
        "Is it the same object with the same shape and parts in every frame? It may turn, move, get closer or catch "
        "the light. Turning into a different kind of object is a change: a flat mitt or pad that becomes a "
        "five-fingered glove, a coat that becomes a jacket with sleeves, a bottle that grows a second spout, a tool "
        "whose head changes shape. So is a product that vanishes or splits.\n"
        'End with one line of JSON: {{"ok": true or false (false if it changes), "problem": "what it becomes and in '
        'which frame, or empty", "fix": "if not ok: one positive sentence: what the product stays the whole time"}}')


def one_object(shots: list[bytes], **kw) -> dict:
    """Does the product stay the same object across the clip?"""
    return ask(shots, ONE_OBJECT.format(n=len(shots)), **kw)


def physics(shots: list[bytes], **kw) -> dict:
    """Objects stay whole and grounded, and nothing streams out of the product."""
    return ask(shots, PHYSICS.format(n=len(shots)), **kw)


def clip(ffmpeg: str, video: str, seconds: float, scene: str, show: str = "", bar: str = REAL_CLIP,
         product: bytes | None = None, **kw) -> dict:
    shots = frames(ffmpeg, video, seconds, n=8)
    if not shots:
        return {"ok": True, "problem": ""}
    prompt = CLIP.format(n=len(shots), scene=scene, must=_must(show) + (CLIP_PRODUCT if product else ""), bar=bar)
    return first_fault(                          # the narrow questions first, as for stills
        lambda: physics(shots, **kw),
        lambda: one_object(frames(ffmpeg, video, seconds, n=6), **kw),   # calibrated on 6 frames across the clip
        lambda: ask(([product] if product else []) + shots, prompt, **kw))


def unload() -> None:
    """Hand the VRAM back to ComfyUI."""
    from .media import unload_llms
    unload_llms()
